"""Explainable scoring: the LLM rates each criterion 0-10, code computes the weighted score."""

from typing import Any

from pydantic import BaseModel, Field

from indijobhunter.analysis.criteria import SCORING_CRITERIA
from indijobhunter.analysis.duration import stated_duration
from indijobhunter.analysis.extract import MAX_ANALYSED_TEXT_CHARS
from indijobhunter.analysis.prompting import build_messages, profile_block
from indijobhunter.config.profile import Profile
from indijobhunter.domain.items import ExtractedOffer, OfferCandidate
from indijobhunter.domain.results import CriterionScore, ScoreResult, StepCost
from indijobhunter.llm.client import LLMClient


class CriterionRating(BaseModel):
    # The explanation comes before the rating: a model writes the fields in order.
    criterion_id: str = Field(description="The id of the criterion, as listed.")
    explanation: str = Field(
        description='One sentence in English citing the evidence, addressing the person as "you".'
    )
    # An out-of-range rating must fail validation.
    rating: int = Field(ge=0, le=10, description="0 to 10, following the rating guide.")


class CriteriaRatingOutput(BaseModel):
    """Your rating of the offer on each criterion, then the overall fit."""

    ratings: list[CriterionRating] = Field(description="One entry per criterion, in order.")
    justification: str = Field(
        description="One to three sentences in English on the overall fit, addressing the person "
        'as "you".'
    )


def compute_score(criteria: list[CriterionScore]) -> int:
    """Weighted 0-100 score over the rated criteria; 0 when none is rated."""
    rated = [c for c in criteria if c.rating is not None]
    total_weight = sum(c.weight for c in rated)
    if not rated or total_weight == 0:
        return 0
    weighted = sum(c.weight * c.rating for c in rated if c.rating is not None)
    return round(100 * weighted / (10 * total_weight))


def build_score_result(output: CriteriaRatingOutput) -> ScoreResult:
    """The LLM ratings, weighted into a `ScoreResult`.

    Unknown criterion ids are ignored and criteria the LLM skipped get `rating=None`,
    so they drop out of the weighting instead of dragging the score down.
    """
    llm_ratings = {r.criterion_id: r for r in output.ratings}
    scores: list[CriterionScore] = []
    for criterion in SCORING_CRITERIA:
        if (llm := llm_ratings.get(criterion.id)) is not None:
            scores.append(
                CriterionScore(
                    criterion_id=criterion.id,
                    weight=criterion.weight,
                    rating=llm.rating,
                    explanation=llm.explanation,
                )
            )
        else:
            scores.append(
                CriterionScore(
                    criterion_id=criterion.id,
                    weight=criterion.weight,
                    rating=None,
                    explanation="not rated",
                )
            )
    return ScoreResult(
        score=compute_score(scores), criteria=scores, justification=output.justification
    )


# What the score reads when the user has not triaged enough offers lately.
NO_TRIAGE_SUMMARY = "(none)"


def _criteria_listing() -> str:
    return "\n".join(f"- `{c.id}`: {c.description}" for c in SCORING_CRITERIA)


def rate_criteria(
    candidate: OfferCandidate,
    extracted: ExtractedOffer,
    profile: Profile,
    llm: LLMClient,
    metadata: dict[str, Any],
    *,
    triage_summary: str = "",
) -> tuple[ScoreResult, StepCost]:
    """Have the LLM rate the offer on the criteria, its explanations in English and in the
    second person, then compute the weighted score in code.

    `triage_summary` is the summary of the user's recent triage (`analysis/triage_summary.py`),
    a hint the prompt ranks below the criteria and the profile; empty when there is none."""
    # A duration taken as long for want of one is no stated condition: the score sees none.
    shown = extracted.model_copy(update={"duration": stated_duration(extracted)})
    extracted_json = shown.model_dump_json(indent=2, exclude={"duration_assumed"})
    messages = build_messages(
        "score",
        criteria=_criteria_listing(),
        profile=profile_block(profile),
        triage_summary=triage_summary or NO_TRIAGE_SUMMARY,
        title=candidate.title,
        text=candidate.text[:MAX_ANALYSED_TEXT_CHARS],
        extracted=extracted_json,
    )
    result = llm.invoke_structured("score", CriteriaRatingOutput, messages, metadata)
    return build_score_result(result.parsed), result.cost
