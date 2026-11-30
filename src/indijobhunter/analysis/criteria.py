"""The criteria every offer is scored on: the same for every profile (docs/decisions.md, "One way
to score for everyone").

They are written against the profile and what the user looks for, so they hold for any trade and
any contract type, and the user's own words in `looking_for` are what makes the score personal.
The LLM rates each one 0-10; code weighs them into the score out of 100.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Criterion:
    id: str
    description: str
    weight: float


SCORING_CRITERIA = (
    Criterion(
        "work_fit",
        "The work the offer describes is what the profile looks for, and not what it avoids",
        4,
    ),
    Criterion(
        "skills_fit",
        "What the offer asks for overlaps with the skills of the profile",
        2,
    ),
    Criterion(
        "role_fit",
        "The role and its level suit the profile's title and experiences: rate low a role that "
        "asks for much more seniority, or that is a different trade under a similar name",
        2,
    ),
    Criterion(
        "clarity",
        "The offer is concrete: the client or employer or its sector, the work expected and its "
        "conditions (such as duration, pay or place) are stated. When it says almost nothing, "
        "rate low",
        1,
    ),
)
