"""Deterministic time-zone filter: the working hours an offer requires, as the extraction reads
them, against the time zones the profile can work in.

The extraction quotes and reads the offer's time zones as UTC offsets; this module decides. An
offer that requires working in time zones from UTC-6 to UTC-5 ("US Central or Eastern hours")
reaches a profile that works from UTC-1 to UTC+3 only if the two ranges meet. An overlap of so many
hours widens the offer's range by the rest of a working day: four hours of overlap with UTC-5 can be
worked from UTC-9 to UTC-1. An offer that states no time zone is always kept.
"""

from indijobhunter.config.profile import TimeZoneRange
from indijobhunter.domain.items import TimeZoneRequirement
from indijobhunter.domain.money import HOURS_PER_DAY


def time_zone_accepted(
    requirement: TimeZoneRequirement | None, accepted: TimeZoneRange | None
) -> bool:
    """Whether the profile can work the hours the offer requires; True when either says nothing."""
    if requirement is None or accepted is None:
        return True
    overlap = requirement.overlap_hours
    # The hours of a working day that need not overlap: none when the offer asks for its hours.
    slack = max(HOURS_PER_DAY - overlap, 0) if overlap is not None else 0
    lowest = requirement.utc_offset_min - slack
    highest = requirement.utc_offset_max + slack
    return lowest <= accepted.to_utc_offset and highest >= accepted.from_utc_offset
