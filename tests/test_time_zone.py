import pytest

from indijobhunter.analysis.time_zone import time_zone_accepted
from indijobhunter.config.profile import TimeZoneRange
from indijobhunter.domain.items import TimeZoneRequirement

# Someone in Paris who can also work UK or Gulf hours.
PARIS = TimeZoneRange(from_utc_offset=-1, to_utc_offset=3)


def _requires(low: float, high: float, overlap: float | None = None) -> TimeZoneRequirement:
    return TimeZoneRequirement(
        utc_offset_min=low, utc_offset_max=high, overlap_hours=overlap, quote="hours"
    )


@pytest.mark.parametrize(
    ("requirement", "accepted"),
    [
        (_requires(-5, -5), False),  # US Eastern hours
        (_requires(-8, -5), False),  # US time zones
        (_requires(0, 0), True),  # UK hours
        (_requires(1, 1), True),  # CET
        (_requires(5.5, 5.5), False),  # India
        (_requires(-5, -5, overlap=4), True),  # 4 hours of overlap with EST: workable from UTC-1
        (_requires(-5, -5, overlap=2), True),
        (_requires(-8, -8, overlap=4), False),  # 4 hours with PST: UTC-4 at the latest
        (_requires(9, 9, overlap=4), False),  # 4 hours with Tokyo: UTC+5 at the earliest
        (_requires(-5, -5, overlap=10), False),  # more than a working day: its hours
    ],
)
def test_an_offer_is_kept_when_its_hours_reach_the_profile_s_time_zones(
    requirement: TimeZoneRequirement, accepted: bool
) -> None:
    assert time_zone_accepted(requirement, PARIS) is accepted


def test_an_offer_or_a_profile_that_states_no_time_zone_keeps_the_offer() -> None:
    assert time_zone_accepted(None, PARIS)
    assert time_zone_accepted(_requires(-8, -8), None)


def test_a_requirement_read_out_of_order_or_out_of_the_world_is_put_right() -> None:
    requirement = _requires(3, -20, overlap=0)
    assert (requirement.utc_offset_min, requirement.utc_offset_max) == (-12, 3)
    assert requirement.overlap_hours is None


def test_the_profile_s_range_goes_from_west_to_east() -> None:
    with pytest.raises(ValueError):
        TimeZoneRange(from_utc_offset=3, to_utc_offset=-1)
    with pytest.raises(ValueError):
        TimeZoneRange(from_utc_offset=-13, to_utc_offset=0)
