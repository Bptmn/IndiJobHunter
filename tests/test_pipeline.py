from datetime import UTC, datetime
from pathlib import Path

import pytest
from fakes import Handler, ScriptedLLM
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from indijobhunter.analysis.criteria import SCORING_CRITERIA
from indijobhunter.analysis.pipeline import (
    pre_filter_offer,
    qualify_offer,
    rate_offer_relevance,
    rate_too_low,
    unconfirmed_requirements,
)
from indijobhunter.analysis.relevance import RelevanceOutput
from indijobhunter.analysis.scoring import CriteriaRatingOutput, CriterionRating
from indijobhunter.config.profile import HomeArea, Profile, TimeZoneRange, WorkModePolicy
from indijobhunter.config.settings import RelevanceConfig, Settings, load_settings
from indijobhunter.domain.items import (
    ContractType,
    ExtractedOffer,
    MissionDuration,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    TimeZoneRequirement,
    WorkMode,
)
from indijobhunter.domain.money import HOURS_PER_DAY, UNITS_PER_EURO
from indijobhunter.domain.output import FilterStage, OfferMergedEvent, OfferStatus, QualifiedOffer
from indijobhunter.domain.results import (
    EffortEstimate,
    OfferInProgress,
    RelevanceVerdict,
    StepCost,
    WorkModeStatus,
)
from indijobhunter.llm.client import LLMStepError

ROOT = Path(__file__).parent.parent
RATED_IDS = [*(criterion.id for criterion in SCORING_CRITERIA), "exclusions"]
RELEVANCE = RelevanceConfig()
# An offer the relevance filter kept on its full text: qualification rates it no second time.
KEPT = RelevanceVerdict(rating=9, reason="because", passed=True, read_full_text=True)
# An offer it kept on the summary its source lists: rated again once its full text is known.
KEPT_ON_A_SUMMARY = KEPT.model_copy(update={"read_full_text": False})


@pytest.fixture
def settings() -> Settings:
    return load_settings(ROOT / "settings.example.yaml")


def _candidate(url: str | None = "https://example.test/offer/1") -> OfferCandidate:
    return OfferCandidate(
        candidate_id="free_work:1",
        source="free_work",
        native_id="1",
        url=url,
        published_at=datetime(2026, 10, 1, tzinfo=UTC),
        title="LLM agents mission",
        text="Build agents with LangGraph.",
    )


def _relevance(rating: int) -> Handler:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return RelevanceOutput(rating=rating, reason="because")

    return handler


def _extract(
    policy: RemotePolicy = RemotePolicy.FULL_REMOTE,
    contracts: tuple[ContractType, ...] = (),
) -> Handler:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return ExtractedOffer(
            daily_rate_max=700,
            contract_types=list(contracts),
            work_mode=WorkMode(remote_policy=policy),
        )

    return handler


def _score(rating: int) -> Handler:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return CriteriaRatingOutput(
            ratings=[
                CriterionRating(criterion_id=i, rating=rating, explanation="because")
                for i in RATED_IDS
            ],
            justification="Justified.",
        )

    return handler


def _llm(
    relevance: int = 9,
    score: int = 10,
    extract: Handler | None = None,
    overrides: dict[str, Handler] | None = None,
) -> ScriptedLLM:
    handlers: dict[str, Handler] = {
        "relevance": _relevance(relevance),
        "extract": extract or _extract(),
        "score": _score(score),
    }
    handlers.update(overrides or {})
    return ScriptedLLM(handlers)


def _steps(llm: ScriptedLLM) -> list[str]:
    return [step for step, _ in llm.calls]


def _rated(llm: ScriptedLLM, profile: Profile, settings: Settings) -> OfferInProgress:
    rated = rate_offer_relevance(
        _candidate(), "offer-1", profile, settings.relevance_prefilter, llm, "run-1"
    )
    assert isinstance(rated, OfferInProgress)
    llm.calls.clear()
    return rated


def _billed(step: str, cost: float) -> StepCost:
    return StepCost(step=step, model="m", cost_usd=cost)


def _failing(step: str, *billed: StepCost) -> Handler:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        raise LLMStepError(step, ValueError("bad output"), list(billed))

    return handler


# --- 1. code pre-filter: what the source states ---------------------------------------------


def _stated(
    policy: RemotePolicy | None = None,
    locality: str | None = None,
    contracts: tuple[ContractType, ...] = (),
) -> OfferCandidate:
    facts = SourceFacts(remote_policy=policy, locality=locality, contract_types=list(contracts))
    return _candidate().model_copy(update={"facts": facts})


def _remote_or_hybrid(profile: Profile) -> Profile:
    """Full remote, or hybrid within 30 km of Paris."""
    policy = WorkModePolicy(
        accepted=[RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID],
        countries=["FR"],
        residence_country="FR",
        home_area=HomeArea(city_id=2988507, radius_km=30),
    )
    return profile.model_copy(update={"work_mode": policy})


def test_pre_filter_keeps_an_offer_its_source_says_nothing_against(profile: Profile) -> None:
    assert pre_filter_offer(_candidate(), "offer-1", profile, "run-1") is None


def test_the_offer_records_the_sources_that_found_it_signed_in(profile: Profile) -> None:
    profile = profile.model_copy(update={"title_exclusions": ["agents"]})
    public = pre_filter_offer(_candidate(), "offer-1", profile, "run-1")
    signed_in = _candidate().model_copy(update={"found_signed_in": True})
    found_signed_in = pre_filter_offer(signed_in, "offer-1", profile, "run-1")
    assert public is not None and public.signed_in_sources == []  # found on public pages
    assert found_signed_in is not None and found_signed_in.signed_in_sources == ["free_work"]


def test_a_merged_copy_adds_its_source_its_address_and_how_it_was_found(profile: Profile) -> None:
    profile = profile.model_copy(update={"title_exclusions": ["agents"]})
    offer = pre_filter_offer(_candidate(), "offer-1", profile, "run-1")
    assert offer is not None

    def copy(source: str, url: str | None, signed_in: bool) -> OfferMergedEvent:
        return OfferMergedEvent(
            type="offer_merged",
            run_id="run-1",
            profile_key="me",
            emitted_at=datetime(2026, 10, 1, tzinfo=UTC),
            offer_id="offer-1",
            merged_candidate_id=f"{source}:9",
            source=source,
            url=url,
            rule="fuzzy",
            found_signed_in=signed_in,
        )

    merged = offer.with_merged_copy(copy("linkedin", "https://www.linkedin.com/jobs/view/9", True))
    assert merged.sources == ["free_work", "linkedin"]
    assert merged.urls_by_source["linkedin"] == "https://www.linkedin.com/jobs/view/9"
    assert merged.signed_in_sources == ["linkedin"]
    assert merged.with_merged_copy(copy("linkedin", None, True)) is merged  # nothing new
    assert offer.with_merged_copy(copy("free_work", None, False)) is offer
    # Only signed in means the public search did not find it: a public copy makes it public,
    # and a signed-in copy never hides a public find.
    assert merged.with_merged_copy(copy("linkedin", None, False)).signed_in_sources == []
    assert offer.with_merged_copy(copy("free_work", None, True)).signed_in_sources == []


def test_pre_filter_excludes_on_the_title(profile: Profile) -> None:
    profile = profile.model_copy(update={"title_exclusions": ["QA", "agents"]})
    result = pre_filter_offer(_candidate(), "offer-1", profile, "run-1")
    assert result is not None
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.TITLE
    assert result.title_exclusion == "agents"  # "LLM agents mission"
    assert result.offer_id == "offer-1"
    assert result.run_id == "run-1"
    assert result.sources == ["free_work"]
    assert result.urls_by_source == {"free_work": "https://example.test/offer/1"}
    assert result.costs == []


def test_pre_filter_excludes_partial_remote_for_a_full_remote_profile(profile: Profile) -> None:
    # Knowingly strict: a "partial" offer that only needs occasional onsite days is excluded for
    # a 0-day profile, because the declared mode alone implies at least one onsite day.
    result = pre_filter_offer(_stated(RemotePolicy.HYBRID), "offer-1", profile, "run-1")
    assert result is not None
    assert result.excluded_at == FilterStage.WORK_MODE
    assert result.work_mode is not None
    assert result.work_mode.status == WorkModeStatus.EXCLUDED
    assert result.relevance is None
    assert result.extracted is None


SPANISH_TEXT = (
    "Buscamos un ingeniero para diseñar y construir agentes de inteligencia artificial para "
    "nuestros equipos internos. Convertirás ideas prometedoras en prototipos y después en "
    "servicios fiables que los equipos de operaciones y ventas usan cada día."
)


def test_pre_filter_excludes_a_text_in_a_language_the_freelancer_does_not_work_in(
    profile: Profile,
) -> None:
    assert profile.identity.languages == ["fr", "en"]
    candidate = _candidate().model_copy(update={"text": SPANISH_TEXT})
    result = pre_filter_offer(candidate, "offer-1", profile, "run-1")
    assert result is not None
    assert (result.excluded_at, result.offer_language) == (FilterStage.LANGUAGE, "es")


def test_a_full_text_read_after_the_relevance_is_checked_before_the_extraction(
    profile: Profile,
) -> None:
    # A source that lists summaries gives the text only with the detail page: the language is
    # checked before the second relevance pass and the extraction.
    llm = _llm()
    candidate = _candidate().model_copy(update={"text": SPANISH_TEXT})
    offer = OfferInProgress(offer_id="offer-1", candidate=candidate, relevance=KEPT_ON_A_SUMMARY)
    result = qualify_offer(offer, profile, llm, "run-1", RELEVANCE)
    assert result.excluded_at == FilterStage.LANGUAGE
    assert _steps(llm) == []


def test_pre_filter_excludes_a_stated_mode_the_profile_does_not_accept(profile: Profile) -> None:
    result = pre_filter_offer(
        _stated(RemotePolicy.ONSITE, "Lyon"), "offer-1", _remote_or_hybrid(profile), "run-1"
    )
    assert result is not None
    assert result.excluded_at == FilterStage.WORK_MODE
    assert result.work_mode is not None
    assert result.work_mode.reasons == ["work_mode_not_accepted"]


@pytest.mark.parametrize(
    ("locality", "excluded"),
    [(None, False), ("Puteaux", False), ("Île-de-France", False), ("Lyon", True)],
)
def test_pre_filter_places_a_hybrid_offer_in_the_home_area(
    locality: str | None, excluded: bool, profile: Profile
) -> None:
    candidate = _stated(RemotePolicy.HYBRID, locality)
    result = pre_filter_offer(candidate, "offer-1", _remote_or_hybrid(profile), "run-1")
    if not excluded:
        assert result is None  # inside the area, or a place too vague to check: kept
        return
    assert result is not None
    assert result.work_mode is not None
    assert result.work_mode.reasons == ["outside_home_area"]


@pytest.mark.parametrize("policy", [None, RemotePolicy.UNKNOWN, RemotePolicy.FULL_REMOTE])
def test_pre_filter_lets_unknown_or_full_remote_through(
    policy: RemotePolicy | None, profile: Profile
) -> None:
    assert pre_filter_offer(_stated(policy), "offer-1", profile, "run-1") is None


@pytest.mark.parametrize(
    ("policy", "country", "reason"),
    [
        (None, "US", "country_not_accepted"),  # LinkedIn's card: a country, no mode
        (RemotePolicy.HYBRID, "BE", "outside_home_area"),  # another country than the home's
        (None, "FR", None),
        (RemotePolicy.FULL_REMOTE, "US", None),  # remote: its limit is read in the text
    ],
)
def test_pre_filter_excludes_an_offer_its_source_places_in_another_country(
    policy: RemotePolicy | None, country: str, reason: str | None, profile: Profile
) -> None:
    candidate = _candidate().model_copy(
        update={"facts": SourceFacts(remote_policy=policy, country=country)}
    )
    result = pre_filter_offer(candidate, "offer-1", _remote_or_hybrid(profile), "run-1")
    if reason is None:
        assert result is None
        return
    assert result is not None
    assert result.excluded_at == FilterStage.WORK_MODE
    assert result.work_mode is not None
    assert result.work_mode.reasons == [reason]


def _reserved_to(*regions: str) -> OfferCandidate:
    """A remote offer whose source names where candidates must, or should, live (Upwork's)."""
    facts = SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=list(regions))
    return _candidate().model_copy(update={"facts": facts})


@pytest.mark.parametrize(
    ("regions", "excluded"),
    [
        (("US",), True),
        (("US", "CA"), True),
        (("US", "150"), False),  # Europe holds France
        (("FR",), False),
        (("001",), False),
    ],
)
def test_pre_filter_excludes_a_remote_offer_its_source_reserves_to_other_countries(
    regions: tuple[str, ...], excluded: bool, profile: Profile
) -> None:
    result = pre_filter_offer(
        _reserved_to(*regions), "offer-1", _remote_or_hybrid(profile), "run-1"
    )
    if not excluded:
        assert result is None
        return
    assert result is not None
    assert result.excluded_at == FilterStage.WORK_MODE
    assert result.work_mode is not None
    assert result.work_mode.reasons == ["remote_region_not_accepted"]


def test_the_places_its_details_add_exclude_an_offer_before_any_llm_step(profile: Profile) -> None:
    # Upwork names them only in the job's details, read after the pre-filter and the relevance.
    llm = _llm()
    offer = OfferInProgress(offer_id="offer-1", candidate=_reserved_to("US"), relevance=KEPT)
    result = qualify_offer(offer, _remote_or_hybrid(profile), llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.WORK_MODE
    assert result.work_mode is not None
    assert result.work_mode.reasons == ["remote_region_not_accepted"]
    assert llm.calls == []


def test_an_offer_whose_source_names_the_user_s_country_goes_on_to_the_extraction(
    profile: Profile,
) -> None:
    llm = _llm()
    offer = OfferInProgress(offer_id="offer-1", candidate=_reserved_to("US", "150"), relevance=KEPT)
    result = qualify_offer(offer, _remote_or_hybrid(profile), llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.QUALIFIED
    assert _steps(llm) == ["extract", "score"]


def test_an_offer_its_source_says_takes_no_more_applications_is_excluded_before_any_llm_step(
    profile: Profile,
) -> None:
    # Upwork's private and filled jobs, read in the job's details.
    llm = _llm()
    facts = SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, closed_to_applications=True)
    candidate = _candidate().model_copy(update={"facts": facts})
    offer = OfferInProgress(offer_id="offer-1", candidate=candidate, relevance=KEPT)
    result = qualify_offer(offer, profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.CLOSED
    assert llm.calls == []


def test_pre_filter_excludes_a_stated_contract_outside_the_profile(profile: Profile) -> None:
    assert profile.contract_types == [ContractType.FREELANCE]
    result = pre_filter_offer(
        _stated(contracts=(ContractType.PERMANENT,)), "offer-1", profile, "run-1"
    )
    assert result is not None
    assert result.excluded_at == FilterStage.CONTRACT


def test_pre_filter_keeps_a_stated_contract_list_with_one_accepted(profile: Profile) -> None:
    candidate = _stated(contracts=(ContractType.PERMANENT, ContractType.FREELANCE))
    assert pre_filter_offer(candidate, "offer-1", profile, "run-1") is None


# --- 2. relevance --------------------------------------------------------------------------


def test_a_relevant_offer_goes_on_with_its_verdict_and_cost(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm()
    rated = rate_offer_relevance(
        _candidate(), "offer-1", profile, settings.relevance_prefilter, llm, "run-1"
    )
    assert isinstance(rated, OfferInProgress)
    assert rated.offer_id == "offer-1"
    assert rated.candidate == _candidate()
    assert rated.relevance.passed
    assert [c.step for c in rated.costs] == ["relevance"]
    assert _steps(llm) == ["relevance"]


def test_an_irrelevant_offer_is_excluded(profile: Profile, settings: Settings) -> None:
    result = rate_offer_relevance(
        _candidate(), "offer-1", profile, settings.relevance_prefilter, _llm(1), "run-1"
    )
    assert isinstance(result, QualifiedOffer)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.RELEVANCE
    assert result.relevance is not None
    assert not result.relevance.passed
    assert result.title == "LLM agents mission"
    assert [c.step for c in result.costs] == ["relevance"]


def test_a_failed_relevance_call_is_an_error_with_its_billed_cost(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(overrides={"relevance": _failing("relevance", _billed("relevance", 0.02))})
    result = rate_offer_relevance(
        _candidate(), "offer-1", profile, settings.relevance_prefilter, llm, "run-1"
    )
    assert isinstance(result, QualifiedOffer)
    assert result.status == OfferStatus.ERROR
    assert result.error is not None
    assert "relevance" in result.error
    assert result.total_cost_usd == pytest.approx(0.02)


# --- 3. qualification: extraction, filters on what it read, score ---------------------------


# --- second relevance pass, on the full text of an offer first rated on a summary ----------


def _relevance_by_pass(summary: int, full_text: int) -> Handler:
    """Rates `summary` on a summary and `full_text` on the full text (its own prompt, which
    reads the source's facts)."""

    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        on_full_text = "<facts>" in str(messages[1].content)
        return RelevanceOutput(rating=full_text if on_full_text else summary, reason="because")

    return handler


def _rated_on_a_summary(
    llm: ScriptedLLM, profile: Profile, settings: Settings, *, details_read: bool = True
) -> OfferInProgress:
    """An offer rated as a result card, then completed by its detail page (or not)."""
    summary = _candidate().model_copy(update={"has_full_details": False})
    rated = rate_offer_relevance(
        summary, "offer-1", profile, settings.relevance_prefilter, llm, "run-1"
    )
    assert isinstance(rated, OfferInProgress)
    assert rated.relevance.read_full_text is False
    llm.calls.clear()
    completed = summary.model_copy(update={"has_full_details": details_read})
    return rated.model_copy(update={"candidate": completed})


def test_an_offer_rated_on_a_summary_is_rated_again_on_its_full_text(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(overrides={"relevance": _relevance_by_pass(summary=6, full_text=8)})
    offer = _rated_on_a_summary(llm, profile, settings)
    result = qualify_offer(offer, profile, llm, "run-1", settings.relevance_prefilter)
    assert _steps(llm) == ["relevance", "extract", "score"]
    assert result.relevance is not None
    assert (result.relevance.rating, result.relevance.read_full_text) == (8, True)
    assert result.status == OfferStatus.QUALIFIED
    assert len(result.costs) == 4  # both relevance passes, the extraction and the score


def test_the_full_text_below_the_threshold_stops_the_offer_before_the_extraction(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(overrides={"relevance": _relevance_by_pass(summary=6, full_text=1)})
    offer = _rated_on_a_summary(llm, profile, settings)
    result = qualify_offer(offer, profile, llm, "run-1", settings.relevance_prefilter)
    assert _steps(llm) == ["relevance"]
    assert (result.status, result.excluded_at) == (OfferStatus.EXCLUDED, FilterStage.RELEVANCE)
    assert result.relevance is not None and result.relevance.rating == 1


def test_no_second_pass_without_new_text(profile: Profile, settings: Settings) -> None:
    # Rated on the full text already, or a detail page that failed.
    llm = _llm()
    qualify_offer(
        _rated(llm, profile, settings),
        profile,
        llm,
        "run-1",
        settings.relevance_prefilter,
    )
    assert _steps(llm) == ["extract", "score"]
    llm = _llm()
    offer = _rated_on_a_summary(llm, profile, settings, details_read=False)
    qualify_offer(offer, profile, llm, "run-1", settings.relevance_prefilter)
    assert _steps(llm) == ["extract", "score"]


def test_a_relevant_offer_is_extracted_and_scored(profile: Profile, settings: Settings) -> None:
    llm = _llm(score=10)
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert _steps(llm) == ["extract", "score"]
    assert result.status == OfferStatus.QUALIFIED
    assert result.score is not None
    assert result.score.score == 100
    assert result.extracted is not None
    assert result.work_mode is not None
    assert result.relevance is not None  # carried over from the relevance step
    assert result.excluded_at is None


@pytest.mark.parametrize(("rating", "kept"), [(5, True), (4, False)])
def test_an_offer_scored_under_50_is_excluded_with_its_score(
    profile: Profile, settings: Settings, rating: int, kept: bool
) -> None:
    # Every criterion rated 5 gives 50, kept; rated 4, 40: never stored nor shown, yet seen.
    llm = _llm(score=rating)
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert result.score is not None and result.score.score == rating * 10
    if kept:
        assert result.status == OfferStatus.QUALIFIED and result.excluded_at is None
    else:
        assert result.status == OfferStatus.EXCLUDED
        assert result.excluded_at == FilterStage.SCORE
        assert result.unconfirmed_requirements == []
        assert [c.step for c in result.costs] == ["relevance", "extract", "score"]


def test_an_offer_whose_hours_the_profile_cannot_work_is_excluded_before_the_score(
    profile: Profile, settings: Settings
) -> None:
    def us_hours(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        # Quoted from the offer's text, as the code checks.
        quote = "Build agents with LangGraph"
        requirement = TimeZoneRequirement(utc_offset_min=-8, utc_offset_max=-5, quote=quote)
        return ExtractedOffer(
            work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE), time_zone=requirement
        )

    paris = TimeZoneRange(from_utc_offset=-1, to_utc_offset=3)
    limited = profile.model_copy(
        update={"work_mode": profile.work_mode.model_copy(update={"time_zones": paris})}
    )
    llm = _llm(extract=us_hours)
    result = qualify_offer(_rated(llm, limited, settings), limited, llm, "run-1", RELEVANCE)
    assert result.excluded_at == FilterStage.TIME_ZONE
    assert _steps(llm) == ["extract"]
    anywhere = profile.model_copy(
        update={"work_mode": profile.work_mode.model_copy(update={"time_zones": None})}
    )
    llm = _llm(extract=us_hours)  # a profile with no time zones keeps it
    kept = qualify_offer(_rated(llm, anywhere, settings), anywhere, llm, "run-1", RELEVANCE)
    assert kept.status == OfferStatus.QUALIFIED


@pytest.mark.parametrize(
    ("location_text", "place_of_work", "excluded"),
    [
        ("Lyon", None, True),  # 393 km from Paris
        ("Puteaux", None, False),
        (None, "Localisation : Lyon", True),  # the text's own words, when no location is read
        (None, None, False),  # no place: kept, to check
    ],
)
def test_qualification_places_a_hybrid_offer_by_what_the_extraction_read(
    location_text: str | None,
    place_of_work: str | None,
    excluded: bool,
    profile: Profile,
    settings: Settings,
) -> None:
    def hybrid_at(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        work_mode = WorkMode(remote_policy=RemotePolicy.HYBRID, place_of_work=place_of_work)
        return ExtractedOffer(work_mode=work_mode, location_text=location_text)

    near_paris = _remote_or_hybrid(profile)  # hybrid within 30 km of Paris
    llm = _llm(extract=hybrid_at)
    result = qualify_offer(_rated(llm, near_paris, settings), near_paris, llm, "run-1", RELEVANCE)
    if excluded:
        assert result.excluded_at == FilterStage.WORK_MODE
        assert result.work_mode is not None
        assert result.work_mode.reasons == ["outside_home_area"]
    else:
        assert result.status == OfferStatus.QUALIFIED


def test_without_full_remote_the_time_zones_are_not_checked(
    profile: Profile, settings: Settings
) -> None:
    def us_hours_near_paris(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        quote = "Build agents with LangGraph"
        requirement = TimeZoneRequirement(utc_offset_min=-8, utc_offset_max=-5, quote=quote)
        return ExtractedOffer(
            work_mode=WorkMode(remote_policy=RemotePolicy.HYBRID),
            location_text="Puteaux",
            time_zone=requirement,
        )

    hybrid_near_paris = WorkModePolicy(
        accepted=[RemotePolicy.HYBRID],
        countries=["FR"],
        residence_country="FR",
        time_zones=TimeZoneRange(from_utc_offset=-1, to_utc_offset=3),
        home_area=HomeArea(city_id=2988507, radius_km=30),
    )
    on_site = profile.model_copy(update={"work_mode": hybrid_near_paris})
    llm = _llm(extract=us_hours_near_paris)
    kept = qualify_offer(_rated(llm, on_site, settings), on_site, llm, "run-1", RELEVANCE)
    assert kept.status == OfferStatus.QUALIFIED


def test_all_steps_bill_in_order(profile: Profile, settings: Settings) -> None:
    llm = _llm(score=10)
    rated = rate_offer_relevance(
        _candidate(), "offer-1", profile, settings.relevance_prefilter, llm, "run-1"
    )
    assert isinstance(rated, OfferInProgress)
    result = qualify_offer(rated, profile, llm, "run-1", RELEVANCE)
    assert _steps(llm) == ["relevance", "extract", "score"]
    assert [c.step for c in result.costs] == ["relevance", "extract", "score"]
    assert result.total_cost_usd == pytest.approx(0.003)
    expected = {
        "run_id": "run-1",
        "offer_id": "offer-1",
        "source": "free_work",
    }
    assert [metadata for _, metadata in llm.calls] == [expected] * 3


def test_a_work_mode_read_in_the_text_can_exclude_before_scoring(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(extract=_extract(RemotePolicy.HYBRID))
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.WORK_MODE
    assert result.work_mode is not None
    assert result.extracted is not None
    assert result.score is None
    assert _steps(llm) == ["extract"]


def test_a_contract_read_in_the_text_can_exclude_before_scoring(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(extract=_extract(contracts=(ContractType.PERMANENT,)))
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.CONTRACT
    assert _steps(llm) == ["extract"]


@pytest.mark.parametrize(
    "contracts",
    [(), (ContractType.FREELANCE,), (ContractType.PERMANENT, ContractType.FREELANCE)],
)
def test_unknown_or_one_accepted_contract_type_is_scored(
    profile: Profile, settings: Settings, contracts: tuple[ContractType, ...]
) -> None:
    llm = _llm(extract=_extract(contracts=contracts))
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.QUALIFIED


def test_a_qualified_offer_lists_the_requirements_it_does_not_state(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(extract=_extract(RemotePolicy.UNKNOWN))
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.QUALIFIED
    assert result.unconfirmed_requirements == ["work_mode", "contract"]


def _extracted(
    policy: RemotePolicy = RemotePolicy.UNKNOWN, contracts: tuple[ContractType, ...] = ()
) -> ExtractedOffer:
    return ExtractedOffer(contract_types=list(contracts), work_mode=WorkMode(remote_policy=policy))


def test_what_the_text_or_the_source_states_confirms_a_requirement(profile: Profile) -> None:
    stated_in_text = _extracted(RemotePolicy.FULL_REMOTE, (ContractType.FREELANCE,))
    assert unconfirmed_requirements(_candidate(), stated_in_text, profile) == []
    declared = _stated(RemotePolicy.FULL_REMOTE, contracts=(ContractType.FREELANCE,))
    assert unconfirmed_requirements(declared, _extracted(), profile) == []


def test_a_hybrid_read_from_the_place_of_work_stays_to_check(profile: Profile) -> None:
    read_from_place = ExtractedOffer(
        contract_types=[ContractType.FREELANCE],
        work_mode=WorkMode(remote_policy=RemotePolicy.HYBRID, mode_from_place_of_work=True),
    )
    assert unconfirmed_requirements(_candidate(), read_from_place, profile) == ["work_mode"]


def test_a_profile_accepting_every_mode_and_contract_needs_neither_stated(
    profile: Profile,
) -> None:
    open_to_all = profile.model_copy(
        update={
            "work_mode": WorkModePolicy(
                accepted=[RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID, RemotePolicy.ONSITE],
                countries=["FR"],
                residence_country="FR",
            ),
            "contract_types": list(ContractType),
        }
    )
    assert unconfirmed_requirements(_candidate(), _extracted(), open_to_all) == []


def _accepting(profile: Profile, *durations: MissionDuration) -> Profile:
    return profile.model_copy(update={"durations": list(durations)})


def test_a_duration_its_source_states_outside_the_profile_s_excludes_before_any_call(
    profile: Profile,
) -> None:
    short = _candidate().model_copy(update={"facts": SourceFacts(duration=MissionDuration.SHORT)})
    long_only = _accepting(profile, MissionDuration.LONG)
    excluded = pre_filter_offer(short, "offer-1", long_only, "run-1")
    assert excluded is not None and excluded.excluded_at == FilterStage.DURATION
    assert pre_filter_offer(short, "offer-1", profile, "run-1") is None  # all three accepted


def test_a_duration_read_in_the_text_outside_the_profile_s_excludes_before_the_score(
    profile: Profile, settings: Settings
) -> None:
    def three_months(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return ExtractedOffer(
            duration_months=3, work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE)
        )

    long_only = _accepting(profile, MissionDuration.LONG)
    llm = _llm(extract=three_months)
    result = qualify_offer(_rated(llm, long_only, settings), long_only, llm, "run-1", RELEVANCE)
    assert result.excluded_at == FilterStage.DURATION
    assert _steps(llm) == ["extract"]


@pytest.mark.parametrize("budget", [None, 3000.0])
def test_an_unstated_duration_is_kept_and_marked_whatever_the_profile_accepts(
    profile: Profile, settings: Settings, budget: float | None
) -> None:
    # Taken as long for the inbox, but for a fixed price: never excluded on it, even by a
    # profile that refuses long missions, and its score sees no duration.
    def no_duration(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return ExtractedOffer(
            budget_min=budget,
            budget_max=budget,
            work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE),
            contract_types=[ContractType.FREELANCE],
        )

    short_only = _accepting(profile, MissionDuration.SHORT, MissionDuration.INTERMEDIATE)
    short_only = short_only.model_copy(update={"min_daily_rate": None})  # no work to count
    llm = _llm(extract=no_duration)
    result = qualify_offer(_rated(llm, short_only, settings), short_only, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.QUALIFIED
    assert result.unconfirmed_requirements == ["duration"]
    assert result.extracted is not None
    assumed = budget is None
    assert result.extracted.duration_assumed is assumed
    assert result.extracted.duration == (MissionDuration.LONG if assumed else None)
    assert _steps(llm)[-1] == "score"
    score_prompt = "\n".join(str(message.content) for message in llm.calls_messages[-1])
    assert '"duration": null' in score_prompt and "duration_assumed" not in score_prompt


def test_an_unknown_duration_is_kept_and_marked_when_the_profile_accepts_only_some(
    profile: Profile,
) -> None:
    stated = _extracted(RemotePolicy.FULL_REMOTE, (ContractType.FREELANCE,))
    long_only = _accepting(profile, MissionDuration.LONG)
    assert unconfirmed_requirements(_candidate(), stated, long_only) == ["duration"]
    assert unconfirmed_requirements(_candidate(), stated, profile) == []


def test_a_failed_extraction_is_an_error_with_the_costs_so_far(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(overrides={"extract": _failing("extract", _billed("extract", 0.07))})
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.ERROR
    assert result.error is not None
    assert "extract" in result.error
    assert result.relevance is not None  # what was learned before the failure is kept
    assert [c.step for c in result.costs] == ["relevance", "extract"]
    assert result.total_cost_usd == pytest.approx(0.001 + 0.07)


def test_a_failed_score_is_an_error_that_keeps_the_extraction(
    profile: Profile, settings: Settings
) -> None:
    llm = _llm(overrides={"score": _failing("score", _billed("score", 0.05))})
    result = qualify_offer(_rated(llm, profile, settings), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.ERROR
    assert result.error is not None
    assert "score" in result.error
    assert result.extracted is not None
    assert result.costs[-1] == _billed("score", 0.05)


def test_an_offer_without_url_has_no_address(profile: Profile, settings: Settings) -> None:
    llm = _llm()
    rated = rate_offer_relevance(
        _candidate(None), "offer-1", profile, settings.relevance_prefilter, llm, "run-1"
    )
    assert isinstance(rated, OfferInProgress)
    assert qualify_offer(rated, profile, llm, "run-1", RELEVANCE).urls_by_source == {}


# --- budget of fixed-price projects -------------------------------------------------------


def _with_budget(
    budget_max: float | None,
    daily_rate: float | None = None,
    currency: str | None = None,
    hourly_rate: float | None = None,
) -> OfferInProgress:
    facts = SourceFacts(
        budget_max=budget_max,
        daily_rate_min=daily_rate,
        hourly_rate_max=hourly_rate,
        currency=currency,
    )
    candidate = _candidate().model_copy(update={"facts": facts})
    return OfferInProgress(offer_id="offer-1", candidate=candidate, relevance=KEPT)


@pytest.mark.parametrize("budget_max", [500.0, 1000.0])
def test_a_project_whose_budget_cannot_reach_the_minimum_is_excluded_before_any_call(
    profile: Profile, budget_max: float
) -> None:
    profile = profile.model_copy(update={"min_project_budget": 1000})
    llm = _llm()
    result = qualify_offer(_with_budget(budget_max), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.BUDGET
    assert llm.calls == []


@pytest.mark.parametrize(
    ("euros", "currency", "excluded"),
    [
        (950.0, "USD", True),
        (1050.0, "USD", False),
        (950.0, "GBP", True),
        (1050.0, "GBP", False),
        (1.0, "CHF", False),  # not converted
    ],
)
def test_a_budget_is_compared_in_euros(
    profile: Profile, euros: float, currency: str, excluded: bool
) -> None:
    profile = profile.model_copy(update={"min_project_budget": 1000})
    budget_max = _in(currency, euros) if currency in UNITS_PER_EURO else euros
    result = qualify_offer(
        _with_budget(budget_max, currency=currency),
        profile,
        _llm(),
        "run-1",
        RELEVANCE,
    )
    assert (result.excluded_at == FilterStage.BUDGET) is excluded


def test_an_offer_listed_in_full_under_the_minimum_budget_is_excluded_by_the_pre_filter(
    profile: Profile,
) -> None:
    # A source that lists full offers with their budget states it at collection, so no relevance
    # call is paid for a project the code excludes anyway.
    profile = profile.model_copy(update={"min_project_budget": 1000})
    candidate = _with_budget(500.0).candidate
    result = pre_filter_offer(candidate, "offer-1", profile, "run-1")
    assert result is not None
    assert result.excluded_at == FilterStage.BUDGET
    summary_only = candidate.model_copy(update={"has_full_details": False})
    assert pre_filter_offer(summary_only, "offer-1", profile, "run-1") is None


def test_a_budget_bracket_from_a_summary_never_excludes(profile: Profile) -> None:
    # The detail page, which may show a daily rate, could not be read.
    profile = profile.model_copy(update={"min_project_budget": 1000})
    offer = _with_budget(500.0)
    summary_only = offer.candidate.model_copy(update={"has_full_details": False})
    llm = _llm()
    result = qualify_offer(
        offer.model_copy(update={"candidate": summary_only}),
        profile,
        llm,
        "r",
        RELEVANCE,
    )
    assert result.excluded_at != FilterStage.BUDGET
    assert _steps(llm)[0] == "extract"


@pytest.mark.parametrize(
    ("budget_max", "daily_rate", "minimum"),
    [
        (10000.0, None, 1000),  # the budget reaches the minimum
        (None, None, 1000),  # no stated budget
        (500.0, 400.0, 1000),  # a daily rate: not a fixed-price project
        (500.0, None, None),  # no minimum in the profile
    ],
)
def test_other_projects_go_on_to_extraction(
    profile: Profile, budget_max: float | None, daily_rate: float | None, minimum: int | None
) -> None:
    profile = profile.model_copy(update={"min_project_budget": minimum})
    llm = _llm()
    result = qualify_offer(_with_budget(budget_max, daily_rate), profile, llm, "run-1", RELEVANCE)
    assert result.excluded_at != FilterStage.BUDGET
    assert _steps(llm)[0] == "extract"


def test_an_hourly_rate_is_not_a_fixed_price_project(profile: Profile) -> None:
    profile = profile.model_copy(update={"min_project_budget": 1000, "min_daily_rate": None})
    llm = _llm()
    result = qualify_offer(
        _with_budget(500.0, currency="USD", hourly_rate=80.0),
        profile,
        llm,
        "run-1",
        RELEVANCE,
    )
    assert result.excluded_at != FilterStage.BUDGET
    assert _steps(llm)[0] == "extract"


# --- a fixed price over the work's estimated days ---------------------------------------------


def _effort(days_min: float | None, days_max: float | None = None) -> Handler:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return EffortEstimate(
            counted="Two integrations and a dashboard.",
            effort_days_min=days_min,
            effort_days_max=days_max,
        )

    return handler


def _no_rate() -> Handler:
    """An extraction that reads no rate, so the source's budget is the offer's only pay."""

    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE))

    return handler


def _fixed_price_llm(effort: Handler) -> ScriptedLLM:
    return _llm(extract=_no_rate(), overrides={"effort": effort})


def _rate_floor(profile: Profile) -> Profile:
    return profile.model_copy(update={"min_daily_rate": 400, "min_project_budget": None})


@pytest.mark.parametrize(
    ("budget", "days_min", "days_max", "excluded"),
    [
        (3000.0, 20.0, 35.0, True),  # 150 a day over the fewest days
        (3000.0, 5.0, 10.0, False),  # 600 a day
        (3000.0, 7.5, 15.0, False),  # exactly 400 a day: the minimum is reached
        (3000.0, None, 20.0, True),  # a single figure counts as the fewest days
        (3000.0, None, None, False),  # the work could not be counted
    ],
)
def test_a_fixed_price_is_excluded_when_the_fewest_days_pay_under_the_minimum(
    profile: Profile,
    budget: float,
    days_min: float | None,
    days_max: float | None,
    excluded: bool,
) -> None:
    llm = _fixed_price_llm(_effort(days_min, days_max))
    result = qualify_offer(_with_budget(budget), _rate_floor(profile), llm, "run-1", RELEVANCE)
    assert _steps(llm)[:2] == ["extract", "effort"]
    assert result.effort is not None
    assert result.effort.effort_days_min == days_min
    if excluded:
        assert result.status == OfferStatus.EXCLUDED
        assert result.excluded_at == FilterStage.FIXED_PRICE_RATE
        assert "score" not in _steps(llm)  # the score is not paid for
    else:
        assert result.status == OfferStatus.QUALIFIED
        assert _steps(llm)[-1] == "score"
    assert [cost.step for cost in result.costs] == _steps(llm)


def test_a_fixed_price_in_dollars_is_compared_in_euros(profile: Profile) -> None:
    # Over 10 days, 4,010 euros reach the minimum of 400 a day; 3,999 dollars, 3,609 euros, miss it.
    llm = _fixed_price_llm(_effort(10.0))
    reached = qualify_offer(
        _with_budget(_in("USD", 4010.0), currency="USD"),
        _rate_floor(profile),
        llm,
        "run-1",
        RELEVANCE,
    )
    assert reached.status == OfferStatus.QUALIFIED
    missed = qualify_offer(
        _with_budget(3999.0, currency="USD"), _rate_floor(profile), llm, "run-1", RELEVANCE
    )
    assert missed.excluded_at == FilterStage.FIXED_PRICE_RATE


@pytest.mark.parametrize(
    ("budget", "currency", "extract", "minimum"),
    [
        (None, None, _no_rate(), 400),  # no fixed price
        (3000.0, None, _extract(), 400),  # the text states a daily rate: no fixed price
        (3000.0, "CHF", _no_rate(), 400),  # a currency the project does not convert
        (3000.0, None, _no_rate(), None),  # no minimum daily rate to compare with
    ],
)
def test_no_estimate_is_paid_without_a_fixed_price_and_a_minimum_to_compare(
    profile: Profile,
    budget: float | None,
    currency: str | None,
    extract: Handler,
    minimum: int | None,
) -> None:
    profile = profile.model_copy(update={"min_daily_rate": minimum, "min_project_budget": None})
    llm = _llm(extract=extract, overrides={"effort": _effort(100.0)})
    result = qualify_offer(
        _with_budget(budget, currency=currency), profile, llm, "run-1", RELEVANCE
    )
    assert "effort" not in _steps(llm)
    assert result.effort is None
    assert result.status == OfferStatus.QUALIFIED


def test_a_budget_bracket_from_a_summary_is_no_fixed_price(profile: Profile) -> None:
    # A site may list a daily-rate project in a budget bracket and show the rate on its page,
    # which could not be read: the bracket alone never excludes, nor pays an estimate.
    offer = _with_budget(10_000.0)
    summary_only = offer.candidate.model_copy(update={"has_full_details": False})
    llm = _fixed_price_llm(_effort(100.0))
    result = qualify_offer(
        offer.model_copy(update={"candidate": summary_only}),
        _rate_floor(profile),
        llm,
        "run-1",
        RELEVANCE,
    )
    assert "effort" not in _steps(llm)
    assert result.status == OfferStatus.QUALIFIED


def test_the_estimate_reads_neither_the_price_nor_the_site_s_duration(profile: Profile) -> None:
    offer = _with_budget(3000.0)
    facts = offer.candidate.facts.model_copy(update={"duration_text": "3 to 6 months"})
    offer = offer.model_copy(
        update={"candidate": offer.candidate.model_copy(update={"facts": facts})}
    )
    llm = _fixed_price_llm(_effort(5.0))
    qualify_offer(offer, _rate_floor(profile), llm, "run-1", RELEVANCE)
    prompt = str(llm.calls_messages[1][-1].content)  # the offer, in the human part
    assert "Build agents with LangGraph." in prompt
    assert "3000" not in prompt
    assert "3 to 6 months" not in prompt


def test_a_failed_estimate_is_an_error_with_the_costs_so_far(profile: Profile) -> None:
    billed = _billed("effort", 0.002)
    llm = _fixed_price_llm(_failing("effort", billed))
    result = qualify_offer(_with_budget(3000.0), _rate_floor(profile), llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.ERROR
    assert result.extracted is not None
    assert [cost.step for cost in result.costs] == ["extract", "effort"]


# --- a pay read in the text -----------------------------------------------------------------


def _reads(**pay: object) -> Handler:
    """An extraction that reads this pay in the text, and nothing else of note."""

    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE), **pay)

    return handler


def _upwork_job(budget: float | None = None) -> OfferInProgress:
    """A job of a site whose amounts are in dollars, listed in full, with a fixed price or none."""
    return _with_budget(budget, currency="USD")


def test_a_budget_only_in_the_text_is_held_to_the_minimum_budget(profile: Profile) -> None:
    profile = profile.model_copy(update={"min_project_budget": 1500, "min_daily_rate": None})
    llm = _llm(extract=_reads(budget_min=1000, budget_max=1200))
    result = qualify_offer(_upwork_job(), profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.BUDGET
    assert result.extracted is not None
    assert result.extracted.budget_currency == "USD"  # the site's currency
    assert _steps(llm) == ["extract"]


def test_a_budget_in_the_text_of_a_summary_whose_page_was_not_read_never_excludes(
    profile: Profile,
) -> None:
    profile = profile.model_copy(update={"min_project_budget": 1500, "min_daily_rate": 400})
    offer = _upwork_job()
    summary_only = offer.candidate.model_copy(update={"has_full_details": False})
    llm = _llm(extract=_reads(budget_max=500), overrides={"effort": _effort(100.0)})
    result = qualify_offer(
        offer.model_copy(update={"candidate": summary_only}), profile, llm, "run-1", RELEVANCE
    )
    assert result.status == OfferStatus.QUALIFIED
    assert "effort" not in _steps(llm)


def test_a_budget_in_the_text_beside_a_rate_the_source_states_is_no_fixed_price(
    profile: Profile,
) -> None:
    profile = profile.model_copy(update={"min_project_budget": 1500, "min_daily_rate": 400})
    llm = _llm(extract=_reads(budget_max=500), overrides={"effort": _effort(100.0)})
    result = qualify_offer(
        _with_budget(None, currency="USD", hourly_rate=80.0), profile, llm, "run-1", RELEVANCE
    )
    assert result.status == OfferStatus.QUALIFIED
    assert "effort" not in _steps(llm)


def test_a_budget_only_in_the_text_is_held_to_the_minimum_daily_rate_over_its_days(
    profile: Profile,
) -> None:
    # "$1,500-$2,500": the top, about 2,256 euros, over the fewest 10 days pays under 400 a day.
    llm = _llm(
        extract=_reads(budget_min=1500, budget_max=2500), overrides={"effort": _effort(10.0, 15.0)}
    )
    result = qualify_offer(_upwork_job(), _rate_floor(profile), llm, "run-1", RELEVANCE)
    assert result.excluded_at == FilterStage.FIXED_PRICE_RATE
    assert _steps(llm) == ["extract", "effort"]


def test_the_source_s_budget_prevails_over_the_text_s(profile: Profile) -> None:
    # Over 10 days, the source's 3,000 euros pay 300 a day; the text's 10,000 would pay 1,000.
    llm = _llm(
        extract=_reads(budget_max=10_000, budget_currency="EUR"),
        overrides={"effort": _effort(10.0)},
    )
    result = qualify_offer(_with_budget(3000.0), _rate_floor(profile), llm, "run-1", RELEVANCE)
    assert result.excluded_at == FilterStage.FIXED_PRICE_RATE


def test_a_monthly_pay_listed_as_a_fixed_price_under_the_minimum_budget_stops_at_the_pre_filter(
    profile: Profile,
) -> None:
    # The text is not read yet: the source's amount is held to the minimum budget, as a budget.
    profile = profile.model_copy(update={"min_project_budget": 1500})
    result = pre_filter_offer(_upwork_job(1000.0).candidate, "offer-1", profile, "run-1")
    assert result is not None
    assert result.excluded_at == FilterStage.BUDGET


def test_a_monthly_pay_listed_as_a_fixed_price_is_held_to_the_minimum_daily_rate(
    profile: Profile,
) -> None:
    # $2,500 a month, which the source listed as a fixed price: $125 a day over 20 days.
    llm = _llm(
        extract=_reads(monthly_pay_min=2500, monthly_pay_max=2500),
        overrides={"effort": _effort(None)},
    )
    result = qualify_offer(_upwork_job(2500.0), _rate_floor(profile), llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.DAILY_RATE
    assert _steps(llm) == ["extract"]  # no fixed price, so no estimate


@pytest.mark.parametrize(
    ("monthly", "currency", "excluded"),
    [
        (7900.0, "EUR", True),  # 395 a day over 20 working days
        (8000.0, "EUR", False),  # exactly 400 a day: the minimum is reached
        (9000.0, None, False),  # 450 a day, in euros when no currency is stated
        (7900.0 * UNITS_PER_EURO["USD"], "USD", True),  # converted before the comparison
        (8100.0 * UNITS_PER_EURO["USD"], "USD", False),
        (1.0, "CHF", False),  # a currency the project does not convert
    ],
)
def test_a_monthly_pay_is_compared_with_the_minimum_over_twenty_working_days(
    profile: Profile, monthly: float, currency: str | None, excluded: bool
) -> None:
    llm = _llm(extract=_reads(monthly_pay_max=monthly, monthly_pay_currency=currency))
    result = qualify_offer(
        OfferInProgress(offer_id="offer-1", candidate=_candidate(), relevance=KEPT),
        _rate_floor(profile),
        llm,
        "run-1",
        RELEVANCE,
    )
    assert (result.excluded_at == FilterStage.DAILY_RATE) is excluded
    assert "effort" not in _steps(llm)


def test_a_monthly_pay_gives_way_to_a_daily_or_hourly_rate(profile: Profile) -> None:
    # The text's daily rate is compared, not its monthly figure.
    llm = _llm(extract=_reads(daily_rate_max=500, monthly_pay_max=4000))
    offer = OfferInProgress(offer_id="offer-1", candidate=_candidate(), relevance=KEPT)
    result = qualify_offer(offer, _rate_floor(profile), llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.QUALIFIED
    # A floor alone on the hourly rate excludes nothing, whatever the monthly figure.
    assert not rate_too_low(
        400, hourly_rate=(20, None), monthly_pay_a_day=(100, 100), monthly_currency="EUR"
    )


def test_an_employee_s_monthly_salary_is_not_held_to_the_minimum_daily_rate(
    profile: Profile,
) -> None:
    profile = _rate_floor(profile).model_copy(update={"contract_types": list(ContractType)})
    llm = _llm(extract=_reads(monthly_pay_max=4000, contract_types=[ContractType.PERMANENT]))
    offer = OfferInProgress(offer_id="offer-1", candidate=_candidate(), relevance=KEPT)
    result = qualify_offer(offer, profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.QUALIFIED


# --- daily rate -----------------------------------------------------------------------------


def _with_rate(rate_min: float | None, rate_max: float | None) -> OfferCandidate:
    facts = SourceFacts(daily_rate_min=rate_min, daily_rate_max=rate_max)
    return _candidate().model_copy(update={"facts": facts})


def test_pre_filter_excludes_a_stated_daily_rate_below_the_minimum(profile: Profile) -> None:
    assert profile.min_daily_rate == 550
    result = pre_filter_offer(_with_rate(400, 500), "offer-1", profile, "run-1")
    assert result is not None
    assert result.excluded_at == FilterStage.DAILY_RATE


@pytest.mark.parametrize(
    ("rate_min", "rate_max"),
    # unknown, the top reaches 550, or only a floor (it may pay more)
    [(None, None), (500, 600), (None, 550), (400, None)],
)
def test_pre_filter_keeps_an_unknown_rate_or_one_whose_top_reaches_the_minimum(
    profile: Profile, rate_min: float | None, rate_max: float | None
) -> None:
    assert pre_filter_offer(_with_rate(rate_min, rate_max), "offer-1", profile, "run-1") is None


def test_an_extracted_daily_rate_below_the_minimum_is_excluded_before_the_score(
    profile: Profile,
) -> None:
    def low_rate(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return ExtractedOffer(
            daily_rate_min=400,
            daily_rate_max=400,
            work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE),
        )

    llm = _llm(extract=low_rate)
    offer = OfferInProgress(offer_id="offer-1", candidate=_candidate(), relevance=KEPT)
    result = qualify_offer(offer, profile, llm, "run-1", RELEVANCE)
    assert result.status == OfferStatus.EXCLUDED
    assert result.excluded_at == FilterStage.DAILY_RATE
    assert _steps(llm) == ["extract"]


def _in(currency: str, euros: float) -> float:
    """`euros` as an amount in `currency`, at the project's rates."""
    return euros * UNITS_PER_EURO[currency]


@pytest.mark.parametrize(
    ("euros", "currency", "excluded"),
    [
        (500, "EUR", True),
        (500, None, True),  # no currency: euros
        (530, "USD", True),
        (570, "USD", False),
        (530, "GBP", True),
        (570, "GBP", False),
    ],
)
def test_a_daily_rate_is_compared_in_euros(
    profile: Profile, euros: float, currency: str | None, excluded: bool
) -> None:
    assert profile.min_daily_rate == 550
    rate = _in(currency or "EUR", euros)
    assert (
        rate_too_low(profile.min_daily_rate, daily_rate=(rate, rate), daily_currency=currency)
        is excluded
    )


def test_a_rate_in_another_currency_never_excludes(profile: Profile) -> None:
    # Not converted: shown in its currency, never excluded.
    assert not rate_too_low(profile.min_daily_rate, daily_rate=(1, 1), daily_currency="CHF")
    assert not rate_too_low(profile.min_daily_rate, hourly_rate=(1, 1), hourly_currency="CAD")


@pytest.mark.parametrize(
    ("euros_a_day", "currency", "excluded"),
    [(530, "EUR", True), (570, "EUR", False), (530, "USD", True), (570, "USD", False)],
)
def test_an_hourly_rate_is_compared_over_a_working_day(
    profile: Profile, euros_a_day: float, currency: str, excluded: bool
) -> None:
    hourly = _in(currency, euros_a_day) / HOURS_PER_DAY
    assert (
        rate_too_low(profile.min_daily_rate, hourly_rate=(None, hourly), hourly_currency=currency)
        is excluded
    )


def test_a_daily_rate_prevails_over_an_hourly_one(profile: Profile) -> None:
    # A daily rate that reaches the minimum, or only its floor, keeps the offer whatever the
    # hourly rate it also states.
    for daily in [(500, 700), (600, None)]:
        assert not rate_too_low(
            profile.min_daily_rate,
            daily_rate=daily,
            daily_currency="EUR",
            hourly_rate=(None, 10),
            hourly_currency="EUR",
        )


def test_the_pre_filter_excludes_an_hourly_rate_in_dollars_before_any_call(
    profile: Profile,
) -> None:
    low = SourceFacts(currency="USD", hourly_rate_min=30, hourly_rate_max=45)  # $360 a day
    result = pre_filter_offer(
        _candidate().model_copy(update={"facts": low}), "offer-1", profile, "run-1"
    )
    assert result is not None
    assert result.excluded_at == FilterStage.DAILY_RATE
    high = SourceFacts(currency="USD", hourly_rate_min=50, hourly_rate_max=90)
    candidate = _candidate().model_copy(update={"facts": high})
    assert pre_filter_offer(candidate, "offer-1", profile, "run-1") is None


def test_an_hourly_rate_the_extraction_reads_is_compared_before_the_score(
    profile: Profile,
) -> None:
    def low_rate(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return ExtractedOffer(
            hourly_rate_min=40,
            hourly_rate_max=50,
            hourly_rate_currency="GBP",  # £400 a day at most, under 550 euros
            work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE),
        )

    llm = _llm(extract=low_rate)
    offer = OfferInProgress(offer_id="offer-1", candidate=_candidate(), relevance=KEPT)
    result = qualify_offer(offer, profile, llm, "run-1", RELEVANCE)
    assert result.excluded_at == FilterStage.DAILY_RATE
    assert _steps(llm) == ["extract"]


def test_no_minimum_daily_rate_keeps_every_rate(profile: Profile) -> None:
    profile = profile.model_copy(update={"min_daily_rate": None})
    assert pre_filter_offer(_with_rate(100, 100), "offer-1", profile, "run-1") is None
