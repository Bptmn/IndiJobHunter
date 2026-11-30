from datetime import UTC, datetime

from fakes import ScriptedLLM
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from indijobhunter.analysis.criteria import SCORING_CRITERIA
from indijobhunter.analysis.extract import MAX_ANALYSED_TEXT_CHARS
from indijobhunter.analysis.scoring import CriteriaRatingOutput, CriterionRating, rate_criteria
from indijobhunter.config.profile import Profile
from indijobhunter.domain.items import (
    ExtractedOffer,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    WorkMode,
)


def _candidate() -> OfferCandidate:
    return OfferCandidate(
        candidate_id="free_work:1",
        source="free_work",
        native_id="1",
        url=None,
        published_at=datetime(2026, 10, 1, tzinfo=UTC),
        title="LLM agents mission",
        text="Build agents with LangGraph.",
        facts=SourceFacts(daily_rate_min=500),
    )


def _extracted(**overrides: float | None) -> ExtractedOffer:
    return ExtractedOffer(
        work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE),
        stack=["Python"],
        **overrides,
    )


def _llm(rating: int = 10) -> ScriptedLLM:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        ids = [criterion.id for criterion in SCORING_CRITERIA]
        return CriteriaRatingOutput(
            ratings=[
                CriterionRating(criterion_id=i, rating=rating, explanation="because") for i in ids
            ],
            justification="Great match.",
        )

    return ScriptedLLM({"score": handler})


def test_prompt_lists_the_criteria(profile: Profile) -> None:
    llm = _llm()
    rate_criteria(_candidate(), _extracted(daily_rate_max=700), profile, llm, {})
    sent = " ".join(str(m.content) for m in llm.calls_messages[0])
    assert all(f"`{criterion.id}`" in sent for criterion in SCORING_CRITERIA)
    # Exclusions in code or in the relevance filter, not criteria.
    assert "`exclusions`" not in sent
    assert "`daily_rate`" not in sent


def test_prompt_contains_profile_offer_and_extracted_json(profile: Profile) -> None:
    llm = _llm()
    rate_criteria(_candidate(), _extracted(), profile, llm, {})
    sent = " ".join(str(m.content) for m in llm.calls_messages[0])
    assert "Alex Martin" in sent
    assert "example-ai-engineer" not in sent
    assert "LLM agents mission" in sent
    assert "Build agents with LangGraph." in sent
    assert '"remote_policy": "full_remote"' in sent


def test_a_very_long_offer_is_read_up_to_the_bound(profile: Profile) -> None:
    long_text = "Build agents. " + "x" * (2 * MAX_ANALYSED_TEXT_CHARS) + " Rate at the end."
    candidate = _candidate().model_copy(update={"text": long_text})
    llm = _llm()
    rate_criteria(candidate, _extracted(), profile, llm, {})
    human = str(llm.calls_messages[0][-1].content)
    assert "Build agents." in human
    assert "Rate at the end." not in human
    assert len(human) < MAX_ANALYSED_TEXT_CHARS + 2_000


def test_rate_criteria_builds_result(profile: Profile) -> None:
    llm = _llm(10)
    result, cost = rate_criteria(_candidate(), _extracted(daily_rate_max=700), profile, llm, {})
    assert result.score == 100
    assert cost.step == "score"


def test_metadata_forwarded(profile: Profile) -> None:
    llm = _llm()
    rate_criteria(_candidate(), _extracted(), profile, llm, {"offer_id": "o1"})
    assert llm.calls == [("score", {"offer_id": "o1"})]


def test_prompt_tells_llm_to_follow_criterion_guidance_before_default(profile: Profile) -> None:
    llm = _llm()
    rate_criteria(_candidate(), _extracted(), profile, llm, {})
    system = str(llm.calls_messages[0][0].content)
    assert "follow that description, including when the offer says nothing about it" in system
    assert "Only for a criterion whose description gives no such guidance" in system


def test_prompt_shows_neither_weights_nor_filters(profile: Profile) -> None:
    # Code applies the weights; the contract types fed a filter the offer passed.
    llm = _llm()
    rate_criteria(_candidate(), _extracted(), profile, llm, {})
    sent = " ".join(str(m.content) for m in llm.calls_messages[0])
    assert "weight" not in sent
    assert "accepted_contract_types" not in sent
    assert "looking_for" in str(llm.calls_messages[0][0].content)  # the profile, in the system part


def test_explanations_come_before_ratings_in_english_and_the_second_person(
    profile: Profile,
) -> None:
    # A model writes the fields in order: it explains, then rates.
    assert list(CriterionRating.model_fields) == ["criterion_id", "explanation", "rating"]
    llm = _llm()
    rate_criteria(_candidate(), _extracted(), profile, llm, {})
    system = str(llm.calls_messages[0][0].content)
    assert "in English" in system
    assert 'addressing the person as "you"' in system
    assert "ISO 639-1" not in system
