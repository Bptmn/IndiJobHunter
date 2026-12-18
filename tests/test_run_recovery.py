"""The runs a restart cut short, taken up when the API starts again (`api/run_recovery.py`)."""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from api_services import api_services
from fastapi.testclient import TestClient

from indijobhunter.api import create_app
from indijobhunter.api.run_manager import RunManager
from indijobhunter.api.run_recovery import MAX_RESUMES, RunRecovery, UnfinishedRun
from indijobhunter.config.parameter_store import ProfileNotFoundError
from indijobhunter.runner import RunOptions
from indijobhunter.sinks.postgres_results import RunTrigger

STARTED_AT = datetime.now(UTC) - timedelta(minutes=12)


def _run(run_id: str, resumes: int = 0) -> UnfinishedRun:
    return UnfinishedRun(run_id, "manual", STARTED_AT, resumes)


class UnfinishedRunsInMemory:
    def __init__(self, runs: list[UnfinishedRun]) -> None:
        self.runs = runs
        self.resumes: list[str] = []

    def list_unfinished_runs(self) -> list[UnfinishedRun]:
        return list(self.runs)

    def count_resume(self, run_id: str) -> None:
        self.resumes.append(run_id)


class RecordedRuns:
    """The output of the runs of a trigger, like `PostgresResultsSink`."""

    name = "recorded_runs"

    def __init__(self, trigger: RunTrigger) -> None:
        self.trigger = trigger
        self.interrupted: list[str] = []
        self.failed: list[tuple[str, str]] = []

    def emit(self, events: Any, summary: Any) -> None:  # pragma: no cover - no run ends here
        raise AssertionError("no run ends in these tests")

    def emit_offer(self, event: Any) -> None:  # pragma: no cover - no run goes here
        raise AssertionError("no run goes in these tests")

    def record_running_run(self, run_id: str, started_at: datetime) -> None: ...

    def record_failed_run(self, run_id: str, started_at: datetime, error: str) -> None:
        self.failed.append((run_id, error))

    def record_stopped_run(self, run_id: str, started_at: datetime, cost_usd: float) -> None: ...

    def record_step_seconds(self, run_id: str, step_seconds: dict[str, int]) -> None: ...

    def record_rerun_ended(self, run_id: str, summary: Any) -> None: ...

    def record_interrupted_run(self, run_id: str) -> None:
        self.interrupted.append(run_id)


class StartedRuns:
    """The run manager, noting what it is asked to start."""

    def __init__(self) -> None:
        self.started: list[RunOptions] = []

    def start_run(self, parameters: Any, options: RunOptions, extra_sinks: Any) -> Any:
        self.started.append(options)


class Parameters:
    def __init__(self, key: str = "profile", missing: bool = False) -> None:
        self.key = key
        self.missing = missing

    def load_run_parameters(self) -> Any:
        if self.missing:
            raise ProfileNotFoundError()
        return SimpleNamespace(profile_key=self.key)


@pytest.fixture
def recovery_parts() -> SimpleNamespace:
    return SimpleNamespace(
        runs=StartedRuns(),
        parameters=Parameters(),
        results={},
        checkpointed=set(),
        deleted_except=[],
    )


def _recovery(parts: SimpleNamespace, unfinished: UnfinishedRunsInMemory) -> RunRecovery:
    def results_for_run(trigger: RunTrigger) -> RecordedRuns:
        return parts.results.setdefault(trigger, RecordedRuns(trigger))

    def delete_checkpoints_except(keep: Iterable[str]) -> list[str]:
        parts.deleted_except.append(sorted(keep))
        return []

    return RunRecovery(
        unfinished_runs=unfinished,
        runs=parts.runs,
        parameters=parts.parameters,
        results_for_run=results_for_run,
        checkpointed_runs=lambda: set(parts.checkpointed),
        delete_checkpoints_except=delete_checkpoints_except,
    )


def test_the_runs_left_are_taken_up_from_their_checkpoints(
    recovery_parts: SimpleNamespace,
) -> None:
    unfinished = UnfinishedRunsInMemory([_run("run-left")])
    recovery_parts.checkpointed = {"run-left", "run-of-a-cli"}
    taken_up = _recovery(recovery_parts, unfinished).take_up_unfinished_runs()

    assert taken_up == ["run-left"]
    assert unfinished.resumes == ["run-left"]
    [run] = recovery_parts.runs.started
    assert (run.run_id, run.resume, run.started_at) == ("run-left", True, STARTED_AT)
    # The checkpoints of every other run go.
    assert recovery_parts.deleted_except == [["run-left"]]


def test_a_run_taken_up_too_many_times_is_interrupted(recovery_parts: SimpleNamespace) -> None:
    unfinished = UnfinishedRunsInMemory([_run("run-crashing", resumes=MAX_RESUMES)])
    recovery_parts.checkpointed = {"run-crashing"}
    taken_up = _recovery(recovery_parts, unfinished).take_up_unfinished_runs()

    assert taken_up == []
    assert recovery_parts.runs.started == []
    assert recovery_parts.results["manual"].interrupted == ["run-crashing"]
    assert recovery_parts.deleted_except == [[]]  # its checkpoints go too


def test_a_run_without_checkpoints_is_interrupted_not_run_again(
    recovery_parts: SimpleNamespace,
) -> None:
    # Its end was not written, or memory is not in Postgres: starting it again would bill it twice.
    unfinished = UnfinishedRunsInMemory([_run("run-ended")])
    taken_up = _recovery(recovery_parts, unfinished).take_up_unfinished_runs()

    assert taken_up == []
    assert recovery_parts.runs.started == []
    assert recovery_parts.results["manual"].interrupted == ["run-ended"]


def test_a_run_replaced_with_a_later_one_is_interrupted(
    recovery_parts: SimpleNamespace,
) -> None:
    """The start before could not read the runs; the user, told the run was interrupted, started
    another. Taking the older one up would stop the later one."""
    older = UnfinishedRun("run-older", "manual", STARTED_AT, 0, superseded=True)
    later = _run("run-later")
    recovery_parts.checkpointed = {"run-older", "run-later"}
    unfinished = UnfinishedRunsInMemory([older, later])
    taken_up = _recovery(recovery_parts, unfinished).take_up_unfinished_runs()

    assert taken_up == ["run-later"]
    assert recovery_parts.results["manual"].interrupted == ["run-older"]
    assert recovery_parts.deleted_except == [["run-later"]]


def test_a_run_that_cannot_be_taken_up_is_interrupted(recovery_parts: SimpleNamespace) -> None:
    class Refusing(StartedRuns):
        def start_run(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("two runs left going")

    recovery_parts.runs = Refusing()
    recovery_parts.checkpointed = {"run-going"}
    unfinished = UnfinishedRunsInMemory([_run("run-going")])
    assert _recovery(recovery_parts, unfinished).take_up_unfinished_runs() == []
    assert recovery_parts.results["manual"].interrupted == ["run-going"]
    assert recovery_parts.deleted_except == [[]]


def test_a_run_whose_parameters_are_gone_ends_failed(recovery_parts: SimpleNamespace) -> None:
    recovery_parts.parameters = Parameters(missing=True)
    recovery_parts.checkpointed = {"run-orphan"}
    unfinished = UnfinishedRunsInMemory([_run("run-orphan")])
    taken_up = _recovery(recovery_parts, unfinished).take_up_unfinished_runs()

    assert taken_up == []
    assert recovery_parts.results["manual"].failed == [("run-orphan", "no profile yet")]


def test_the_api_starts_even_when_the_runs_cannot_be_read(
    recovery_parts: SimpleNamespace,
) -> None:
    class Unreachable(UnfinishedRunsInMemory):
        def list_unfinished_runs(self) -> list[UnfinishedRun]:
            raise ConnectionError("the database is restarting")

    taken_up = _recovery(recovery_parts, Unreachable([])).take_up_unfinished_runs()
    assert taken_up == []


def test_the_api_takes_up_the_runs_at_start_and_pauses_them_at_stop() -> None:
    steps: list[str] = []

    class Recovery:
        def take_up_unfinished_runs(self) -> list[str]:
            steps.append("take up")
            return []

    class Runs(RunManager):
        def pause_runs_for_restart(self, wait_seconds: float = 0.0) -> list[str]:
            steps.append("pause")
            return []

    services = api_services(
        Parameters(),  # type: ignore[arg-type]
        runs=Runs(),
        run_recovery=Recovery(),  # type: ignore[arg-type]
    )
    with TestClient(create_app(services)):
        assert steps == ["take up"]
    assert steps == ["take up", "pause"]
