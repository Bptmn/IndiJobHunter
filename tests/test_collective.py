import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fakes import keyword_hits

from indijobhunter.domain.items import ContractType, RemotePolicy
from indijobhunter.sources import SOURCE_REGISTRY
from indijobhunter.sources.base import SearchRequest, SearchScope, SourceError
from indijobhunter.sources.collective import (
    API_URL,
    BASE_URL,
    LOCATIONS,
    CollectiveOptions,
    CollectiveSource,
    daily_rate_bounds,
    offer_url_key,
)

FIXTURES = Path(__file__).parent / "fixtures"
PAGE: dict[str, Any] = json.loads((FIXTURES / "collective_search.json").read_text())
NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
YESTERDAY = NOW - timedelta(hours=23)
FREELANCE_IN_FRANCE = SearchScope(contract_types=(ContractType.FREELANCE,), countries=("FR",))


def _projects() -> list[dict[str, Any]]:
    return json.loads(json.dumps(PAGE["data"]["results"]["projects"]))


def _page_with(projects: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    pagination = {"total": len(projects) if total is None else total}
    return {"data": {"results": {"projects": projects, "pagination": pagination}}}


def _variables(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content)["variables"]["data"]


def make_source(handler, **options) -> CollectiveSource:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return CollectiveSource(
        CollectiveOptions(**options), client=client, sleep=lambda _: None, clock=lambda: NOW
    )


def _site(requests: list[httpx.Request] | None = None, page: dict[str, Any] = PAGE):
    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return httpx.Response(200, json=page)

    return handler


def _search(*keywords: str, since: datetime = datetime(2026, 10, 1, tzinfo=UTC), scope=None):
    return SearchRequest(since=since, keywords=keywords, scope=scope or FREELANCE_IN_FRANCE)


def test_an_offer_posted_on_collective_uses_its_own_fields() -> None:
    native = make_source(_site()).fetch_offers(_search("n8n")).items[0]
    assert native.source == "collective"
    assert native.title == "Consultant automatisation n8n & CRM"
    assert (
        native.url == "https://www.collective.work/jobs/fr/consultant-automatisation-n8n-crm-ab12"
    )
    assert native.published_at == datetime(2026, 10, 21, 15, 0, tzinfo=UTC)
    assert native.text.startswith("Nous recherchons un(e) **consultant(e) automatisation**")
    assert "\n\n- Workflows de synchronisation\n- Agent IA" in native.text  # layout kept
    assert native.has_full_details is True
    facts = native.facts
    assert (facts.company, facts.locality, facts.language) == (
        "Exemple Conseil",
        "Lyon, France",
        "fr",
    )
    assert facts.remote_policy == RemotePolicy.FULL_REMOTE
    assert facts.contract_types == [ContractType.FREELANCE]
    assert facts.skills == ["crm", "automation"]
    assert (facts.daily_rate_min, facts.daily_rate_max) == (600, 600)  # from "600€ / jour"
    assert facts.extra == {"expires_at": "2026-11-15T22:00:00.000Z"}  # the label was read


@pytest.mark.parametrize(
    ("label", "bounds"),
    [
        ("500", (500, 500)),
        ("~550", (550, 550)),
        ("420€HT/jour", (420, 420)),
        ("400-450", (400, 450)),
        ("entre 450 et 550 € HT par jour", (450, 550)),
        ("< 400€ selon profil", (None, 400)),
        ("TJM HT max 504 € (hors frais de mission)", (None, 504)),
        ("à partir de 450€", (450, None)),
        ("500+", (500, None)),
        ("120€/h", (None, None)),  # hourly
        ("2500€/mois", (None, None)),  # monthly
        ("£450/day", (None, None)),  # another currency
        ("5000", (None, None)),  # not a daily rate
        ("600€ HT/j (2 jours de remote)", (None, None)),  # three amounts: unclear
        ("selon profil", (None, None)),
        (None, (None, None)),
    ],
)
def test_the_daily_rate_label_is_read_as_numbers(label, bounds) -> None:
    assert daily_rate_bounds(label) == bounds


def test_an_unread_rate_label_is_left_to_the_extraction() -> None:
    project = {**_projects()[0], "budgetBrief": "selon profil"}
    offer = make_source(_site(page=_page_with([project]))).fetch_offers(_search("n8n")).items[0]
    assert (offer.facts.daily_rate_min, offer.facts.daily_rate_max) == (None, None)
    assert offer.facts.extra["daily_rate_label"] == "selon profil"


@pytest.mark.parametrize(
    ("modes", "policy"),
    [
        (["REMOTE"], RemotePolicy.FULL_REMOTE),
        (["HYBRID"], RemotePolicy.HYBRID),
        (["ON_SITE"], RemotePolicy.ONSITE),
        (["ON_SITE", "HYBRID"], RemotePolicy.HYBRID),
        (["REMOTE", "HYBRID"], RemotePolicy.HYBRID),  # "Télétravail, Hybride": not full remote
        (["REMOTE", "ON_SITE"], RemotePolicy.HYBRID),
        (["REMOTE", "HYBRID", "ON_SITE"], RemotePolicy.HYBRID),
        ([], None),
    ],
)
def test_one_work_mode_is_that_mode_and_several_are_hybrid(modes, policy) -> None:
    project = {**_projects()[0], "workPreferences": modes}
    offer = make_source(_site(page=_page_with([project]))).fetch_offers(_search("n8n")).items[0]
    assert offer.facts.remote_policy == policy


def test_an_offer_collected_elsewhere_keeps_its_address_and_not_collective_guesses() -> None:
    collected = make_source(_site()).fetch_offers(_search("n8n")).items[1]
    assert collected.url == "https://www.free-work.com/fr/tech-it/job-mission/developpeur-agents-ia"
    assert collected.facts.company == "Exemple ESN"
    assert collected.facts.remote_policy is None  # Collective says "on site" for every such offer
    assert collected.facts.contract_types == []


def test_a_hidden_company_and_a_generic_contract_stay_unknown() -> None:
    contracts = (ContractType.FREELANCE, ContractType.FIXED_TERM)  # "CONTRACT" offers kept
    scope = SearchScope(contract_types=contracts, countries=("FR",))
    hidden = make_source(_site()).fetch_offers(_search("n8n", scope=scope)).items[2]
    assert hidden.facts.company is None
    assert hidden.facts.contract_types == []  # "CONTRACT": freelance or fixed-term


def test_the_search_asks_the_api_for_freelance_missions_in_the_profile_places() -> None:
    requests: list[httpx.Request] = []
    make_source(_site(requests)).fetch_offers(_search("n8n", "IA", since=YESTERDAY))
    first = requests[0]
    assert (first.method, str(first.url)) == ("POST", API_URL)
    # Without the site's own origin, the API answers HTTP 429.
    assert (first.headers["origin"], first.headers["referer"]) == (BASE_URL, f"{BASE_URL}/")
    variables = _variables(first)
    assert variables["contractTypes"] == ["FREELANCE_CONTRACT"]
    assert variables["locationsV3"] == [LOCATIONS["FR"]]
    assert variables["workPreferences"] == []
    assert (variables["sort"], variables["from"]) == ("RelevanceLast3Days", 0)
    assert variables["externalJobs"] is True  # offers collected elsewhere, as the site lists them
    assert [_variables(r)["query"] for r in requests] == ["n8n", "IA"]  # the full text


def test_no_filter_is_sent_for_other_contracts_or_a_country_the_site_does_not_know() -> None:
    requests: list[httpx.Request] = []
    scope = SearchScope(
        contract_types=(ContractType.FREELANCE, ContractType.PERMANENT), countries=("FR", "BE")
    )
    make_source(_site(requests)).fetch_offers(_search("n8n", scope=scope))
    assert _variables(requests[0])["contractTypes"] == []
    assert _variables(requests[0])["locationsV3"] == []


def test_no_work_mode_is_sent_even_for_a_full_remote_profile() -> None:
    # The site would apply its guesses for the offers it collects: all those from Free-Work say
    # "on site", and would be lost.
    requests: list[httpx.Request] = []
    scope = SearchScope(
        contract_types=(ContractType.FREELANCE,), work_modes=(RemotePolicy.FULL_REMOTE,)
    )
    make_source(_site(requests)).fetch_offers(_search("n8n", scope=scope))
    assert _variables(requests[0])["workPreferences"] == []


@pytest.mark.parametrize(
    ("cursor_age", "sort"),
    [
        (timedelta(hours=23), "RelevanceLast3Days"),  # a daily run: the cursor less a day
        (timedelta(hours=26), "RelevanceLast3Days"),
        (timedelta(days=2), "RelevanceLast3Days"),  # a day skipped
        (timedelta(days=2, hours=1), "RelevanceLast7Days"),
        (timedelta(days=6), "RelevanceLast7Days"),
        (timedelta(days=20), "RelevanceLastMonth"),
    ],
)
def test_the_smallest_window_of_the_site_that_covers_the_cursor_less_a_day_is_searched(
    cursor_age, sort
) -> None:
    requests: list[httpx.Request] = []
    result = make_source(_site(requests)).fetch_offers(_search("n8n", since=NOW - cursor_age))
    assert _variables(requests[0])["sort"] == sort
    assert result.truncated is False


def test_a_cursor_older_than_the_longest_window_reads_the_month(caplog) -> None:
    requests: list[httpx.Request] = []
    with caplog.at_level(logging.WARNING, logger="indijobhunter.sources.collective"):
        result = make_source(_site(requests)).fetch_offers(
            _search("n8n", since=NOW - timedelta(days=40))
        )
    assert _variables(requests[0])["sort"] == "RelevanceLastMonth"
    # Not truncated: the site serves nothing older, so reading again would not reach further.
    assert result.truncated is False
    assert "older than the site's longest window" in caplog.text


def test_a_freelance_only_profile_gets_only_the_offers_marked_freelance() -> None:
    # The site's "Freelance / Contract" filter also returns fixed-term jobs ("CONTRACT").
    titles = [i.title for i in make_source(_site()).fetch_offers(_search("n8n")).items]
    assert "Chef de projet no-code" not in titles  # marked "CONTRACT" only
    assert len(titles) == 2


def test_offers_per_keyword_are_counted_and_merged() -> None:
    result = make_source(_site()).fetch_offers(_search("n8n", "IA"))
    assert keyword_hits(result) == {"n8n": 2, "IA": 2}
    assert len(result.items) == 2
    assert result.new_cursor == datetime(2026, 10, 21, 15, 0, tzinfo=UTC)
    assert result.truncated is False  # each search reached the end of its results


def test_the_window_starts_a_day_before_the_cursor() -> None:
    # The collected offer is dated by day, 2026-10-21 00:00: 12 hours before the cursor, kept.
    since = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
    result = make_source(_site()).fetch_offers(_search("n8n", since=since))
    assert [i.title for i in result.items] == [
        "Consultant automatisation n8n & CRM",
        "Développeur agents IA (IT) / Freelance",
    ]
    # A cursor 25 hours after it: the window starts an hour after the offer, which is left out.
    later = datetime(2026, 10, 22, 1, 0, tzinfo=UTC)
    strict = make_source(_site()).fetch_offers(_search("n8n", since=later))
    assert [i.title for i in strict.items] == ["Consultant automatisation n8n & CRM"]


def _full_page(total: int) -> dict[str, Any]:
    template = _projects()[0]
    offers = [
        {
            **template,
            "id": f"ck{i}",
            "slug": f"offer-{i}",
            "publishedAt": (NOW - timedelta(hours=i % 20)).isoformat(),
        }
        for i in range(30)
    ]
    return _page_with(offers, total=total)


def test_every_page_of_a_search_is_read_to_its_total() -> None:
    requests: list[httpx.Request] = []
    result = make_source(_site(requests, _full_page(total=45))).fetch_offers(_search("n8n"))
    assert [_variables(r)["from"] for r in requests] == [0, 30]
    # The mocked site lists the same 30 offers on every page: each counts once.
    assert keyword_hits(result) == {"n8n": 30}
    assert result.truncated is False


def test_the_page_cap_keeps_the_most_relevant(caplog) -> None:
    requests: list[httpx.Request] = []
    source = make_source(_site(requests, _full_page(total=200)), max_pages_per_keyword=2)
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.collective"):
        result = source.fetch_offers(_search("n8n"))
    assert [_variables(r)["from"] for r in requests] == [0, 30]
    # Not truncated, as reading the window again by relevance would leave out the same offers.
    assert result.truncated is False
    assert "read 2 pages of 200 results for keyword 'n8n', the most relevant" in caplog.text


def test_a_search_past_what_the_site_serves_stops_at_its_last_page(caplog) -> None:
    # Past 1,500 results the site answers its last page again: the source stops there.
    requests: list[httpx.Request] = []
    source = make_source(_site(requests, _full_page(total=1500)), max_pages_per_keyword=50)
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.collective"):
        result = source.fetch_offers(_search("n8n"))
    assert len(requests) == 50
    assert _variables(requests[-1])["from"] == 1470
    assert result.truncated is False
    assert "more results than the site serves" in caplog.text


@pytest.mark.parametrize("refusal", [403, 429, 503])
def test_a_refusal_after_a_page_keeps_what_was_read_and_holds_the_cursor(refusal, caplog) -> None:
    """A long collection (some 80 pages) may meet a refusal late: the pages read are kept, and
    the cursor holds so the next run reads the window again."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if _variables(request)["from"] == 0:
            return httpx.Response(200, json=_full_page(total=200))
        return httpx.Response(refusal)

    with caplog.at_level(logging.WARNING, logger="indijobhunter.sources.collective"):
        result = make_source(handler).fetch_offers(_search("n8n", "IA"))
    assert keyword_hits(result) == {"n8n": 30}  # the first page; "IA" never read
    assert result.new_cursor is None
    assert result.truncated is True
    assert "search stopped" in caplog.text and "1 pages read, 30 offers kept" in caplog.text


def test_a_refusal_before_any_page_fails_the_source() -> None:
    with pytest.raises(SourceError):
        make_source(lambda request: httpx.Response(403)).fetch_offers(_search("n8n"))


def test_a_changed_answer_after_a_page_still_fails_the_source() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if _variables(request)["from"] == 0:
            return httpx.Response(200, json=_full_page(total=200))
        return httpx.Response(200, json={"data": {}})

    with pytest.raises(SourceError, match="unreadable search results"):
        make_source(handler).fetch_offers(_search("n8n"))


def test_an_answer_without_results_is_a_source_error() -> None:
    with pytest.raises(SourceError, match="unreadable search results"):
        make_source(_site(page={"data": {}})).fetch_offers(_search("n8n"))


def test_a_search_the_api_refuses_is_a_source_error() -> None:
    refused = {"errors": [{"message": 'Variable "$data" got invalid value'}], "data": None}
    with pytest.raises(SourceError, match="the API refused the search"):
        make_source(_site(page=refused)).fetch_offers(_search("n8n"))


@pytest.mark.parametrize(
    "change",
    [
        {"company": "Exemple ESN"},  # an object expected
        {"location": "Paris"},
        {"projectTypes": [3]},
    ],
)
def test_an_offer_of_the_wrong_shape_is_a_source_error(change: dict[str, Any]) -> None:
    projects = _projects()
    projects[0] = projects[0] | change
    with pytest.raises(SourceError, match="unreadable offer"):
        make_source(_site(page=_page_with(projects))).fetch_offers(_search("n8n"))


def test_a_publication_date_without_a_time_zone_is_read_in_utc() -> None:
    projects = _projects()
    projects[0] = projects[0] | {"publishedAt": "2026-10-22T08:00:00"}
    page = _page_with(projects)
    items = make_source(_site(page=page)).fetch_offers(_search("n8n")).items
    published = {item.native_id: item.published_at for item in items}
    assert published[projects[0]["id"]] == datetime(2026, 10, 22, 8, 0, tzinfo=UTC)


def test_url_key_and_registration() -> None:
    assert offer_url_key("https://www.collective.work/jobs/fr/chef-de-projet-no-code-ef56") == (
        "site:collective:chef-de-projet-no-code-ef56"
    )
    assert offer_url_key("https://www.collective.work/job/chef-de-projet-no-code-ef56") == (
        "site:collective:chef-de-projet-no-code-ef56"
    )
    assert SOURCE_REGISTRY["collective"].options_model is CollectiveOptions
