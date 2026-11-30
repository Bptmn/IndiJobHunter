"""What the Upwork source knows of its site: its base URL, its experience levels, its duration
labels with their buckets (`DURATIONS`), and the key of every address of one of its jobs, which
the deduplication compares.

The source's module (`upwork.py`) reads it. It is not a source: it registers nothing.
"""

import re

from indijobhunter.domain.items import MissionDuration

SITE = "https://www.upwork.com"
# The experience levels the site states for a job.
SENIORITIES = {
    "EntryLevel": "Entry level",
    "IntermediateLevel": "Intermediate",
    "ExpertLevel": "Expert",
}
# The expected durations the site labels a job with. A range takes the bucket of its longest
# bound, like every duration: "1 to 3 months" is intermediate, "3 to 6 months" long.
DURATIONS = {
    "Less than 1 month": MissionDuration.SHORT,
    "1 to 3 months": MissionDuration.INTERMEDIATE,
    "3 to 6 months": MissionDuration.LONG,
    "More than 6 months": MissionDuration.LONG,
}
_OFFER_URL = re.compile(r"^https?://(?:www\.)?upwork\.com/.*?~(\d+)(?:[/?#]|$)", re.IGNORECASE)


def offer_url_key(url: str) -> str | None:
    """The key shared by every address of one Upwork job (see `SourceSpec.url_key`).

    The site addresses a job by its ciphertext in short (`/jobs/~0221...`) and by a slug with it
    (`/freelance-jobs/apply/Some-Title_~0221.../`), so the key is the ciphertext's digits.
    """
    match = _OFFER_URL.match(url)
    return f"site:upwork:{match.group(1)}" if match else None
