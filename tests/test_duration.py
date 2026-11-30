from datetime import UTC, datetime

import pytest

from indijobhunter.analysis.duration import duration_accepted
from indijobhunter.analysis.extract import merge_facts
from indijobhunter.config.profile import Profile
from indijobhunter.domain.items import (
    ExtractedOffer,
    MissionDuration,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    WorkMode,
    duration_of,
)
from indijobhunter.sources.upwork_site import DURATIONS as UPWORK_DURATIONS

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
    assert merge_facts(_read(None), _candidate()).duration is None
    assert merge_facts(_read(0), _candidate()).duration is None


def test_upwork_s_ranges_fall_in_the_bucket_of_their_longest_bound() -> None:
    assert UPWORK_DURATIONS == {
        "Less than 1 month": SHORT,
        "1 to 3 months": INTERMEDIATE,
        "3 to 6 months": LONG,
        "More than 6 months": LONG,
    }
