"""Deterministic mission-duration filter: on the duration a source states (pre-filter), then on the
one the extraction reads in the text, like the contract filter."""

from indijobhunter.domain.items import ExtractedOffer, MissionDuration


def stated_duration(extracted: ExtractedOffer) -> MissionDuration | None:
    """The duration the offer's source or text states; None when it states none, a duration
    taken as long for want of one included (`analysis/extract.py`), which sorts the inbox but
    never excludes: an offer that states nothing is kept, marked to check."""
    return None if extracted.duration_assumed else extracted.duration


def duration_accepted(
    duration: MissionDuration | None, accepted: list[MissionDuration]
) -> bool | None:
    """Whether the offer's duration is one the profile accepts; None when the offer states none,
    which never excludes it: it is marked to check instead (`unconfirmed_requirements`)."""
    if duration is None:
        return None
    return duration in accepted
