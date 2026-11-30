"""The user's recent triage, as a run receives it: the offers they kept or dismissed lately.

The API loads it with the parameters (`PostgresParameterStore`): the decisions of the last
`TRIAGE_WINDOW_DAYS`, the newest `MAX_TRIAGE_DECISIONS` at most, so the summary a run draws from
it follows what the user decides now and forgets the rest. A CLI run has no inbox, so no triage.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

TRIAGE_WINDOW_DAYS = 14
MAX_TRIAGE_DECISIONS = 100

TriageDecisionKind = Literal["interested", "applied", "dismissed"]
# Why the user dismissed an offer, chosen in one click in the inbox (docs/interface.md).
DismissalReason = Literal[
    "rate",
    "work_mode",
    "contract",
    "stack",
    "seniority",
    "trade",
    "client",
    "unavailable",
    "unclear",
    "other",
]


class TriageDecision(BaseModel):
    """One offer the user decided on in their inbox, with what the summary reads of it.

    `reason` is the dismissal reason they picked (one of the inbox's fixed list, or none) and
    `note` their own words. `title`, `client` and `stack` come from the offer: third-party text.
    `score` is what the run scored the offer (50 or more: an offer scored lower is never stored)
    and `score_reason` the score's overall justification, written by a model from the offer's
    text, so untrusted too; the summary learns most from where the score and the user disagree.
    """

    offer_id: str
    decision: TriageDecisionKind
    reason: DismissalReason | None = None
    note: str | None = None
    decided_at: datetime
    title: str
    client: str | None = None
    score: int
    score_reason: str | None = None
    stack: list[str] = Field(default_factory=list)


class TriageSummary(BaseModel):
    """The summary a run made of the triage (`analysis/triage_summary.py`), kept in memory so the
    next run reuses it while what it was drawn from (the decisions, the profile, the prompt) did
    not change."""

    fingerprint: str
    text: str  # empty when the model found no pattern worth keeping
