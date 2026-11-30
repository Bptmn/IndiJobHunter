"""Cheap relevance filter run before the costly extraction and scoring steps.

It rates an offer as listed, before its detail page: on its full text and its source's facts when
the source lists offers in full, on the summary otherwise. An offer rated on a summary is rated
again on its full text, with the same prompt as an offer listed in full, once its detail page is
read.
"""

from typing import Any

from pydantic import BaseModel, Field

from indijobhunter.analysis.extract import facts_for_prompt
from indijobhunter.analysis.prompting import build_messages, profile_block
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import RelevanceConfig
from indijobhunter.domain.items import OfferCandidate
from indijobhunter.domain.results import RelevanceVerdict, StepCost
from indijobhunter.llm.client import LLMClient

# A summary is short already (a LinkedIn card is a company and a place); the cut only bounds an
# unusually long one.
SUMMARY_CHARS = 600
# Enough for nearly every offer; a longer text has said what the work is by then.
FULL_TEXT_CHARS = 6000


class RelevanceOutput(BaseModel):
    # The reason comes first: a model writes the fields in order, so it reasons, then rates.
    reason: str = Field(
        description="One sentence in English on what decides the rating, addressing the person "
        'as "you".'
    )
    rating: int = Field(ge=0, le=10, description="0 to 10, following the rating guide.")


def _relevance_verdict(
    output: RelevanceOutput, config: RelevanceConfig, *, read_full_text: bool
) -> RelevanceVerdict:
    """The model's rating against the threshold: the offer passes at or above it."""
    return RelevanceVerdict(
        rating=output.rating,
        reason=output.reason,
        passed=output.rating >= config.threshold,
        read_full_text=read_full_text,
    )


def rate_relevance(
    candidate: OfferCandidate,
    profile: Profile,
    config: RelevanceConfig,
    llm: LLMClient,
    metadata: dict[str, Any],
) -> tuple[RelevanceVerdict, StepCost]:
    """Rate the offer as listed: on its full text when its source lists offers in full, as most
    do, on its summary otherwise (a result card, read in full only if it passes)."""
    if candidate.has_full_details:
        return rate_relevance_on_full_text(candidate, profile, config, llm, metadata)
    messages = build_messages(
        "relevance",
        profile=profile_block(profile),
        title=candidate.title,
        text=candidate.text[:SUMMARY_CHARS],
        skills=", ".join(candidate.facts.skills) or "(none)",
    )
    result = llm.invoke_structured("relevance", RelevanceOutput, messages, metadata)
    return _relevance_verdict(result.parsed, config, read_full_text=False), result.cost


def rate_relevance_on_full_text(
    candidate: OfferCandidate,
    profile: Profile,
    config: RelevanceConfig,
    llm: LLMClient,
    metadata: dict[str, Any],
) -> tuple[RelevanceVerdict, StepCost]:
    """Rate an offer on its full text and its source's facts: an offer listed in full, or one
    first rated on a summary once its detail page is read.

    Same model and threshold as a rating on a summary, a prompt that judges the work described
    rather than the title: a summary often holds only a title, which is read leniently.
    """
    messages = build_messages(
        "relevance_full_text",
        profile=profile_block(profile),
        title=candidate.title,
        text=candidate.text[:FULL_TEXT_CHARS],
        facts=facts_for_prompt(candidate.facts),
    )
    result = llm.invoke_structured("relevance", RelevanceOutput, messages, metadata)
    return _relevance_verdict(result.parsed, config, read_full_text=True), result.cost
