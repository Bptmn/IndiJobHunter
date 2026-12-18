"""The run manager: one run at a time; how a run is stopped, paused for a restart and taken up;
and what a run's record keeps of its progress."""

import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from indijobhunter.api.run_manager import (
    UNEXPECTED_ERROR_MESSAGE,
    ApiRestartingError,
    NothingToRunAgainError,
    RunAlreadyActiveError,
    RunAlreadyOverError,
    RunManager,
    RunNotFoundError,
    RunRecord,
    rerun_options,
)
from indijobhunter.config.errors import ConfigError
from indijobhunter.domain.output import RunResult, RunSummary, TriageLearning
from indijobhunter.reporting.inbox import StoredRun
from indijobhunter.runner import (
    RunnerError,
    RunNotResumableError,
    RunOptions,
    RunPausedError,
    RunStoppedError,
    SinkError,
    SourceProgress,
    StageProgress,
)

WAIT = 5  # seconds, only reached if the manager hangs


class GatedRuns:
    """A run double that starts its graph, then waits until the test lets that run end."""

    def __init__(self) -> None:
        self.gates: dict[str, threading.Event] = {}
        self.started: list[str] = []
        self.fail_before_graph: set[str] = set()
        self.error_at_end: Exception = RuntimeError("ended by the test")

    def __call__(
        self,
        parameters: Any,
        options: RunOptions,
        *,
        on_run_started: Any,
        on_stage_progress: Any,
        on_source_progress: Any,
        stop_requested: threading.Event,
        pause_requested: threading.Event,
        extra_sinks: Any = None,
    ) -> Any:
        if parameters.profile_key in self.fail_before_graph:
            raise ConfigError(Path("profile"), [])
        self.started.append(options.run_id or "")
        on_run_started(options.run_id, options.started_at or datetime.now(UTC))
        gate = self.gates.setdefault(options.run_id or "", threading.Event())
        for _ in range(WAIT * 100):
            if gate.wait(0.01):
                raise self.error_at_end  # its summary does not matter here
            if stop_requested.is_set():  # as the run's next step would
                raise RunStoppedError(cost_usd=0.25)
            if pause_requested.is_set():
                raise RunPausedError(cost_usd=0.1)
        raise AssertionError("the test never ended this run")

    def end(self, run_id: str) -> None:
        self.gates.setdefault(run_id, threading.Event()).set()


def _parameters(profile_key: str) -> Any:
    return SimpleNamespace(profile_key=profile_key)


def _wait_until(condition: Any) -> None:
    deadline = threading.Event()
    for _ in range(WAIT * 100):
        if condition():
            return
        deadline.wait(0.01)
    pytest.fail("the condition was never met")


@pytest.fixture
def runs() -> GatedRuns:
    return GatedRuns()


def test_a_second_run_is_refused_while_the_first_goes(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    first = manager.start_run(_parameters("alice"), RunOptions())
    with pytest.raises(RunAlreadyActiveError) as refused:
        manager.start_run(_parameters("alice"), RunOptions())
    assert refused.value.run_id == first.run_id
    assert runs.started == [first.run_id]
    # Once the first one ended, the next run starts.
    runs.end(first.run_id)
    _wait_until(lambda: manager.runs()[0].state == "failed")
    again = manager.start_run(_parameters("alice"), RunOptions())
    assert again.state == "running"
    runs.end(again.run_id)


def test_a_run_answers_its_parameters_error(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    runs.fail_before_graph.add("alice")
    with pytest.raises(ConfigError):
        manager.start_run(_parameters("alice"), RunOptions())
    assert manager.runs() == []
    # The place is free again.
    runs.fail_before_graph.clear()
    started = manager.start_run(_parameters("alice"), RunOptions())
    runs.end(started.run_id)


class EndedRuns:
    """An output that keeps the runs, going, failed and stopped, like `PostgresResultsSink`."""

    name = "ended_runs"

    def __init__(self) -> None:
        self.running: list[tuple[str, datetime]] = []
        self.failed: list[tuple[str, str]] = []
        self.stopped: list[tuple[str, float]] = []
        self.step_seconds: list[tuple[str, dict[str, int]]] = []
        self.reruns_ended: list[tuple[str, RunSummary]] = []

    def record_running_run(self, run_id: str, started_at: datetime) -> None:
        self.running.append((run_id, started_at))

    def emit(self, events: Any, summary: Any) -> None:  # pragma: no cover - runs fail here
        raise AssertionError("no run completes in these tests")

    def emit_offer(self, event: Any) -> None:  # pragma: no cover - runs fail here
        raise AssertionError("no run qualifies an offer in these tests")

    def record_failed_run(self, run_id: str, started_at: Any, error: str) -> None:
        self.failed.append((run_id, error))

    def record_stopped_run(self, run_id: str, started_at: Any, cost_usd: float) -> None:
        self.stopped.append((run_id, cost_usd))

    def record_step_seconds(self, run_id: str, step_seconds: dict[str, int]) -> None:
        self.step_seconds.append((run_id, step_seconds))

    def record_rerun_ended(self, run_id: str, summary: RunSummary) -> None:
        self.reruns_ended.append((run_id, summary))


def test_a_run_that_fails_once_started_is_kept_with_a_fixed_message(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    started = manager.start_run(_parameters("alice"), RunOptions(), [sink])
    runs.end(started.run_id)  # the double raises an unexpected RuntimeError
    _wait_until(lambda: len(sink.failed) == 1)
    assert sink.failed == [(started.run_id, UNEXPECTED_ERROR_MESSAGE)]
    # The user is not shown the error's own message, which may hold internal details.
    assert manager.runs()[0].error == UNEXPECTED_ERROR_MESSAGE


def test_an_output_that_fails_is_named_without_the_detail_of_its_cause(
    runs: GatedRuns, caplog: pytest.LogCaptureFixture
) -> None:
    cause = ConnectionError('connection to "db.example.test" failed for user "api"')
    runs.error_at_end = SinkError("postgres_results", cause)
    manager = RunManager(runs)
    sink = EndedRuns()
    started = manager.start_run(_parameters("alice"), RunOptions(), [sink])
    runs.end(started.run_id)
    _wait_until(lambda: len(sink.failed) == 1)
    told = "the output 'postgres_results' failed (the API's logs tell why)"
    assert sink.failed == [(started.run_id, told)]
    assert manager.runs()[0].error == told
    # The logs keep the cause, with its traceback.
    [logged] = [r for r in caplog.records if r.exc_info]
    assert "db.example.test" in str(logged.exc_info[1])


def test_a_run_refused_at_once_is_answered_not_kept(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    runs.fail_before_graph.add("alice")
    with pytest.raises(ConfigError):
        manager.start_run(_parameters("alice"), RunOptions(), [sink])
    assert sink.failed == []


def test_a_running_run_stops_at_its_next_step_and_is_kept_with_what_it_spent(
    runs: GatedRuns,
) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    started = manager.start_run(_parameters("alice"), RunOptions(), [sink])

    asked = manager.stop_run(started.run_id)

    assert asked.stop_requested
    _wait_until(lambda: sink.stopped == [(started.run_id, 0.25)])
    (status,) = manager.runs()
    assert (status.state, status.stop_requested, status.error) == ("stopped", False, None)
    assert sink.failed == []
    # The place is free again: the next run starts.
    again = manager.start_run(_parameters("alice"), RunOptions())
    runs.end(again.run_id)


def test_an_unknown_run_is_not_stopped_and_an_ended_one_stays_as_it_ended(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    started = manager.start_run(_parameters("alice"), RunOptions())
    with pytest.raises(RunNotFoundError):
        manager.stop_run("no-such-run")
    record = manager.find_run(started.run_id)
    assert record is not None and not record.stop_requested.is_set()
    runs.end(started.run_id)
    _wait_until(lambda: manager.runs()[0].state == "failed")
    # A run already over stays as it ended.
    with pytest.raises(RunAlreadyOverError):
        manager.stop_run(started.run_id)
    assert manager.runs()[0].state == "failed"


def _stage_progress(
    node: str, event: Any, start: datetime, after: int, within: str | None = None
) -> StageProgress:
    return StageProgress(node=node, within=within, event=event, at=start + timedelta(seconds=after))


def test_a_record_tells_how_long_each_step_took() -> None:
    record = RunRecord("run")
    start = datetime.now(UTC)
    for event, after in (("started", 0), ("started", 0), ("finished", 3), ("finished", 5)):
        record.add_progress(_stage_progress("collect_offers", event, start, after))
    record.add_progress(_stage_progress("analyse_offer", "started", start, 6))
    for event, after in (("started", 6), ("finished", 8)):
        record.add_progress(_stage_progress("rate_relevance", event, start, after, "analyse_offer"))
    stages = {stage.node: stage for stage in record.status().stages}
    # Every offer went through the step of its way, which ends with the step it runs inside.
    relevance = stages["rate_relevance"]
    assert relevance.finished_at is None
    assert relevance.last_branch_finished_at == start + timedelta(seconds=8)
    # A step not finished yet has no duration.
    assert record.step_seconds() == {"collect_offers": 5, "rate_relevance": 2}


class CompletedRuns:
    """A run double that reports two steps, then completes."""

    def __call__(self, parameters: Any, options: RunOptions, **callbacks: Any) -> Any:
        start = options.started_at or datetime.now(UTC)
        callbacks["on_run_started"](options.run_id, start)
        for event, after in (("started", 0), ("finished", 4)):
            callbacks["on_stage_progress"](_stage_progress("collect_offers", event, start, after))
        for event, after in (("started", 4), ("finished", 5)):
            callbacks["on_stage_progress"](_stage_progress("emit_and_commit", event, start, after))
        return RunResult(summary=_completed_summary(options.run_id or ""), offers=[])


def _completed_summary(run_id: str) -> RunSummary:
    now = datetime.now(UTC)
    return RunSummary(
        run_id=run_id,
        profile_key="alice",
        started_at=now,
        finished_at=now,
        dry_run=False,
        items_by_source={},
        qualified_by_source={},
        search_keywords=[],
        keywords_by_source={},
        offers_by_status={},
        merged_count=0,
        already_seen_count=0,
        stopped_by_step={},
        failed_sources=[],
        cost_by_step={},
        total_cost_usd=0.0,
        triage_learning=TriageLearning(outcome="too_few", decisions=0, patterns=0),
    )


def test_a_completed_run_keeps_how_long_each_step_took() -> None:
    manager = RunManager(CompletedRuns())
    sink = EndedRuns()
    started = manager.start_run(_parameters("alice"), RunOptions(), [sink])
    _wait_until(lambda: manager.runs()[0].state == "completed")
    durations = {"collect_offers": 4, "emit_and_commit": 1}
    assert sink.step_seconds == [(started.run_id, durations)]
    summary = manager.runs()[0].summary
    assert summary is not None and summary.step_seconds == durations


def test_a_run_taken_up_after_a_restart_saves_no_step_durations() -> None:
    record = RunRecord("run", resumed=True)
    start = datetime.now(UTC)
    for event, after in (("started", 0), ("finished", 5)):
        record.add_progress(_stage_progress("collect_offers", event, start, after))
    # It saw only the branches left: the step would seem shorter than it was.
    assert record.step_seconds() == {}


def test_a_stopped_run_saves_no_step_durations(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    started = manager.start_run(_parameters("alice"), RunOptions(), [sink])
    manager.stop_run(started.run_id)
    _wait_until(lambda: len(sink.stopped) == 1)
    assert sink.step_seconds == []


def test_a_record_keeps_each_source_share_of_a_step() -> None:
    record = RunRecord("run")
    start = datetime.now(UTC)

    def tell(
        source: str, event: Any, count: int = 0, total: int | None = None, after: int = 0
    ) -> None:
        at = start + timedelta(seconds=after)
        progress = SourceProgress(
            node="fetch_offer_details", source=source, event=event, count=count, total=total, at=at
        )
        record.add_source_progress(progress)

    tell("linkedin", "started", total=3)
    tell("welcome_to_the_jungle", "started", total=1)
    tell("linkedin", "advanced", count=1, total=3, after=2)
    tell("welcome_to_the_jungle", "finished", count=1, total=1, after=3)
    [stage] = record.status().stages
    linkedin, jungle = stage.sources  # in the order they started
    assert (linkedin.source, linkedin.state, linkedin.count, linkedin.total) == (
        "linkedin",
        "reading",
        1,
        3,
    )
    assert linkedin.started_at == start and linkedin.finished_at is None
    assert (jungle.state, jungle.count, jungle.finished_at) == (
        "done",
        1,
        start + timedelta(seconds=3),
    )

    tell("linkedin", "finished", count=3, total=3, after=9)
    linkedin = record.status().stages[0].sources[0]
    assert (linkedin.state, linkedin.count, linkedin.finished_at) == (
        "done",
        3,
        start + timedelta(seconds=9),
    )


def test_the_steps_of_the_offers_ways_end_with_the_step_they_run_inside(
    caplog: pytest.LogCaptureFixture,
) -> None:
    record = RunRecord("run")
    start = datetime.now(UTC)

    def step(node: str, event: Any, after: int, within: str | None = "analyse_offer") -> None:
        record.add_progress(
            StageProgress(
                node=node, within=within, event=event, at=start + timedelta(seconds=after)
            )
        )

    # Two offers go their ways: the first one's ends while the second waits for its page.
    step("analyse_offer", "started", 0, within=None)
    step("analyse_offer", "started", 0, within=None)
    step("rate_relevance", "started", 1)
    step("rate_relevance", "finished", 2)
    step("fetch_offer_details", "started", 2)
    record.add_source_progress(
        SourceProgress(
            node="fetch_offer_details", source="linkedin", event="started", total=1, at=start
        )
    )
    step("fetch_offer_details", "finished", 3)
    step("analyse_offer", "finished", 3, within=None)
    step("rate_relevance", "started", 4)
    status = record.status()
    assert status.stage == "analyse_offer"  # the banner's step while the offers go
    by_node = {stage.node: stage for stage in status.stages}
    # Every branch started so far ended, but the offers' way goes on: not over yet.
    assert by_node["fetch_offer_details"].finished_at is None
    assert by_node["fetch_offer_details"].sources[0].state == "reading"
    assert by_node["rate_relevance"].finished_at is None

    step("rate_relevance", "finished", 5)
    with caplog.at_level(logging.INFO, logger="indijobhunter.api.run_log"):
        step("analyse_offer", "finished", 6, within=None)
    # The logs tell each source's pages once every offer's way ended.
    assert "fetch_offer_details: linkedin went through 0 of 1 pages" in caplog.text
    by_node = {stage.node: stage for stage in record.status().stages}
    ended = start + timedelta(seconds=6)
    assert by_node["analyse_offer"].finished_at == ended
    assert by_node["rate_relevance"].finished_at == ended
    assert by_node["fetch_offer_details"].finished_at == ended
    assert by_node["fetch_offer_details"].sources[0].state == "done"


def test_a_record_keeps_a_collection_that_failed() -> None:
    record = RunRecord("run")
    start = datetime.now(UTC)
    for event, after in (("started", 0), ("failed", 4)):
        record.add_source_progress(
            SourceProgress(
                node="collect_offers",
                source="himalayas",
                event=event,  # type: ignore[arg-type]
                at=start + timedelta(seconds=after),
            )
        )
    [source] = record.status().stages[0].sources
    assert (source.state, source.count, source.total) == ("failed", 0, None)
    assert source.finished_at == start + timedelta(seconds=4)


# Restarts ----------------------------------------------------------------------------------------


def test_a_run_named_by_its_caller_keeps_that_name(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    named = "019a0000-0000-7000-8000-0000000000a1"
    status = manager.start_run(_parameters("alice"), RunOptions(run_id=named))
    assert status.run_id == named == runs.started[0]
    runs.end(named)


def test_a_restart_pauses_the_run_going_and_records_no_end(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    going = manager.start_run(_parameters("alice"), RunOptions(), [sink])

    paused = manager.pause_runs_for_restart(wait_seconds=WAIT)

    assert paused == [going.run_id]
    # Its row stays running: the next start of the API takes it up.
    assert (sink.failed, sink.stopped) == ([], [])
    (status,) = manager.runs()
    assert status.state == "running"
    with pytest.raises(ApiRestartingError):
        manager.start_run(_parameters("alice"), RunOptions())


def test_a_run_taken_up_after_a_restart_starts_without_anyone_waiting(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    started_at = datetime.now(UTC) - timedelta(minutes=10)
    options = RunOptions(
        run_id="019a0000-0000-7000-8000-0000000000a2", resume=True, started_at=started_at
    )
    status = manager.start_run(_parameters("alice"), options, [sink])
    assert status.resumed
    _wait_until(lambda: sink.running == [(options.run_id, started_at)])
    record = manager.find_run(options.run_id)
    assert record is not None and record.started_at == started_at  # its own start, kept
    runs.end(options.run_id)
    _wait_until(lambda: len(sink.failed) == 1)  # its failure is kept, as nobody waits for it


def test_a_run_taken_up_keeps_its_start_even_when_it_fails_before_its_graph(
    runs: GatedRuns,
) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    runs.fail_before_graph.add("alice")
    started_at = datetime.now(UTC) - timedelta(minutes=20)
    options = RunOptions(
        run_id="019a0000-0000-7000-8000-0000000000a4", resume=True, started_at=started_at
    )
    manager.start_run(_parameters("alice"), options, [sink])
    _wait_until(lambda: len(sink.failed) == 1)
    (status,) = manager.runs()
    assert (status.state, status.started_at) == ("failed", started_at)


def test_a_run_taken_up_that_fails_before_its_graph_is_kept(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    sink = EndedRuns()
    runs.fail_before_graph.add("alice")
    options = RunOptions(
        run_id="019a0000-0000-7000-8000-0000000000a3", resume=True, started_at=datetime.now(UTC)
    )
    status = manager.start_run(_parameters("alice"), options, [sink])
    assert status.run_id == options.run_id
    _wait_until(lambda: [run_id for run_id, _ in sink.failed] == [options.run_id])


def test_a_run_asked_to_pause_records_no_end_however_it_ends() -> None:
    """Asked to pause, a run ends as its ending process lets it, here before its graph (the lock
    of the process it comes from never taken): its row stays for the next start."""
    asked = threading.Event()

    def run_waiting_for_its_lock(parameters: Any, options: RunOptions, **kwargs: Any) -> Any:
        assert kwargs["pause_requested"].wait(WAIT)
        asked.set()
        raise RunnerError("a run is already in progress for this profile in another process")

    manager = RunManager(run_waiting_for_its_lock)
    sink = EndedRuns()
    options = RunOptions(
        run_id="019a0000-0000-7000-8000-0000000000a5",
        resume=True,
        started_at=datetime.now(UTC),
    )
    manager.start_run(_parameters("alice"), options, [sink])
    manager.pause_runs_for_restart(wait_seconds=WAIT)
    assert asked.is_set()
    assert (sink.failed, sink.stopped) == ([], [])


def test_a_run_ended_by_the_process_it_comes_from_writes_nothing() -> None:
    def ended_elsewhere(parameters: Any, options: RunOptions, **_: Any) -> Any:
        raise RunNotResumableError(options.run_id or "")

    manager = RunManager(ended_elsewhere)
    sink = EndedRuns()
    options = RunOptions(
        run_id="019a0000-0000-7000-8000-0000000000a6",
        resume=True,
        started_at=datetime.now(UTC),
    )
    manager.start_run(_parameters("alice"), options, [sink])
    # The banner reads the row the process it comes from wrote, not this process's record.
    _wait_until(lambda: manager.runs() == [])
    assert (sink.failed, sink.stopped) == ([], [])


def test_the_api_s_runs_keep_memory_and_checkpoints_in_its_database(runs: GatedRuns) -> None:
    seen: list[RunOptions] = []

    def noting(parameters: Any, options: RunOptions, **kwargs: Any) -> Any:
        seen.append(options)
        raise RuntimeError("ended by the test")

    with pytest.raises(RuntimeError, match="ended by the test"):
        RunManager(noting).start_run(_parameters("alice"), RunOptions())
    assert seen[0].memory_in_database


def test_a_run_its_user_stopped_stays_stopped_however_its_process_ends(runs: GatedRuns) -> None:
    """Stopped, then a restart: the run ends on the interpreter's shutdown, not at its next
    step. It is stopped, not paused (a paused one would be taken up at the next start)."""

    def stopped_then_cut(parameters: Any, options: RunOptions, **kwargs: Any) -> Any:
        assert kwargs["pause_requested"].wait(WAIT)
        raise RuntimeError("cannot schedule new futures after interpreter shutdown")

    manager = RunManager(stopped_then_cut)
    sink = EndedRuns()
    options = RunOptions(
        run_id="019a0000-0000-7000-8000-0000000000a7", resume=True, started_at=datetime.now(UTC)
    )
    started = manager.start_run(_parameters("alice"), options, [sink])
    _wait_until(lambda: manager.find_run(started.run_id) is not None)
    manager.stop_run(started.run_id)
    manager.pause_runs_for_restart(wait_seconds=WAIT)
    assert [run_id for run_id, _ in sink.stopped] == [started.run_id]
    assert sink.failed == []


def test_starting_again_deletes_the_data_and_forgets_the_runs_kept(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    ended = manager.start_run(_parameters("alice"), RunOptions())
    runs.end(ended.run_id)
    _wait_until(lambda: manager.runs()[0].state == "failed")
    deleted: list[str] = []

    manager.delete_all_data_while_idle(lambda: deleted.append("everything"))

    assert deleted == ["everything"]
    assert manager.runs() == []
    assert manager.find_run(ended.run_id) is None


def test_starting_again_is_refused_while_a_run_goes_or_the_api_restarts(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    going = manager.start_run(_parameters("alice"), RunOptions())
    deleted: list[str] = []

    with pytest.raises(RunAlreadyActiveError):
        manager.delete_all_data_while_idle(lambda: deleted.append("everything"))
    manager.pause_runs_for_restart(wait_seconds=WAIT)
    with pytest.raises(ApiRestartingError):
        manager.delete_all_data_while_idle(lambda: deleted.append("everything"))

    assert deleted == []
    assert [status.run_id for status in manager.runs()] == [going.run_id]


def test_a_failed_deletion_forgets_no_run(runs: GatedRuns) -> None:
    manager = RunManager(runs)
    ended = manager.start_run(_parameters("alice"), RunOptions())
    runs.end(ended.run_id)
    _wait_until(lambda: manager.runs()[0].state == "failed")

    def fail() -> None:
        raise RuntimeError("the database is gone")

    with pytest.raises(RuntimeError):
        manager.delete_all_data_while_idle(fail)
    assert [status.run_id for status in manager.runs()] == [ended.run_id]


# A run of a run's failed sources again ----------------------------------------------------


def _ended_with_failures(run_id: str = "019b0000-0000-7000-8000-0000000000a1") -> RunSummary:
    start = datetime.now(UTC) - timedelta(hours=2)
    return _completed_summary(run_id).model_copy(
        update={
            "started_at": start,
            "finished_at": start + timedelta(minutes=9),
            "items_by_source": {"free_work": 4, "upwork": 0},
            "failed_sources": ["upwork"],
            "total_cost_usd": 0.05,
            "step_seconds": {"collect_offers": 300},
        }
    )


def _rerun_of(first: RunSummary) -> RunOptions:
    return RunOptions(only_sources=["upwork"], rerun_of=first)


class CompletedRerun:
    """A rerun double that reports its collection, then completes the run it reads again."""

    def __call__(self, parameters: Any, options: RunOptions, **callbacks: Any) -> Any:
        assert options.rerun_of is not None
        start = datetime.now(UTC)
        callbacks["on_run_started"](options.run_id, start)
        for event, after in (("started", 0), ("finished", 3)):
            callbacks["on_stage_progress"](_stage_progress("collect_offers", event, start, after))
        rerun = _completed_summary(options.run_id or "").model_copy(
            update={"started_at": start, "items_by_source": {"upwork": 6}, "total_cost_usd": 0.01}
        )
        return RunResult(summary=options.rerun_of.with_rerun(rerun), offers=[])


def test_a_rerun_stands_for_the_run_it_completes_and_keeps_its_row_ended(
    runs: GatedRuns,
) -> None:
    first = _ended_with_failures()
    manager = RunManager(runs)
    sink = EndedRuns()
    going = manager.start_run(_parameters("alice"), _rerun_of(first), [sink])
    assert (going.run_id, going.state, going.rerun_sources) == (first.run_id, "running", ["upwork"])
    assert going.started_at == first.started_at  # the run's, not the rerun's
    assert sink.running == []  # its row stays ended: a restart never takes it up
    runs.end(first.run_id)
    _wait_until(lambda: sink.reruns_ended != [])
    (status,) = manager.runs()
    assert (status.state, status.error, status.rerun_sources) == ("completed", None, [])
    assert (status.started_at, status.finished_at) == (first.started_at, first.finished_at)
    assert status.summary is not None
    (entry,) = status.summary.reruns
    assert (entry.outcome, entry.cost_usd, entry.sources) == ("failed", None, ["upwork"])
    assert sink.failed == []
    assert sink.reruns_ended == [(first.run_id, status.summary)]


def test_a_completed_rerun_keeps_the_run_s_step_durations() -> None:
    first = _ended_with_failures()
    manager = RunManager(CompletedRerun())
    sink = EndedRuns()
    manager.start_run(_parameters("alice"), _rerun_of(first), [sink])
    _wait_until(lambda: manager.runs()[0].state == "completed")
    (status,) = manager.runs()
    assert status.summary is not None
    assert status.summary.failed_sources == []
    assert status.summary.step_seconds == {"collect_offers": 300}
    assert status.summary.total_cost_usd == pytest.approx(0.06)
    # Its outputs wrote it as they write any run (emit): nothing more to write, nor durations.
    assert (sink.step_seconds, sink.reruns_ended, sink.running) == ([], [], [])


def test_a_stopped_rerun_adds_what_it_spent_and_leaves_the_run_completed(
    runs: GatedRuns,
) -> None:
    first = _ended_with_failures()
    manager = RunManager(runs)
    sink = EndedRuns()
    manager.start_run(_parameters("alice"), _rerun_of(first), [sink])
    manager.stop_run(first.run_id)
    _wait_until(lambda: sink.reruns_ended != [])
    (status,) = manager.runs()
    assert status.state == "completed"
    assert sink.stopped == []
    (_, written) = sink.reruns_ended[0]
    assert written.total_cost_usd == pytest.approx(0.30)
    assert [(e.outcome, e.cost_usd) for e in written.reruns] == [("stopped", 0.25)]
    assert written.failed_sources == ["upwork"]


def test_a_rerun_paused_for_a_restart_is_not_taken_up_and_adds_what_it_spent(
    runs: GatedRuns,
) -> None:
    first = _ended_with_failures()
    manager = RunManager(runs)
    sink = EndedRuns()
    manager.start_run(_parameters("alice"), _rerun_of(first), [sink])
    assert manager.pause_runs_for_restart(wait_seconds=WAIT) == [first.run_id]
    (status,) = manager.runs()
    assert status.state == "completed"
    (_, written) = sink.reruns_ended[0]
    assert written == status.summary
    assert [(e.outcome, e.cost_usd) for e in written.reruns] == [("interrupted", 0.1)]
    assert written.total_cost_usd == pytest.approx(0.15)
    assert written.failed_sources == ["upwork"]  # offered again
    assert (sink.running, sink.stopped, sink.failed) == ([], [], [])


def test_a_rerun_read_before_another_rerun_of_the_run_ended_is_refused(
    runs: GatedRuns,
) -> None:
    first = _ended_with_failures()
    manager = RunManager(runs)
    manager.start_run(_parameters("alice"), _rerun_of(first), [EndedRuns()])
    runs.end(first.run_id)
    _wait_until(lambda: manager.runs()[0].rerun_sources == [])
    # A second click made from the run as read before the first rerun ended.
    with pytest.raises(NothingToRunAgainError):
        manager.start_run(_parameters("alice"), _rerun_of(first), [EndedRuns()])
    assert runs.started == [first.run_id]


def test_a_rerun_refused_before_its_graph_gives_the_run_its_record_back(
    runs: GatedRuns,
) -> None:
    manager = RunManager(runs)
    ended = manager.start_run(_parameters("alice"), RunOptions())
    runs.end(ended.run_id)
    _wait_until(lambda: manager.runs()[0].state == "failed")
    stored = manager.runs()[0].summary
    first = _ended_with_failures(ended.run_id)
    runs.fail_before_graph.add("bob")
    with pytest.raises(ConfigError):
        manager.start_run(_parameters("bob"), _rerun_of(first), [EndedRuns()])
    (status,) = manager.runs()
    assert (status.run_id, status.state, status.summary) == (ended.run_id, "failed", stored)


def test_only_the_latest_run_that_ran_offers_its_failed_sources_still_switched_on() -> None:
    first = _ended_with_failures()
    stored = StoredRun(
        run_id=first.run_id,
        state="completed",
        started_at=first.started_at,
        finished_at=first.finished_at,
        summary=first.model_copy(update={"failed_sources": ["linkedin", "upwork"]}),
    )
    # The day the run ended starts before its end; the next day, after it.
    its_day = first.finished_at - timedelta(hours=1)
    next_day = first.finished_at + timedelta(hours=1)
    options = rerun_options(first.run_id, stored, ["free_work", "upwork"], its_day)
    assert options.only_sources == ["upwork"]
    assert options.rerun_of == stored.summary
    refused = [
        ("019b0000-0000-7000-8000-0000000000ff", stored, ["upwork"], its_day),  # not the latest
        (first.run_id, None, ["upwork"], its_day),
        (first.run_id, stored, ["free_work"], its_day),  # its failed sources switched off since
        (first.run_id, stored.model_copy(update={"state": "stopped"}), ["upwork"], its_day),
        (first.run_id, stored, ["upwork"], next_day),  # the next run reads them
    ]
    for run_id, latest, switched_on, today_starts_at in refused:
        with pytest.raises(NothingToRunAgainError):
            rerun_options(run_id, latest, switched_on, today_starts_at)
