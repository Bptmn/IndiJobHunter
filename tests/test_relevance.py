from datetime import UTC, datetime

import pytest
from fakes import ScriptedLLM
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from indijobhunter.analysis.relevance import RelevanceOutput, rate_relevance
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import RelevanceConfig
from indijobhunter.domain.items import OfferCandidate, SourceFacts


def _candidate(*, listed_in_full: bool = True) -> OfferCandidate:
    return OfferCandidate(
        candidate_id="free_work:1",
        source="free_work",
        native_id="1",
        url=None,
        published_at=datetime(2026, 10, 1, tzinfo=UTC),
        title="Python engineer",
        text="x" * 1000 + "TAIL",
        facts=SourceFacts(skills=["Python", "LangGraph"], company="Example Labs"),
        has_full_details=listed_in_full,
    )


def _llm(rating: int) -> ScriptedLLM:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return RelevanceOutput(rating=rating, reason="because")

    return ScriptedLLM({"relevance": handler})


@pytest.mark.parametrize(("rating", "passed"), [(2, False), (3, True), (9, True)])
def test_threshold_applied(profile: Profile, rating: int, passed: bool) -> None:
    verdict, cost = rate_relevance(
        _candidate(), profile, RelevanceConfig(threshold=3), _llm(rating), {}
    )
    assert verdict.rating == rating
    assert verdict.passed is passed
    assert verdict.reason == "because"
    assert cost.step == "relevance"


def test_metadata_forwarded(profile: Profile) -> None:
    llm = _llm(5)
    rate_relevance(_candidate(), profile, RelevanceConfig(), llm, {"offer_id": "o1"})
    assert llm.calls == [("relevance", {"offer_id": "o1"})]


def test_a_summary_is_rated_on_its_start_with_the_profile_and_skills(profile: Profile) -> None:
    llm = _llm(5)
    verdict, _ = rate_relevance(
        _candidate(listed_in_full=False), profile, RelevanceConfig(), llm, {}
    )
    sent = " ".join(str(m.content) for m in llm.calls_messages[0])
    assert "Alex Martin" in sent
    assert "example-ai-engineer" not in sent
    assert "Python engineer" in sent
    assert "LangGraph" in sent
    assert "TAIL" not in sent
    assert verdict.read_full_text is False


def test_an_offer_listed_in_full_is_rated_on_its_full_text_and_facts(profile: Profile) -> None:
    # Its first 600 characters are often the company's presentation: the work comes after.
    llm = _llm(5)
    verdict, _ = rate_relevance(_candidate(), profile, RelevanceConfig(), llm, {})
    system, human = llm.calls_messages[0]
    assert "full text" in str(system.content)
    assert "TAIL" in str(human.content)
    assert "<facts>" in str(human.content) and "Example Labs" in str(human.content)
    assert verdict.read_full_text is True
    assert llm.calls == [("relevance", {})]


def test_a_long_text_is_cut_before_it_reaches_the_model(profile: Profile) -> None:
    # docs/privacy.md promises 6,000 characters at most.
    long = _candidate().model_copy(update={"text": "x" * 20_000 + "TAIL"})
    llm = _llm(5)
    rate_relevance(long, profile, RelevanceConfig(), llm, {})
    human = str(llm.calls_messages[0][1].content)
    assert "x" * 6000 in human
    assert "x" * 6001 not in human and "TAIL" not in human


@pytest.mark.parametrize("listed_in_full", [True, False])
def test_the_reason_comes_before_the_rating_in_english_and_the_second_person(
    profile: Profile, listed_in_full: bool
) -> None:
    # A model writes the fields in order: it reasons, then rates.
    assert list(RelevanceOutput.model_fields) == ["reason", "rating"]
    llm = _llm(5)
    rate_relevance(_candidate(listed_in_full=listed_in_full), profile, RelevanceConfig(), llm, {})
    system = str(llm.calls_messages[0][0].content)
    assert "in English" in system
    assert 'addressing the person as "you"' in system
    assert "ISO 639-1" not in system
