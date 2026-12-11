import pytest
from fakes import ScriptedLLM
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from indijobhunter.analysis.criteria import SCORING_CRITERIA
from indijobhunter.analysis.search_keywords import (
    MAX_PROPOSED_KEYWORDS,
    MAX_PROPOSED_TITLE_EXCLUSIONS,
    MIN_PROPOSED_TITLE_EXCLUSIONS,
    SearchKeywordsOutput,
    clean_keywords,
    generate_search_keywords,
)
from indijobhunter.config.profile import Profile


def _llm(
    keywords: list[str], rationale: str = "because", title_exclusions: list[str] | None = None
) -> ScriptedLLM:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return SearchKeywordsOutput(
            keywords=keywords, title_exclusions=title_exclusions or [], rationale=rationale
        )

    return ScriptedLLM({"search_keywords": handler})


# Post-processing ---------------------------------------------------------------------------


def test_clean_keywords_strips_drops_empties_and_dedupes_case_insensitively() -> None:
    raw = ["  IA  ", "", "   ", "ia", "LLM", "Llm", "agents IA", "RAG"]
    assert clean_keywords(raw, max_keywords=12) == ["IA", "LLM", "agents IA", "RAG"]


def test_clean_keywords_drops_items_longer_than_40_chars() -> None:
    too_long = "a" * 41
    exactly = "b" * 40
    assert clean_keywords([too_long, exactly, "RAG"], max_keywords=12) == [exactly, "RAG"]


def test_clean_keywords_caps_after_cleaning_and_keeps_order() -> None:
    raw = ["", "one", "ONE", "two", "three", "four"]
    assert clean_keywords(raw, max_keywords=3) == ["one", "two", "three"]


# Generation --------------------------------------------------------------------------------


def test_generate_calls_the_step_and_post_processes(profile: Profile) -> None:
    llm = _llm([" RAG ", "rag", "Agents IA", "x" * 50, "MCP"])
    generated = generate_search_keywords(profile, llm, {"run_id": "r1"})

    assert generated.keywords == ["RAG", "Agents IA", "MCP"]
    assert generated.title_exclusions == []
    assert generated.rationale == "because"
    assert generated.cost.step == "search_keywords"
    assert llm.calls == [("search_keywords", {"run_id": "r1"})]


def test_prompt_carries_what_the_profile_looks_for_and_its_skills_but_not_scoring(
    profile: Profile,
) -> None:
    llm = _llm(["RAG"])
    generate_search_keywords(profile, llm, {})
    system, human = llm.calls_messages[0]

    assert isinstance(system, SystemMessage)
    assert isinstance(human, HumanMessage)
    content = str(human.content)
    assert "<profile>" in content and "</profile>" in content
    assert "Level-1 support" in content  # what it avoids
    assert profile.identity.skills[0] in content
    assert SCORING_CRITERIA[0].description not in content
    assert str(MAX_PROPOSED_KEYWORDS) in content + str(system.content)


def test_prompt_guides_toward_short_precise_mission_titles_first(
    profile: Profile,
) -> None:
    llm = _llm(["RAG"])
    generate_search_keywords(profile, llm, {})
    system = str(llm.calls_messages[0][0].content)

    assert "one or two words" in system  # 3+ word phrases need every word, so they find nothing
    assert "three or more words" in system
    assert "order of priority" in system  # the interface keeps ten of twenty
    assert "Put first the precise titles" in system  # generic first flooded the runs (2026-11-08)
    assert "at most two" in system  # broad terms of the field, last
    assert "French and English" in system
    assert "derived from the profile" in system  # nothing hard-coded for a user
    assert "generic beyond the field" in system
    assert "searches by meaning" in system  # LinkedIn reads short or common words loosely
    assert "also means something common outside the field" in system
    assert "even when the person's own words use it" in system
    # A prompt for every user: no example from one user's field (2026-12-11).
    assert "agent IA" not in system and "AI automation" not in system
    # Mission titles, not the tools a profile cites: a search on a tool the person only uses
    # (a scheduling or form app) finds offers of every trade, or none (2026-12-11).
    assert "Each keyword names a mission" in system
    assert "the market hires people for that tool" in system
    assert "offers are titled after it" in system
    assert "uses inside a wider mission" in system
    assert "When in doubt, leave the tool out" in system
    assert "the tools, frameworks, protocols and products it cites" not in system
    # No list of an example field's broad terms to copy: the model copied the last one verbatim.
    assert "intelligence artificielle" not in system and "IA générative" not in system


def test_output_requires_at_least_one_keyword() -> None:
    with pytest.raises(ValueError):
        SearchKeywordsOutput(keywords=[], title_exclusions=[], rationale="nothing")


# Title words --------------------------------------------------------------------------------


def test_title_words_never_match_the_profiles_own_words(profile: Profile) -> None:
    skill = profile.identity.skills[0]
    proposed = [
        " Télévendeur ",
        "télévendeur",  # a duplicate
        "Java",
        "RAG",  # one of the proposed keywords
        skill.upper(),  # one of the skills, in other capitals
        "Agents",  # a word of a keyword ("Agents IA")
        "x" * 41,  # too long
    ]
    llm = _llm(["RAG", "Agents IA"], title_exclusions=proposed)
    generated = generate_search_keywords(profile, llm, {})

    assert generated.title_exclusions == ["Télévendeur", "Java"]


def test_a_title_word_the_profile_has_is_never_proposed_again(profile: Profile) -> None:
    has = profile.model_copy(update={"title_exclusions": ["Testeur"]})
    llm = _llm(["RAG"], title_exclusions=["testeur ", "Java"])
    assert generate_search_keywords(has, llm, {}).title_exclusions == ["Java"]


def test_title_words_are_capped(profile: Profile) -> None:
    proposed = [f"Metier{n}" for n in range(MAX_PROPOSED_TITLE_EXCLUSIONS + 5)]
    llm = _llm(["RAG"], title_exclusions=proposed)
    generated = generate_search_keywords(profile, llm, {})
    assert len(generated.title_exclusions) == MAX_PROPOSED_TITLE_EXCLUSIONS


def test_prompt_shows_the_title_words_the_profile_has_and_their_rules(profile: Profile) -> None:
    has = profile.model_copy(update={"title_exclusions": ["Commercialisation"]})
    llm = _llm(["RAG"])
    generate_search_keywords(has, llm, {})
    system, human = (str(m.content) for m in llm.calls_messages[0])

    assert "Commercialisation" in human  # so the model proposes others
    assert "Propose only new ones" in system
    assert "without appeal" in system  # a title word excludes, so never one of the user's field
    assert "never appear in the title of an offer the person would want" in system
    # At least five, found in the whole profile, so the user has a real choice.
    between = f"between {MIN_PROPOSED_TITLE_EXCLUSIONS} and {MAX_PROPOSED_TITLE_EXCLUSIONS}"
    assert between in system and between in human
    assert "experiences" in system
