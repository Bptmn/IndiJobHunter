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
