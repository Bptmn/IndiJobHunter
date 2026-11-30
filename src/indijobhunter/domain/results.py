"""Results of the analysis steps: relevance verdict, work-mode verdict, scores, step costs."""

from enum import StrEnum

from pydantic import BaseModel, Field

from indijobhunter.domain.items import OfferCandidate


class RelevanceVerdict(BaseModel):
    rating: int = Field(ge=0, le=10)
    reason: str
    passed: bool
    # Whether the rating read the offer's full text: False for a summary its source lists, rated
    # again on the full text once the detail page is read; True for an offer listed in full and
    # for that second rating.
    read_full_text: bool


class WorkModeStatus(StrEnum):
    KEPT = "kept"
    EXCLUDED = "excluded"
    UNCERTAIN = "uncertain"


class WorkModeVerdict(BaseModel):
    """Result of the deterministic work-mode filter."""

    status: WorkModeStatus
    # work_mode_not_accepted, remote_region_not_accepted, country_not_accepted, outside_home_area
    # (analysis/work_mode.py)
    reasons: list[str] = Field(default_factory=list)
    # What the offer leaves unstated: remote_policy (its work mode), or place (where a hybrid or
    # onsite offer is, precise enough to check the home area).
    missing: list[str] = Field(default_factory=list)
    explanation: str


class CriterionScore(BaseModel):
    """The rating of one criterion, with its weight and explanation."""

    criterion_id: str
    weight: float
    rating: float | None = Field(ge=0, le=10)
    explanation: str


class ScoreResult(BaseModel):
    """The weighted 0-100 score of an offer."""

    score: int = Field(ge=0, le=100)
    criteria: list[CriterionScore]
    justification: str


class StepCost(BaseModel):
    """Tokens and cost of one LLM step (`cost_usd` None when unknown)."""

    step: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None


class OfferInProgress(BaseModel):
    """A new offer kept by the relevance filter, on its way to qualification."""

    offer_id: str
    candidate: OfferCandidate
    relevance: RelevanceVerdict
    costs: list[StepCost] = Field(default_factory=list)
