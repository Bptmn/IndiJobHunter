"""The API's run log: readable durations, and how often a long fan-out writes a line."""

import logging
from datetime import UTC, datetime, timedelta

import pytest

from indijobhunter.api.run_log import RunLog, format_duration

START = datetime(2026, 10, 27, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0.42, "0.4 s"),
        (12.4, "12 s"),
        (59.6, "1 min 0 s"),
        (372, "6 min 12 s"),
        (3780, "1 h 3 min"),
    ],
)
def test_durations_read_like_a_person_would_say_them(seconds: float, text: str) -> None:
    assert format_duration(timedelta(seconds=seconds)) == text


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage().removeprefix("run r1: ") for record in caplog.records]


def test_a_long_fan_out_writes_its_first_branch_then_each_tenth(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = RunLog("r1")
    with caplog.at_level(logging.INFO, logger="indijobhunter.api.run_log"):
        log.run_started()
        log.stage_started("rate_relevance", START)
        log.stage_started("rate_relevance", START)  # each branch reports its start
        for finished in range(1, 451):
            at = START + timedelta(seconds=finished)
            log.branch_finished("rate_relevance", at, finished, 450, {"results": finished})
    lines = _messages(caplog)
    assert lines[:3] == [
        "started",
        "rate_relevance started",
        "rate_relevance 1/450 done",
    ]
    assert lines[3:12] == [f"rate_relevance {n}/450 done" for n in range(45, 450, 45)]
    assert lines[12:] == ["rate_relevance finished in 7 min 30 s: results 450"]


def test_a_short_fan_out_writes_every_branch(caplog: pytest.LogCaptureFixture) -> None:
    log = RunLog("r1")
    with caplog.at_level(logging.INFO, logger="indijobhunter.api.run_log"):
        log.run_started()
        log.stage_started("collect_offers", START)
        for finished in range(1, 4):
            log.branch_finished("collect_offers", START, finished, 3, {})
        log.run_failed("SinkError: the database is unreachable", timedelta(minutes=2))
    assert _messages(caplog)[2:] == [
        "collect_offers 1/3 done",
        "collect_offers 2/3 done",
        "collect_offers finished in 0.0 s",
        "failed after 2 min 0 s: SinkError: the database is unreachable",
    ]
