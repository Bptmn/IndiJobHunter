"""Search keywords and title words proposed by the LLM from the profile (the "generate with AI"
option), in one call: what to search for, and the words that set an offer aside by its title.

Two callers, both on the user's request: `indijobhunter keywords --generate`, which writes the
keywords to the profile's keywords file and prints the title words, and the API's
`POST /profile/keywords/generate`, whose proposal the interface shows for the user to keep or not,
word by word. A run reads the saved words and never calls the LLM for them.

A title word excludes an offer without appeal, so a proposed one that would match the profile's
own words (a proposed keyword, a skill, its title, what it looks for) is dropped in code, whatever
the model says. The model sees the title words the profile already has, so its proposals are new
ones; one it proposes again is dropped too.
"""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from indijobhunter.analysis.prompting import as_yaml, build_messages
from indijobhunter.analysis.title_filter import matched_title_exclusion
from indijobhunter.config.keywords import MAX_KEYWORD_CHARS
from indijobhunter.config.profile import Profile
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMClient

STEP = "search_keywords"
# Keywords proposed at most, among which the user keeps up to `MAX_KEYWORDS` (the CLI the first).
MAX_PROPOSED_KEYWORDS = 20
# Title words asked for: at least five, so the user has a real choice (those that would match the
# profile's own words are still dropped in code, so fewer may show).
MIN_PROPOSED_TITLE_EXCLUSIONS = 5
MAX_PROPOSED_TITLE_EXCLUSIONS = 10


class SearchKeywordsOutput(BaseModel):
    keywords: list[str] = Field(
        min_length=1,
        description="Mission titles and kinds of mission to search for, the most useful first.",
    )
    title_exclusions: list[str] = Field(
        description="Words that set an offer aside when its title holds them; "
        f"{MIN_PROPOSED_TITLE_EXCLUSIONS} to {MAX_PROPOSED_TITLE_EXCLUSIONS}, those the "
        "profile's avoid states first, then neighbouring trades, roles and technologies."
    )
    rationale: str = Field(
        description="One or two sentences in English on the missions the list covers, "
        'addressing the person as "you".'
    )


@dataclass(frozen=True)
class GeneratedKeywords:
    """The proposal, cleaned: keywords, title words (possibly none), the rationale, the cost."""

    keywords: list[str]
    title_exclusions: list[str]
    rationale: str
    cost: StepCost


def clean_keywords(raw: list[str], max_keywords: int) -> list[str]:
    """Strip, drop empty and over-long items, dedupe case-insensitively, then cap the list."""
    kept: list[str] = []
    seen: set[str] = set()
    for item in raw:
        keyword = item.strip()
        if not keyword or len(keyword) > MAX_KEYWORD_CHARS or keyword.casefold() in seen:
            continue
        seen.add(keyword.casefold())
        kept.append(keyword)
    return kept[:max_keywords]


def safe_title_exclusions(raw: list[str], profile: Profile, keywords: list[str]) -> list[str]:
    """The proposed title words, cleaned like keywords, without those the profile already has and
    any that would match the profile's own words: a keyword, a skill, the profile's title, what it
    looks for. Such a word would set aside the very offers the user wants."""
    own_words = [*keywords, *profile.identity.skills, profile.identity.title, profile.looking_for]
    already = {term.casefold() for term in profile.title_exclusions}
    fresh = [term for term in raw if term.strip().casefold() not in already]
    return [
        term
        for term in clean_keywords(fresh, MAX_PROPOSED_TITLE_EXCLUSIONS)
        if not any(matched_title_exclusion(text, [term]) for text in own_words)
    ]


def _profile_view(profile: Profile) -> dict[str, Any]:
    """The part of the profile the prompt shows: identity, what it looks for and avoids, and the
    title words it already has, so the model proposes others."""
    data = profile.model_dump(mode="json")
    return {
        "identity": data["identity"],
        "looking_for": data["looking_for"],
        "avoid": data["avoid"],
        "title_exclusions": data["title_exclusions"],
    }


def generate_search_keywords(
    profile: Profile,
    llm: LLMClient,
    metadata: dict[str, Any],
) -> GeneratedKeywords:
    """Ask the model for keywords and title words, cleaned (possibly none of either), with its
    rationale in English, which only `keywords --generate` prints."""
    messages = build_messages(
        STEP,
        profile=as_yaml(_profile_view(profile)),
        max_keywords=str(MAX_PROPOSED_KEYWORDS),
        min_title_exclusions=str(MIN_PROPOSED_TITLE_EXCLUSIONS),
        max_title_exclusions=str(MAX_PROPOSED_TITLE_EXCLUSIONS),
    )
    result = llm.invoke_structured(STEP, SearchKeywordsOutput, messages, metadata)
    output = result.parsed
    keywords = clean_keywords(output.keywords, MAX_PROPOSED_KEYWORDS)
    return GeneratedKeywords(
        keywords=keywords,
        title_exclusions=safe_title_exclusions(output.title_exclusions, profile, keywords),
        rationale=output.rationale,
        cost=result.cost,
    )
