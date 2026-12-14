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


class EffortEstimate(BaseModel):
    """The working days the work of one fixed-price offer asks for, as a range: what you counted
    first, then the days. Both day counts are null when the offer does not let you count them."""

    # The model's answer and the record kept with the offer alike: the code divides the price by
    # `effort_days_min` (`analysis/effort.py`), and the interface shows all three.
    counted: str = Field(
        description="One or two sentences in English: the deliverables you counted with the days "
        "each takes, or the effort the offer states; or why the days cannot be counted."
    )
    effort_days_min: float | None = Field(
        default=None,
        gt=0,
        description="The fewest working days of 8 hours the work takes an experienced "
        "freelancer, or null.",
    )
    effort_days_max: float | None = Field(
        default=None,
        gt=0,
        description="The most working days of 8 hours it may take, or null.",
    )


class StepCost(BaseModel):
    """Tokens and cost of one LLM step (`cost_usd` None when unknown)."""

    step: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None


class OfferToRate(BaseModel):
    """A new offer the code filters kept, with its id, on its way to the relevance filter."""

    offer_id: str
    candidate: OfferCandidate


class OfferInProgress(BaseModel):
    """A new offer kept by the relevance filter, on its way to qualification."""

    offer_id: str
    candidate: OfferCandidate
    relevance: RelevanceVerdict
    costs: list[StepCost] = Field(default_factory=list)
