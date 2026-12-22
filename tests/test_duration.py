from datetime import UTC, datetime

import pytest

from indijobhunter.analysis.duration import duration_accepted
from indijobhunter.analysis.extract import merge_facts
from indijobhunter.analysis.pipeline import unconfirmed_requirements
from indijobhunter.config.profile import Profile
from indijobhunter.domain.items import (
    ExtractedOffer,
    MissionDuration,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    Workload,
    WorkMode,
    duration_of,
    workload_of,
)
from indijobhunter.sources.upwork import DURATIONS as UPWORK_DURATIONS

SHORT, INTERMEDIATE, LONG = MissionDuration


@pytest.mark.parametrize(
    ("months", "bucket"),
    [(0.5, SHORT), (1.9, SHORT), (2, INTERMEDIATE), (5.9, INTERMEDIATE), (6, LONG), (36, LONG)],
)
def test_a_duration_in_months_falls_in_one_bucket(months: float, bucket: MissionDuration) -> None:
    assert duration_of(months) is bucket


def test_only_a_known_duration_outside_the_accepted_ones_excludes() -> None:
    assert duration_accepted(LONG, [LONG]) is True
    assert duration_accepted(SHORT, [INTERMEDIATE, LONG]) is False
    assert duration_accepted(None, [LONG]) is None  # kept, marked to check


def test_a_profile_accepts_every_duration_by_default(profile: Profile) -> None:
    assert profile.durations == [SHORT, INTERMEDIATE, LONG]
    data = profile.model_dump(mode="json")
    chosen = Profile.model_validate({**data, "durations": ["long", "long", "short"]})
    assert chosen.durations == [LONG, SHORT]
    with pytest.raises(ValueError):
        Profile.model_validate({**data, "durations": []})


def _candidate(**facts: object) -> OfferCandidate:
    return OfferCandidate(
        candidate_id="free_work:1",
        source="free_work",
        native_id="1",
        url=None,
        published_at=datetime(2026, 11, 1, tzinfo=UTC),
        title="Mission",
        text="Text",
        facts=SourceFacts.model_validate(facts),
    )


def _read(months: float | None) -> ExtractedOffer:
    return ExtractedOffer(
        duration_months=months, work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN)
    )


def test_the_source_s_words_for_the_duration_come_before_the_text_s() -> None:
    read = _read(3).model_copy(update={"duration_text": "3 mois"})
    stated = _candidate(duration="long", duration_text="3 to 6 months")
    assert merge_facts(read, stated).duration_text == "3 to 6 months"
    assert merge_facts(read, _candidate()).duration_text == "3 mois"


def test_the_source_s_duration_comes_before_the_months_read_in_the_text() -> None:
    assert merge_facts(_read(3), _candidate(duration="long")).duration is LONG
    assert merge_facts(_read(3), _candidate()).duration is INTERMEDIATE
    for unstated in (_read(None), _read(0)):
        merged = merge_facts(unstated, _candidate())
        assert merged.duration is LONG and merged.duration_assumed


def test_a_mission_that_states_no_duration_is_taken_as_long_unless_it_is_a_fixed_price() -> None:
    # A stated duration, the source's or the text's, is never marked assumed.
    assert not merge_facts(_read(3), _candidate()).duration_assumed
    assert not merge_facts(_read(None), _candidate(duration="short")).duration_assumed
    # A fixed price pays for a scoped piece of work: its unstated duration stays unknown, from
    # the source's budget or the text's.
    assert merge_facts(_read(None), _candidate(budget_max=3000)).duration is None
    priced = _read(None).model_copy(update={"budget_min": 500, "budget_max": 800})
    assert merge_facts(priced, _candidate()).duration is None
    # A monthly pay its source lists as a fixed price is no project: taken as long.
    monthly = _read(None).model_copy(update={"monthly_pay_max": 4000})
    assert merge_facts(monthly, _candidate(budget_max=4000)).duration is LONG


def test_a_duration_taken_as_long_stays_to_check(profile: Profile) -> None:
    candidate = _candidate()
    some = profile.model_copy(update={"durations": [INTERMEDIATE, LONG]})
    assumed = merge_facts(_read(None), candidate)
    assert "duration" in unconfirmed_requirements(candidate, assumed, some)
    stated = merge_facts(_read(12), candidate)
    assert "duration" not in unconfirmed_requirements(candidate, stated, some)
    # A profile that accepts every duration needs none stated.
    assert "duration" not in unconfirmed_requirements(candidate, assumed, profile)


def test_upwork_s_ranges_fall_in_the_bucket_of_their_longest_bound() -> None:
    assert UPWORK_DURATIONS == {
        "Less than 1 month": SHORT,
        "1 to 3 months": INTERMEDIATE,
        "3 to 6 months": LONG,
        "More than 6 months": LONG,
    }


@pytest.mark.parametrize(
    ("days", "workload"),
    [
        (1, Workload.PART_TIME),
        (3, Workload.PART_TIME),
        (3.75, Workload.FULL_TIME),
        (4, Workload.FULL_TIME),
        (5, Workload.FULL_TIME),
    ],
)
def test_full_time_starts_at_30_hours_a_week(days: float, workload: Workload) -> None:
    assert workload_of(days) is workload


def test_the_source_s_workload_comes_before_the_days_read_in_the_text() -> None:
    three_days = _read(None).model_copy(update={"days_a_week": 3})
    assert merge_facts(three_days, _candidate()).workload is Workload.PART_TIME
    assert merge_facts(three_days, _candidate(workload="full_time")).workload is Workload.FULL_TIME
    assert merge_facts(_read(None), _candidate()).workload is None
    no_days = _read(None).model_copy(update={"days_a_week": 0})
    assert merge_facts(no_days, _candidate()).workload is None
