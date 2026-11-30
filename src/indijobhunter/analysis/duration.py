"""Deterministic mission-duration filter: on the duration a source states (pre-filter), then on the
one the extraction reads in the text, like the contract filter."""

from indijobhunter.domain.items import MissionDuration


def duration_accepted(
    duration: MissionDuration | None, accepted: list[MissionDuration]
) -> bool | None:
    """Whether the offer's duration is one the profile accepts; None when the offer states none,
    which never excludes it: it is marked to check instead (`unconfirmed_requirements`)."""
    if duration is None:
        return None
    return duration in accepted
