"""A run's progress in the terminal (`cli/run_progress.py`): each step as it starts, advances and
ends, each source as its collection ends, the steps that tell a person nothing left out, and a
site's retries quieted."""

import logging
from datetime import UTC, datetime, timedelta

import pytest

from indijobhunter.cli.run_progress import RunProgress
from indijobhunter.graph.progress import SourceProgress
from indijobhunter.runner import StageProgress
from indijobhunter.sources.http import RETRY_LOG_FIELD


def test_the_progress_names_each_step_and_what_it_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    start = datetime(2026, 11, 7, 9, tzinfo=UTC)
    progress = RunProgress()

    def event(node: str, kind: str, seconds: int, **counts: int) -> StageProgress:
        at = start + timedelta(seconds=seconds)
        return StageProgress(node=node, event=kind, counts=counts, at=at)  # type: ignore[arg-type]

    for _ in range(2):
        progress.show(event("collect_offers", "started", 0))
    progress.show(event("collect_offers", "finished", 30, raw_items=40))
    progress.show(event("collect_offers", "finished", 95, raw_items=60, failures=0))
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "",
        "🔎 Collecting offers from the sources",
        "   ✓ 100 offers collected · 95 s",
    ]


def test_each_source_is_named_as_its_collection_ends(capsys: pytest.CaptureFixture[str]) -> None:
    start = datetime(2026, 11, 7, 9, tzinfo=UTC)
    progress = RunProgress()

    def event(source: str, kind: str, seconds: int, count: int = 0) -> SourceProgress:
        at = start + timedelta(seconds=seconds)
        return SourceProgress(node="collect_offers", source=source, event=kind, count=count, at=at)  # type: ignore[arg-type]

    for source in ("collective", "linkedin"):
        progress.show_source(event(source, "started", 0))
    progress.show_source(event("collective", "finished", 31, count=42))
    progress.show_source(event("linkedin", "failed", 50))
    assert capsys.readouterr().out.splitlines() == [
        "   ✓ Collective.work: 42 offers · 31 s",
        "   ✗ LinkedIn: not read, the result says why · 50 s",
    ]


def test_a_sites_retries_print_nothing(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """LinkedIn asks a reader to slow down a few times a run, then serves it: a warning each read
    as a source that does not work. Other warnings still print."""
    at = datetime(2026, 11, 7, 9, tzinfo=UTC)
    progress = RunProgress()
    http_log = logging.getLogger("indijobhunter.sources.http")
    with progress.quieting_retries(), caplog.at_level(logging.WARNING):
        progress.show(StageProgress(node="collect_offers", event="started", counts={}, at=at))
        for _ in range(2):
            http_log.warning("refused for now, retried in 15 s", extra={RETRY_LOG_FIELD: True})
        http_log.warning("another warning")
        progress.show(
            StageProgress(node="collect_offers", event="finished", counts={"raw_items": 3}, at=at)
        )
    assert caplog.messages == ["another warning"]
    assert "slow down" not in capsys.readouterr().out
    http_log.warning("refused for now, retried in 15 s", extra={RETRY_LOG_FIELD: True})
    assert caplog.messages[-1] == "refused for now, retried in 15 s"  # out of a run, logged


def test_the_steps_that_tell_a_person_nothing_show_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No triage in a CLI run, an instant planning, and a writing the outputs print."""
    at = datetime(2026, 11, 7, 9, tzinfo=UTC)
    progress = RunProgress()
    for node in ("summarize_triage", "plan_collection", "emit_and_commit"):
        progress.show(StageProgress(node=node, event="started", counts={}, at=at))
        progress.show(StageProgress(node=node, event="finished", counts={"results": 1}, at=at))
    assert capsys.readouterr().out == ""


def _offer_step(
    node: str, seconds: int, statuses: dict[str, int] | None = None, **counts: int
) -> StageProgress:
    """A step of an offer's own way ending, with the outcomes it wrote."""
    at = datetime(2026, 11, 7, 9, tzinfo=UTC) + timedelta(seconds=seconds)
    return StageProgress(
        node=node,
        within="analyse_offer",
        event="finished",
        counts=counts,
        offers_by_status=statuses or {},
        at=at,
    )


def _analysis(kind: str, seconds: int, **counts: int) -> StageProgress:
    at = datetime(2026, 11, 7, 9, tzinfo=UTC) + timedelta(seconds=seconds)
    return StageProgress(node="analyse_offer", event=kind, counts=counts, at=at)  # type: ignore[arg-type]


def test_the_offers_steps_show_as_one_step_with_what_each_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    progress = RunProgress()
    for _ in range(2):
        progress.show(_analysis("started", 0))
    # The first offer is relevant and kept, the second off-topic.
    progress.show(_offer_step("rate_relevance", 2, relevant=1))
    progress.show(_offer_step("qualify_offer", 6, {"qualified": 1}, results=1))
    progress.show(_analysis("finished", 6, relevant=1, results=1))
    progress.show(_offer_step("rate_relevance", 8, {"excluded": 1}, results=1))
    progress.show(_analysis("finished", 8, results=1))
    assert capsys.readouterr().out.splitlines() == [
        "",
        "🤖 Analysing each offer with AI: relevance, details, facts, score",
        "   1/2 offers analysed",
        "   ✓ 2 offers analysed: 1 off-topic, 1 relevant, 1 kept · 8 s",
    ]


def test_an_offer_in_error_is_told_apart_from_the_off_topic_ones(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A key with no credit fails every offer at relevance: none is off-topic."""
    progress = RunProgress()
    for _ in range(2):
        progress.show(_analysis("started", 0))
    for seconds in (1, 2):
        progress.show(_offer_step("rate_relevance", seconds, {"error": 1}, results=1))
        progress.show(_analysis("finished", seconds, results=1))
    assert capsys.readouterr().out.splitlines()[-1] == (
        "   ✓ 2 offers analysed: 0 off-topic, 0 kept, 2 in error · 2 s"
    )


@pytest.mark.parametrize(
    ("to_rate", "said"),
    [
        (30, "30 of the 210 new offers sent to the AI (the run's limit)"),
        (210, "210 new offers to analyse"),
    ],
)
def test_the_filtering_says_how_many_new_offers_go_to_the_ai(
    capsys: pytest.CaptureFixture[str], to_rate: int, said: str
) -> None:
    """A limited run (`--limit`) sends the newest new offers only: in numbers.
    Of the 245 items collected, 6 a source listed twice (never candidates), 9 merged,
    20 excluded: 210 new."""
    at = datetime(2026, 11, 7, 9, tzinfo=UTC)
    progress = RunProgress()
    progress.show(StageProgress(node="collect_offers", event="started", counts={}, at=at))
    progress.show(
        StageProgress(node="collect_offers", event="finished", counts={"raw_items": 245}, at=at)
    )
    counts = {"candidates": 239, "merges": 9, "already_seen_count": 6, "results": 20}
    progress.show(StageProgress(node="pre_filter_offers", event="started", counts={}, at=at))
    progress.show(
        StageProgress(
            node="pre_filter_offers", event="finished", counts={**counts, "to_rate": to_rate}, at=at
        )
    )
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"   ✓ {said}, 20 excluded by your rules, 9 duplicates merged, 6 listed twice · 0 s"
    )
