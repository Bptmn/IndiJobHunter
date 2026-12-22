"""How an offer reads in the inbox: the source's key facts before what the text says."""

from datetime import UTC, datetime

from indijobhunter.analysis.extract import merge_facts
from indijobhunter.domain.items import (
    ContractType,
    ExtractedOffer,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    WorkMode,
)
from indijobhunter.domain.output import OfferStatus, QualifiedOffer
from indijobhunter.domain.results import ScoreResult
from indijobhunter.reporting.inbox import InboxOffer

NOW = datetime(2026, 10, 26, 8, 0, tzinfo=UTC)


def _offer(facts: SourceFacts, extracted: ExtractedOffer) -> QualifiedOffer:
    """A qualified offer, its extraction merged with the source's facts as a run merges it."""
    candidate = OfferCandidate(
        candidate_id="linkedin:1",
        source="linkedin",
        native_id="1",
        url="https://www.linkedin.com/jobs/view/1",
        published_at=NOW,
        text="",
        title="AI Agent Engineer",
        facts=facts,
    )
    return QualifiedOffer(
        offer_id="o1",
        run_id="r1",
        title="AI Agent Engineer",
        published_at=NOW,
        sources=["linkedin"],
        urls_by_source={"linkedin": "https://www.linkedin.com/jobs/view/1"},
        candidate=candidate,
        extracted=merge_facts(extracted, candidate),
        status=OfferStatus.QUALIFIED,
        score=ScoreResult(score=80, criteria=[], justification=""),
    )


def test_the_source_locality_comes_before_the_place_the_text_names() -> None:
    offer = _offer(
        SourceFacts(locality="Czechia"),
        ExtractedOffer(
            location_text="Washington, D.C.", work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN)
        ),
    )
    assert InboxOffer.of(offer, "to_review").location == "Czechia"


def test_a_remote_offer_shows_the_places_its_site_says_the_client_wants() -> None:
    # Upwork's client prefers Europe; the text names no place.
    offer = _offer(
        SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=["150"]),
        ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE)),
    )
    assert InboxOffer.of(offer, "to_review").remote_regions == ["150"]


def test_the_places_the_text_limits_candidates_to_come_before_the_site_s() -> None:
    offer = _offer(
        SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=["150"]),
        ExtractedOffer(
            work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=["FR"])
        ),
    )
    assert InboxOffer.of(offer, "to_review").remote_regions == ["FR"]


def test_a_daily_rate_keeps_its_currency() -> None:
    offer = _offer(
        SourceFacts(),
        ExtractedOffer(
            daily_rate_min=600,
            daily_rate_max=700,
            daily_rate_currency="GBP",
            work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN),
        ),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert (inbox_offer.daily_rate_min, inbox_offer.daily_rate_max) == (600, 700)
    assert inbox_offer.daily_rate_currency == "GBP"


def test_the_country_and_contracts_filtered_on_come_from_the_text_when_the_source_is_silent() -> (
    None
):
    offer = _offer(
        SourceFacts(),
        ExtractedOffer(
            contract_types=[ContractType.FREELANCE, ContractType.PERMANENT],
            work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE, country="Germany"),
        ),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert inbox_offer.country == "DE"
    assert inbox_offer.contract_types == [ContractType.FREELANCE, ContractType.PERMANENT]


def test_the_source_country_and_contracts_come_before_the_text() -> None:
    offer = _offer(
        SourceFacts(country="FR", contract_types=[ContractType.FREELANCE]),
        ExtractedOffer(
            contract_types=[ContractType.PERMANENT],
            work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN, country="GB"),
        ),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert inbox_offer.country == "FR"
    assert inbox_offer.contract_types == [ContractType.FREELANCE]


def test_a_budget_keeps_its_currency() -> None:
    offer = _offer(
        SourceFacts(currency="USD", budget_max=1500),
        ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN)),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert (inbox_offer.budget_max, inbox_offer.budget_currency) == (1500, "USD")
    in_euros = _offer(
        SourceFacts(budget_max=1500),
        ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN)),
    )
    assert InboxOffer.of(in_euros, "to_review").budget_currency is None


def test_a_budget_the_text_states_is_shown_when_the_source_states_none() -> None:
    offer = _offer(
        SourceFacts(currency="USD"),
        ExtractedOffer(
            budget_min=1500, budget_max=2500, work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN)
        ),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert (inbox_offer.budget_min, inbox_offer.budget_max) == (1500, 2500)
    assert inbox_offer.budget_currency == "USD"
    assert inbox_offer.is_paid("fixed_price")


def test_a_monthly_pay_is_shown_with_what_it_pays_a_day_instead_of_a_fixed_price() -> None:
    # The source lists the monthly pay as a fixed price; the text says it is paid per month.
    offer = _offer(
        SourceFacts(currency="USD", budget_min=2500, budget_max=2500),
        ExtractedOffer(
            monthly_pay_min=2500,
            monthly_pay_max=2500,
            work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN),
        ),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert (inbox_offer.budget_min, inbox_offer.budget_max) == (None, None)
    assert (inbox_offer.monthly_pay_max, inbox_offer.monthly_pay_currency) == (2500, "USD")
    assert inbox_offer.monthly_pay_per_day_max == 125
    assert inbox_offer.is_paid("rate")
    assert not inbox_offer.is_paid("fixed_price")


def test_an_employee_s_monthly_salary_pays_no_figure_a_day() -> None:
    offer = _offer(
        SourceFacts(),
        ExtractedOffer(
            monthly_pay_max=4000,
            contract_types=[ContractType.PERMANENT],
            work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN),
        ),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert inbox_offer.monthly_pay_max == 4000
    assert inbox_offer.monthly_pay_per_day_max is None


def test_an_offer_stored_before_the_extraction_read_a_budget_shows_its_source_s() -> None:
    # Its extraction has no budget field: the source's budget stays the one shown.
    offer = _offer(
        SourceFacts(currency="USD", budget_max=1500),
        ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN)),
    )
    assert offer.extracted is not None
    stored = offer.model_copy(
        update={"extracted": offer.extracted.model_copy(update={"budget_max": None})}
    )
    assert InboxOffer.of(stored, "to_review").budget_max == 1500


def test_the_duration_s_longest_figure_and_the_offer_s_language_reach_the_inbox() -> None:
    """The interface shows the duration in the offer's own words only when the offer is in its
    language, else the longest figure in its own (`formatDuration`)."""
    offer = _offer(
        SourceFacts(language="en"),
        ExtractedOffer(
            duration_text="6 mois renouvelables",
            duration_months=6,
            language="fr",
            work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN),
        ),
    )
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert (inbox_offer.duration, inbox_offer.duration_months) == ("6 mois renouvelables", 6)
    assert inbox_offer.language == "fr"


def test_an_offer_without_extraction_takes_its_source_s_language() -> None:
    offer = _offer(
        SourceFacts(language="de"),
        ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN)),
    ).model_copy(update={"extracted": None})
    inbox_offer = InboxOffer.of(offer, "to_review")
    assert inbox_offer.language == "de"
    assert inbox_offer.duration_months is None
