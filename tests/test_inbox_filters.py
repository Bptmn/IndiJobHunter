"""The inbox's filters and the counts of their choices: each choice counts the offers it would
show, with the other filters applied and its own left out."""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from indijobhunter.domain.items import ContractType, MissionDuration, RemotePolicy, Workload
from indijobhunter.reporting.inbox import (
    INBOX_PAGE_SIZE,
    InboxFilters,
    InboxOffer,
    TrackingStatus,
    build_inbox,
    count_filter_choices,
    is_archived,
)

NOW = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)
REMOTE, HYBRID, ONSITE = RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID, RemotePolicy.ONSITE
FREELANCE, PERMANENT = ContractType.FREELANCE, ContractType.PERMANENT


def _offer(
    offer_id: str,
    mode: RemotePolicy | None = None,
    country: str | None = None,
    contracts: Iterable[ContractType] = (FREELANCE,),
    hours: int = 1,
    tracking: TrackingStatus = "to_review",
    archived: bool = False,
) -> InboxOffer:
    """A synthetic offer of the inbox, published `hours` before NOW."""
    return InboxOffer(
        offer_id=offer_id,
        title=f"Offer {offer_id}",
        score=70,
        published_at=NOW - timedelta(hours=hours),
        sources=["free_work"],
        client=None,
        daily_rate_min=None,
        daily_rate_max=None,
        budget_min=None,
        budget_max=None,
        duration=None,
        remote_policy=mode,
        country=country,
        contract_types=list(contracts),
        tracking=tracking,
        archived=archived,
    )


def _many(prefix: str, count: int, **facts: Any) -> list[InboxOffer]:
    return [_offer(f"{prefix}{index}", **facts) for index in range(count)]


# 20 remote offers, 10 of them in France; 14 more French offers, hybrid or on site.
OFFERS = [
    *_many("remote-fr-", 10, mode=REMOTE, country="FR"),
    *_many("remote-gb-", 6, mode=REMOTE, country="GB"),
    *_many("remote-de-", 4, mode=REMOTE, country="DE"),
    *_many("hybrid-fr-", 8, mode=HYBRID, country="FR", contracts=(PERMANENT,)),
    *_many("onsite-fr-", 6, mode=ONSITE, country="FR"),
]


def test_a_choice_counts_the_offers_it_shows_with_the_other_filters_applied() -> None:
    everything = count_filter_choices(OFFERS, InboxFilters(), NOW)
    assert everything.work_mode[REMOTE] == 20
    in_france = count_filter_choices(OFFERS, InboxFilters(countries=["FR"]), NOW)
    assert in_france.work_mode[REMOTE] == 10
    assert in_france.work_mode[HYBRID] == 8
    # Its own filter is left out: the other countries still say what they would add.
    assert {c.country: c.count for c in in_france.country} == {"FR": 24, "GB": 6, "DE": 4}


def test_a_choice_no_offer_matches_counts_zero() -> None:
    remote = count_filter_choices(OFFERS, InboxFilters(work_modes=[REMOTE]), NOW)
    assert remote.contract == {"freelance": 20, "permanent": 0, "unknown": 0}
    assert remote.period["24h"] == 20


def test_choices_add_up_within_a_filter_and_every_filter_applies() -> None:
    filters = InboxFilters(work_modes=[REMOTE, HYBRID], countries=["FR", "GB"])
    inbox = build_inbox(OFFERS, ["to_review"], filters, NOW)
    assert len(inbox.offers) == 10 + 6 + 8
    assert inbox.counts["to_review"] == 24
    permanent = build_inbox(
        OFFERS, ["to_review"], filters.model_copy(update={"contracts": ["permanent"]}), NOW
    )
    assert {offer.offer_id for offer in permanent.offers} == {f"hybrid-fr-{i}" for i in range(8)}


def test_unknown_is_the_choice_of_the_offers_that_state_nothing() -> None:
    silent = _offer("silent", contracts=())
    offers = [*OFFERS, silent]
    counts = count_filter_choices(offers, InboxFilters(), NOW)
    assert counts.work_mode[RemotePolicy.UNKNOWN] == 1
    assert counts.contract["unknown"] == 1
    assert counts.country[-1].country == "unknown"
    filters = InboxFilters(
        work_modes=[RemotePolicy.UNKNOWN], countries=["unknown"], contracts=["unknown"]
    )
    assert [
        offer.offer_id for offer in build_inbox(offers, ["to_review"], filters, NOW).offers
    ] == ["silent"]


def test_an_offer_with_two_contracts_counts_for_each() -> None:
    both = _offer("both", mode=REMOTE, country="FR", contracts=(FREELANCE, PERMANENT))
    counts = count_filter_choices([both], InboxFilters(), NOW)
    assert counts.contract == {"freelance": 1, "permanent": 1, "unknown": 0}


def test_the_period_is_one_choice_and_counts_the_offers_published_within_it() -> None:
    offers = [
        _offer("today", hours=3),
        _offer("this-week", hours=3 * 24),
        _offer("this-month", hours=20 * 24),
        _offer("older", hours=40 * 24, tracking="interested"),
    ]
    counts = count_filter_choices(offers, InboxFilters(), NOW)
    assert counts.period == {"24h": 1, "7d": 2, "30d": 3}
    week = build_inbox(offers, ["to_review", "interested"], InboxFilters(period="7d"), NOW)
    assert [offer.offer_id for offer in week.offers] == ["today", "this-week"]
    # The period's own count ignores the period chosen.
    assert week.filter_counts.period["30d"] == 3


def test_the_countries_keep_their_order_and_list_the_one_chosen() -> None:
    offers = [*OFFERS, _offer("nowhere", country=None)]
    counts = count_filter_choices(offers, InboxFilters(countries=["BE"], work_modes=[ONSITE]), NOW)
    # Most offers first whatever the filters, the ones without a country last, and a country
    # chosen that no offer has still listed, so it can be cleared.
    assert [(c.country, c.count) for c in counts.country] == [
        ("FR", 6),
        ("GB", 0),
        ("DE", 0),
        ("BE", 0),
        ("unknown", 0),
    ]


def test_the_choices_count_the_statuses_asked_for_and_the_status_counts_follow_the_filters() -> (
    None
):
    offers = [*OFFERS, *_many("dismissed-fr-", 5, mode=REMOTE, country="FR", tracking="dismissed")]
    inbox = build_inbox(offers, ["to_review"], InboxFilters(work_modes=[REMOTE]), NOW)
    assert inbox.filter_counts.work_mode[REMOTE] == 20
    counts = {"to_review": 20, "interested": 0, "applied": 0, "dismissed": 5, "archived": 0}
    assert inbox.counts == counts


def test_a_region_named_instead_of_a_country_is_a_choice_too() -> None:
    europe = _offer("europe", mode=REMOTE, country="150")
    counts = count_filter_choices([*OFFERS, europe], InboxFilters(), NOW)
    assert ("150", 1) in [(c.country, c.count) for c in counts.country]
    filters = InboxFilters(countries=["150"])
    assert [
        o.offer_id for o in build_inbox([*OFFERS, europe], ["to_review"], filters, NOW).offers
    ] == ["europe"]


def _paid(offer_id: str, sources: list[str], **pay: float) -> InboxOffer:
    """A remote French offer found on `sources`, with the rates or the budget given."""
    return _offer(offer_id, mode=REMOTE, country="FR").model_copy(
        update={"sources": sources, **pay}
    )


PAID = [
    _paid("daily", ["free_work"], daily_rate_min=600),
    _paid("hourly", ["himalayas"], hourly_rate_max=90),
    _paid("fixed", ["codeur"], budget_min=1000, budget_max=10000),
    _paid("silent", ["linkedin", "free_work"]),
]


def test_a_daily_or_hourly_rate_is_a_rate_and_a_budget_a_fixed_price() -> None:
    counts = count_filter_choices(PAID, InboxFilters(), NOW)
    assert counts.pay == {"rate": 2, "fixed_price": 1, "unknown": 1}
    fixed = build_inbox(PAID, ["to_review"], InboxFilters(pay=["fixed_price"]), NOW)
    assert [offer.offer_id for offer in fixed.offers] == ["fixed"]
    # The sources' counts follow the pay chosen; the pay's ignore it.
    assert [(c.source, c.count) for c in fixed.filter_counts.source] == [
        ("free_work", 0),
        ("codeur", 1),
        ("himalayas", 0),
        ("linkedin", 0),
    ]
    assert fixed.filter_counts.pay == counts.pay


def test_an_offer_found_on_several_sources_counts_for_each() -> None:
    counts = count_filter_choices(PAID, InboxFilters(pay=["unknown", "rate"]), NOW)
    assert {c.source: c.count for c in counts.source} == {
        "free_work": 2,
        "himalayas": 1,
        "codeur": 0,
        "linkedin": 1,
    }
    on_linkedin = build_inbox(PAID, ["to_review"], InboxFilters(sources=["linkedin"]), NOW)
    assert [offer.offer_id for offer in on_linkedin.offers] == ["silent"]
    assert on_linkedin.filter_counts.pay == {"rate": 0, "fixed_price": 0, "unknown": 1}


def test_a_source_chosen_that_no_offer_has_stays_listed() -> None:
    counts = count_filter_choices(PAID, InboxFilters(sources=["malt"]), NOW)
    assert ("malt", 0) in [(c.source, c.count) for c in counts.source]


def _lasting(offer_id: str, duration: MissionDuration | None, score: int) -> InboxOffer:
    return _offer(offer_id).model_copy(update={"mission_duration": duration, "score": score})


SHORT, INTERMEDIATE, LONG = MissionDuration
# Best score first, then newest, as the database answers them.
BY_SCORE = [
    _lasting("long-90", LONG, 90),
    _lasting("unknown-85", None, 85),
    _lasting("short-80", SHORT, 80),
    _lasting("intermediate-75", INTERMEDIATE, 75),
    _lasting("long-60", LONG, 60),
]


def test_a_duration_filter_keeps_its_missions_and_counts_each_choice() -> None:
    filters = InboxFilters(durations=["long", "unknown"])
    shown = build_inbox(BY_SCORE, ["to_review"], filters, NOW)
    assert [offer.offer_id for offer in shown.offers] == ["long-90", "unknown-85", "long-60"]
    counts = shown.filter_counts.duration
    assert counts == {"short": 1, "intermediate": 1, "long": 2, "unknown": 1}


def test_a_workload_filter_keeps_its_missions_and_counts_each_choice() -> None:
    offers = [
        _offer("full").model_copy(update={"workload": Workload.FULL_TIME}),
        _offer("part").model_copy(update={"workload": Workload.PART_TIME}),
        _offer("unstated"),
    ]
    filters = InboxFilters(workloads=["full_time", "unknown"])
    shown = build_inbox(offers, ["to_review"], filters, NOW)
    assert [offer.offer_id for offer in shown.offers] == ["full", "unstated"]
    assert shown.filter_counts.workload == {"full_time": 1, "part_time": 1, "unknown": 1}


def test_an_offer_goes_to_the_archive_days_after_it_was_found_unless_applied_to() -> None:
    def archived(status: TrackingStatus, days: float, by_hand: bool = False) -> bool:
        found = NOW - timedelta(days=days)
        return is_archived(status, found, NOW if by_hand else None, 15, NOW)

    for status in ("to_review", "interested", "dismissed"):
        assert not archived(status, 14.9)
        assert archived(status, 15.1)
    assert not archived("applied", 29)  # an application stays until the user archives it
    assert archived("applied", 1, by_hand=True)
    # A shorter delay chosen in the settings applies at once.
    assert is_archived("interested", NOW - timedelta(days=4), None, 3, NOW)


def test_the_archive_is_a_tab_of_its_own_whatever_the_status() -> None:
    offers = [
        _offer("current", tracking="interested"),
        _offer("old-interested", tracking="interested", archived=True),
        _offer("old-dismissed", mode=REMOTE, tracking="dismissed", archived=True),
        _offer("applied-archived", tracking="applied", archived=True),
    ]
    current = build_inbox(offers, ["interested"], InboxFilters(), NOW)
    assert [o.offer_id for o in current.offers] == ["current"]
    assert current.counts == {
        "to_review": 0,
        "interested": 1,
        "applied": 0,
        "dismissed": 0,
        "archived": 3,
    }
    every_status: list[TrackingStatus] = ["to_review", "interested", "applied", "dismissed"]
    archive = build_inbox(offers, every_status, InboxFilters(), NOW, archived=True)
    assert [o.offer_id for o in archive.offers] == [
        "old-interested",
        "old-dismissed",
        "applied-archived",
    ]
    assert archive.filter_counts.work_mode[REMOTE] == 1  # the choices count the archive's offers
    remote = build_inbox(offers, every_status, InboxFilters(work_modes=[REMOTE]), NOW)
    assert remote.counts["archived"] == 1  # the archive's count follows the filters too


def test_a_list_comes_50_offers_at_a_time_with_its_total() -> None:
    offers = [*_many("remote-", 70, mode=REMOTE), *_many("onsite-", 50, mode=ONSITE)]
    first = build_inbox(offers, ["to_review"], InboxFilters(), NOW)
    assert INBOX_PAGE_SIZE == 50
    assert len(first.offers) == 50
    assert first.total == 120
    assert first.counts["to_review"] == 120
    last = build_inbox(offers, ["to_review"], InboxFilters(), NOW, offset=100)
    assert [o.offer_id for o in last.offers] == [o.offer_id for o in offers[100:]]
    # The total counts the list with its filters, every page together.
    remote = build_inbox(offers, ["to_review"], InboxFilters(work_modes=[REMOTE]), NOW, offset=50)
    assert remote.total == 70
    assert len(remote.offers) == 20


def _titled(offer_id: str, title: str, tracking: TrackingStatus = "to_review") -> InboxOffer:
    return _offer(offer_id, tracking=tracking).model_copy(update={"title": title})


def test_a_search_keeps_the_offers_holding_every_word_case_and_accents_ignored() -> None:
    offers = [
        _titled("kube", "Ingénieur Kubernetes, sécurité"),
        _titled("media", "Media platform engineer"),
        _titled("python", "Développeur Python", tracking="interested"),
    ]

    def found(search: str) -> list[str]:
        inbox = build_inbox(offers, ["to_review"], InboxFilters(search=search), NOW)
        return [offer.offer_id for offer in inbox.offers]

    assert found("") == found("   ") == ["kube", "media"]
    assert found("KUBE secu") == ["kube"]  # each word from the start of a word, as it is typed
    assert found("kubernetes python") == []  # every word, not any
    assert found("ia") == []  # "IA" is not in "media": a word's start only
    assert found("engineer") == ["media"]
    # The tabs' counts follow the search, so they say where the matches are.
    counts = build_inbox(offers, ["to_review"], InboxFilters(search="python"), NOW).counts
    assert counts["to_review"] == 0
    assert counts["interested"] == 1
