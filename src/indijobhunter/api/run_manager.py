"""Runs started by the API: each in a background thread, one at a time (the app's one profile has
one memory), so the daily run never collides with "run now" and no two runs read the sites at
once. A run is named when it is asked for, so the interface follows it
from then on.

The manager only schedules `run_watch_pass_with_parameters` and records what it reports: the run
id, its progress (each branch of each step as it starts and finishes, from LangGraph's streams,
and each source's share of the steps that read the sites) and its outcome, summary or error.
Records are kept in the API process only, for the interface to follow a run, and only the latest
`MAX_KEPT_RUNS`. The database keeps the run itself (`RunRecorder`): going, then how it ended, so
that the history keeps it and a restart of the API takes it up again (`run_recovery.py`). Before
the process restarts, `pause_runs_for_restart` pauses the runs going: each ends at its next step
or branch, keeping its checkpoints. The branches' progress goes to the API's logs too
(`run_log.py`).

A run of the latest run's failed sources again (`rerun_options`) is a run of the manager like any
other, one at a time, under that run's id: its record stands for that run, its row is never
`running` again, and how it ends is added to that run's summary (`RunSummary.with_rerun`). Cut
short by a restart, it is not taken up: that run stays as it was, its sources still failed.

An unexpected error is shown as a fixed text: its message may name a database host or a login,
and the API's logs keep the whole of it. So is an output's failure, which wraps such an error
(the database the results go to unreachable): the user is told which output failed.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal, Protocol, runtime_checkable

from langsmith import uuid7
from pydantic import AwareDatetime, BaseModel, Field

from indijobhunter.api.run_log import RunLog
from indijobhunter.config.errors import ConfigError
from indijobhunter.config.parameter_store import RunParameters
from indijobhunter.domain.output import RunResult, RunSummary
from indijobhunter.graph.progress import SourceProgress
from indijobhunter.graph.state import RunPausedError, RunStoppedError
from indijobhunter.reporting.inbox import RunHistoryEntry, StoredRun
from indijobhunter.runner import (
    RunnerError,
    RunNotResumableError,
    RunOptions,
    SinkError,
    StageProgress,
    run_watch_pass_with_parameters,
)
from indijobhunter.sinks.base import Sink
from indijobhunter.sinks.postgres_results import StoredRunState

logger = logging.getLogger(__name__)

RunState = Literal["running", "completed", "failed", "stopped"]
# Finished runs whose record the process keeps, the oldest dropped first.
MAX_KEPT_RUNS = 50
# How long a restart waits for the runs going to pause: a branch already going (an LLM call, a
# detail page) ends first; a source still reading its site past it is read again when the run is
# taken up. Below the deployment's stop grace period (docs/deployment.md, "Redeploying").
PAUSE_WAIT_SECONDS = 60.0


class SourceStatus(BaseModel):
    """A source's share of a step that reads the sites (the collection, the detail pages): still
    reading, done or failed, and what it did so far."""

    source: str
    state: Literal["reading", "done", "failed"]
    count: int = Field(
        default=0,
        description="The offers it collected, or the detail pages it went through so far "
        "(opened, or passed once its site refused or its page budget ran out).",
    )
    total: int | None = Field(
        default=None,
        description="The detail pages its offers asked for so far; none for a collection.",
    )
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None


class StageStatus(BaseModel):
    """A step of the run so far: how many of its branches started (one per source or per offer
    in a fan-out, otherwise one) and finished, what they wrote, the offers they finished per
    status, each source's share when the step reads the sites, and when the step started and
    finished."""

    node: str
    started: int = 0
    finished: int = 0
    counts: dict[str, int] = Field(default_factory=dict)
    offers_by_status: dict[str, int] = Field(default_factory=dict)
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = Field(
        default=None, description="Once every branch it started has finished."
    )
    last_branch_finished_at: AwareDatetime | None = Field(
        default=None,
        description="When its latest branch finished: for a step of the offers' ways, its end once "
        "every offer went through it, before the step it runs inside ends.",
    )
    sources: list[SourceStatus] = Field(
        default_factory=list,
        description="For the collection and the detail pages, each source in the order it started.",
    )


class RunStatus(BaseModel):
    """Where a run stands: state, progress step by step, then its summary or its error."""

    run_id: str
    state: RunState
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    stage: str | None = Field(default=None, description="The step running now.")
    stages: list[StageStatus] = Field(default_factory=list)
    stop_requested: bool = Field(
        default=False, description="Its user asked to stop it: it ends at its next step."
    )
    resumed: bool = Field(
        default=False,
        description="Taken up after a restart of the API: the steps it went through before are "
        "not shown again.",
    )
    rerun_sources: list[str] = Field(
        default_factory=list,
        description="While it goes, the failed sources of an ended run it reads again under that "
        "run's id, whose start, end and summary it shows; empty for a run of its own.",
    )
    summary: RunSummary | None = None
    error: str | None = None


class LastRun(BaseModel):
    """The latest run, for the banner: in progress with its current step, or how it
    ended; `interrupted` when a restart of the API cut it short for good."""

    run_id: str
    state: StoredRunState
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    stage: str | None = None
    stages: list[StageStatus] = []
    stop_requested: bool = False
    resumed: bool = False
    rerun_sources: list[str] = []
    summary: RunSummary | None = None
    error: str | None = None
    sources_to_run_again: list[str] = Field(
        default=[],
        description="The failed sources a run of them again would read, offered on the latest "
        "run that completed, on the day it ended, while no run goes "
        "(`POST /runs/{run_id}/rerun`).",
    )

    def latest_news(self) -> datetime:
        """When the run last changed: its end, or its start while it has none."""
        return self.finished_at or self.started_at


class RunWatchPass(Protocol):
    """`run_watch_pass_with_parameters`, or a test double with the same call."""

    def __call__(
        self,
        parameters: RunParameters,
        options: RunOptions,
        *,
        on_run_started: Callable[[str, datetime], None],
        on_stage_progress: Callable[[StageProgress], None],
        on_source_progress: Callable[[SourceProgress], None],
        stop_requested: threading.Event,
        pause_requested: threading.Event,
        extra_sinks: list[Sink] | None = None,
    ) -> RunResult: ...


class RunAlreadyActiveError(Exception):
    """The profile already has a run in progress (runs of a profile share its memory)."""

    def __init__(self, run_id: str | None) -> None:
        self.run_id = run_id
        super().__init__(f"a run is already in progress for this profile: {run_id}")


class RunNotFoundError(Exception):
    """No run of that id is known to this process."""

    def __init__(self, run_id: str) -> None:
        super().__init__(f"no run {run_id}")


class RunAlreadyOverError(Exception):
    """The run asked to stop is already over."""

    def __init__(self, run_id: str) -> None:
        super().__init__(f"run {run_id} is already over")


UNEXPECTED_ERROR_MESSAGE = "the run stopped on an unexpected error (the API's logs tell which)"


class NothingToRunAgainError(RunnerError):
    """The run asked for has no failed source to read again now: it is not the latest run that
    ran, or did not complete, or did not end today, or its failed sources were all switched off
    since."""

    def __init__(self) -> None:
        super().__init__(
            "only the latest run's failed sources can run again, on the day it ended, while "
            "they are switched on"
        )


def _ran_again_since(known: "RunRecord | None", read: RunSummary) -> bool:
    """Whether this process ended a rerun of the run after `read`, the run's summary as a caller
    read it: its record then holds more reruns than that summary."""
    summary = known.summary if known is not None else None
    return summary is not None and len(summary.reruns) > len(read.reruns)


def sources_to_run_again(
    state: StoredRunState,
    summary: RunSummary | None,
    ended_at: datetime | None,
    switched_on: list[str],
    today_starts_at: datetime,
) -> list[str]:
    """The failed sources of a completed run that a run of them again would read: those still
    switched on, on the day the run ended (from `today_starts_at`, in the user's time zone). To
    ask only of the latest run that ran: a later run read them from where they failed, or holds
    the lock.

    Only on its day, as the offers a rerun finds are dated by the run's end (`app.runs`), which
    makes them new only that day and starts their archive clock then; a run of a later day reads
    the failed sources from where they failed anyway, as a failed source keeps its cursor."""
    if state != "completed" or summary is None:
        return []
    if ended_at is None or ended_at < today_starts_at:
        return []
    return [source for source in summary.failed_sources if source in switched_on]


def rerun_options(
    run_id: str,
    latest_ran: StoredRun | None,
    switched_on: list[str],
    today_starts_at: datetime,
) -> RunOptions:
    """How to run again the failed sources of run `run_id`, which must be the latest run that
    ran (`latest_ran`, a skipped day aside) and have ended today: its sources still switched on,
    under its id, reading back as far as it did. `NothingToRunAgainError` otherwise."""
    if latest_ran is None or latest_ran.run_id != run_id or latest_ran.summary is None:
        raise NothingToRunAgainError()
    sources = sources_to_run_again(
        latest_ran.state,
        latest_ran.summary,
        latest_ran.finished_at,
        switched_on,
        today_starts_at,
    )
    if not sources:
        raise NothingToRunAgainError()
    return RunOptions(only_sources=sources, rerun_of=latest_ran.summary)


def offer_sources_to_run_again(
    last: LastRun | None,
    latest_ran_run: Callable[[], StoredRun | None],
    switched_on: list[str],
    today_starts_at: datetime,
) -> LastRun | None:
    """The banner's run with the failed sources it offers to run again: none while a run goes,
    and only when it is the latest run that ran (`latest_ran_run`, read only then) and ended
    today."""
    if last is None or last.state != "completed" or not last.summary:
        return last
    if not last.summary.failed_sources:
        return last
    latest = latest_ran_run()
    if latest is None or latest.run_id != last.run_id:
        return last
    sources = sources_to_run_again(
        last.state, last.summary, last.finished_at, switched_on, today_starts_at
    )
    return last.model_copy(update={"sources_to_run_again": sources})


def mark_sources_to_run_again(
    history: list[RunHistoryEntry],
    switched_on: list[str],
    run_going: bool,
    today_starts_at: datetime,
) -> list[RunHistoryEntry]:
    """The history, newest first, its latest run that ran (a skipped day aside) with the failed
    sources it offers to run again, if it ended today and unless a run goes (a rerun keeps that
    run's row ended)."""
    latest = next((entry for entry in history if entry.state != "skipped"), None)
    if latest is None or run_going:
        return history
    sources = sources_to_run_again(
        latest.state, latest.summary, latest.finished_at, switched_on, today_starts_at
    )
    return [
        entry.model_copy(update={"sources_to_run_again": sources}) if entry is latest else entry
        for entry in history
    ]


class ApiRestartingError(RunnerError):
    """The process is about to restart: no run starts any more (the scheduler's last check)."""

    def __init__(self) -> None:
        super().__init__("the API is restarting: start the run again in a minute")


@runtime_checkable
class RunRecorder(Protocol):
    """An output that also keeps the run itself: while it goes, so that a restart of the API
    takes it up again, how it ended without results, failed or stopped, and once it completed how
    long each step took (`PostgresResultsSink`)."""

    def record_running_run(self, run_id: str, started_at: datetime) -> None: ...

    def record_failed_run(self, run_id: str, started_at: datetime, error: str) -> None: ...

    def record_stopped_run(self, run_id: str, started_at: datetime, cost_usd: float) -> None: ...

    def record_step_seconds(self, run_id: str, step_seconds: dict[str, int]) -> None: ...

    def record_rerun_ended(self, run_id: str, summary: RunSummary) -> None: ...


def _error_message(error: BaseException) -> str:
    """What the user is told: the parameters' and the run options' own messages, otherwise a
    fixed text (an unexpected error's message may hold internal details, and so may the cause an
    output's failure wraps)."""
    if isinstance(error, SinkError):
        return f"the output '{error.sink}' failed (the API's logs tell why)"
    if isinstance(error, ConfigError | RunnerError):
        return str(error)
    return UNEXPECTED_ERROR_MESSAGE


def _is_expected(error: BaseException) -> bool:
    """Whether the run ended on an error whose message tells all: refused parameters or run
    options, a stop or a pause. Any other error is logged with its traceback."""
    return isinstance(error, ConfigError | RunnerError | RunStoppedError | RunPausedError)


class RunRecord:
    """What one run reported so far; written by its thread, read by the API's requests."""

    def __init__(
        self,
        run_id: str,
        sinks: list[Sink] | None = None,
        resumed: bool = False,
        started_at: datetime | None = None,
        rerun_of: RunSummary | None = None,
        rerun_sources: list[str] | None = None,
    ) -> None:
        self.run_id = run_id
        self.sinks = sinks or []  # the outputs added to the settings' (the database's)
        # When it was asked for, until its graph starts; a run taken up again keeps its own start.
        self.started_at = started_at or datetime.now(UTC)
        # A run of an ended run's failed sources again (`rerun_options`): its record stands for
        # that run, showing its start, end and summary, its own start kept apart.
        self.rerun_of = rerun_of
        self.rerun_sources = rerun_sources or []
        self.graph_started_at = self.started_at
        # Taken up from its checkpoints after a restart of the API (run_recovery.py): nobody is
        # waiting for it to raise its error, and its earlier steps are not shown.
        self.resumed = resumed
        self.graph_started = False  # its graph runs: the parameters and options were accepted
        self.finished_at: datetime | None = None
        self.stages: dict[str, StageStatus] = {}  # in the order the steps started
        # The steps of an offer's own way, each with the step it runs inside (`analyse_offer`).
        self._within: dict[str, str] = {}
        self.stage: str | None = None  # the step running now
        self.log = RunLog(run_id)
        self.summary: RunSummary | None = None
        self.error: BaseException | None = None
        self.stop_requested = threading.Event()  # set by its user, read by the run's steps
        self.pause_requested = threading.Event()  # set before a restart, read by the run's steps
        self.announced = threading.Event()  # its graph started, or the run failed before it
        self.ended = threading.Event()  # its thread has recorded how it ended
        self._lock = threading.Lock()

    @property
    def is_finished(self) -> bool:
        return self.finished_at is not None

    def add_progress(self, progress: StageProgress) -> None:
        with self._lock:
            stage = self.stages.setdefault(progress.node, StageStatus(node=progress.node))
            if progress.within is not None:
                self._within[progress.node] = progress.within
            if progress.event == "started":
                stage.started += 1
                stage.started_at = stage.started_at or progress.at
                # A step inside an offer's way gets branches until every offer's way has ended.
                stage.finished_at = None
                self.stage = progress.within or progress.node
            else:
                stage.finished += 1
                stage.last_branch_finished_at = progress.at
                for key, count in progress.counts.items():
                    stage.counts[key] = stage.counts.get(key, 0) + count
                for status, count in progress.offers_by_status.items():
                    stage.offers_by_status[status] = stage.offers_by_status.get(status, 0) + count
                self._close_ended_stages(progress.at)
            started, finished, counts = stage.started, stage.finished, dict(stage.counts)
        if progress.within is not None:
            return  # the log follows the step it runs inside, which ends with every offer's way
        if progress.event == "started":
            self.log.stage_started(progress.node, progress.at)
        else:
            self.log.branch_finished(progress.node, progress.at, finished, started, counts)

    def _close_ended_stages(self, at: datetime) -> None:
        """Mark as ended every step whose branches all ended, those of an offer's way once the
        step they run inside ended too, with the sources still reading its pages."""
        outer = [stage for stage in self.stages.values() if stage.node not in self._within]
        inner = [stage for stage in self.stages.values() if stage.node in self._within]
        for stage in outer + inner:
            parent = self.stages.get(self._within.get(stage.node, ""))
            ended = stage.finished >= stage.started and (parent is None or parent.finished_at)
            if not ended or stage.finished_at is not None:
                continue
            stage.finished_at = at
            for source in stage.sources:
                if source.state == "reading":
                    source.state, source.finished_at = "done", at
                if source.total is not None:  # a source's pages, told once they all ended
                    self.log.pages_gone_through(
                        stage.node, source.source, source.count, source.total
                    )

    def add_source_progress(self, progress: SourceProgress) -> None:
        with self._lock:
            stage = self.stages.setdefault(progress.node, StageStatus(node=progress.node))
            status = next((s for s in stage.sources if s.source == progress.source), None)
            if status is None:
                status = SourceStatus(
                    source=progress.source, state="reading", started_at=progress.at
                )
                stage.sources.append(status)
            status.count = progress.count
            if progress.total is not None:
                status.total = progress.total
            if progress.event in ("finished", "failed"):
                status.state = "done" if progress.event == "finished" else "failed"
                status.finished_at = progress.at

    def step_seconds(self) -> dict[str, int]:
        """How long each step took so far: from its first branch's start to its last branch's
        end, for the steps with a branch finished. None for a run taken up after a restart: its
        record saw only the branches left, so the step it was in would seem shorter than it was."""
        if self.resumed:
            return {}
        with self._lock:
            return {
                stage.node: round((ended - started).total_seconds())
                for stage in self.stages.values()
                if (started := stage.started_at) is not None
                and (ended := stage.last_branch_finished_at) is not None
            }

    def finish(
        self,
        result: RunResult | None,
        error: BaseException | None,
        summary: RunSummary | None = None,
    ) -> None:
        """Record how the run ended; `summary`, for a rerun that did not complete, is the run it
        completes as it now stands."""
        with self._lock:
            self.summary = result.summary if result is not None else summary
            self.error = error
            self.finished_at = datetime.now(UTC)
        self.announced.set()
        self.ended.set()

    def status(self) -> RunStatus:
        if self.rerun_of is not None:
            return self._rerun_status()
        with self._lock:
            state: RunState = "running"
            # A run paused for a restart is still to finish: the next process takes it up.
            if self.is_finished and not isinstance(self.error, RunPausedError):
                state = "completed"
                if isinstance(self.error, RunStoppedError):
                    state = "stopped"
                elif self.error is not None:
                    state = "failed"
            return RunStatus(
                run_id=self.run_id,
                state=state,
                started_at=self.started_at,
                finished_at=self.finished_at,
                stage=self.stage,
                stages=[stage.model_copy(deep=True) for stage in self.stages.values()],
                stop_requested=self.stop_requested.is_set() and not self.is_finished,
                resumed=self.resumed,
                summary=self.summary,
                error=_error_message(self.error) if self.error and state == "failed" else None,
            )

    def _rerun_status(self) -> RunStatus:
        """A rerun stands for the run it completes: going while it reads its sources, then that
        run as it ended, with what the rerun added (its `reruns`), however the rerun ended. A
        rerun paused for a restart is not taken up, so it ended too."""
        assert self.rerun_of is not None
        with self._lock:
            going = not self.is_finished
            return RunStatus(
                run_id=self.run_id,
                state="running" if going else "completed",
                started_at=self.rerun_of.started_at,
                finished_at=None if going else self.rerun_of.finished_at,
                stage=self.stage,
                stages=[stage.model_copy(deep=True) for stage in self.stages.values()],
                stop_requested=self.stop_requested.is_set() and going,
                rerun_sources=self.rerun_sources if going else [],
                summary=self.summary or self.rerun_of,
            )


class RunManager:
    """Starts runs in background threads and keeps their records; one run going at a time."""

    def __init__(
        self,
        run_watch_pass: RunWatchPass = run_watch_pass_with_parameters,
        max_kept_runs: int = MAX_KEPT_RUNS,
    ) -> None:
        self._run_watch_pass = run_watch_pass
        self._max_kept_runs = max_kept_runs
        self._lock = threading.Lock()
        self._active: RunRecord | None = None  # the run going: runs of the profile share its memory
        self._runs: dict[str, RunRecord] = {}  # by run id
        self._pausing = False  # the process is about to restart: no run starts any more

    def start_run(
        self,
        parameters: RunParameters,
        options: RunOptions,
        extra_sinks: list[Sink] | None = None,
    ) -> RunStatus:
        """Start a run and return its status; `RunAlreadyActiveError` while another run goes. The
        run is `options.run_id` when the caller named it (a run taken up after
        a restart), a new one otherwise.

        The run is returned once its graph starts, so a problem found before the first step
        (parameters, run options) is raised here and the caller can answer it directly. A run
        taken up after a restart (`options.resume`), which nobody waits for, is returned at once;
        whatever fails later ends up in its status.
        """
        run_id = options.run_id or str(uuid7())
        # The API's runs keep memory and checkpoints in its database, for the next process to
        # take them up after a restart.
        named = replace(options, run_id=run_id, memory_in_database=True)
        record = RunRecord(
            run_id,
            extra_sinks,
            resumed=options.resume,
            started_at=options.started_at,
            rerun_of=options.rerun_of,
            rerun_sources=options.only_sources if options.rerun_of is not None else None,
        )
        with self._lock:
            if self._pausing:
                raise ApiRestartingError()
            if self._active is not None:
                raise RunAlreadyActiveError(self._active.run_id)
            replaced = self._runs.get(run_id)
            if options.rerun_of is not None and _ran_again_since(replaced, options.rerun_of):
                # Another rerun of the run ended since the caller read it: this one would write
                # the run over what that one added.
                raise NothingToRunAgainError()
            self._active = record
            self._runs[run_id] = record
            self._drop_oldest_finished_runs()
        threading.Thread(
            target=self._execute,
            args=(record, parameters, named),
            name=f"run:{run_id}",
            daemon=True,
        ).start()
        if options.resume:
            return record.status()
        record.announced.wait()
        if not record.graph_started and record.error is not None:
            with self._lock:
                # A rerun refused gives the run it stood for its own record back.
                if replaced is not None:
                    self._runs[run_id] = replaced
                else:
                    self._runs.pop(run_id, None)
            raise record.error
        return record.status()

    def _execute(self, record: RunRecord, parameters: RunParameters, options: RunOptions) -> None:
        def graph_started(_: str, started_at: datetime) -> None:
            record.graph_started_at = started_at
            if record.rerun_of is None:
                record.started_at = started_at  # its trace's start, or its own when taken up again
                self._record_running(record)
            # A rerun's row stays the run it completes, ended: never taken up after a restart.
            record.graph_started = True
            record.log.run_started(record.resumed, record.rerun_sources)
            record.announced.set()

        result: RunResult | None = None
        error: BaseException | None = None
        try:
            result = self._run_watch_pass(
                parameters,
                options,
                on_run_started=graph_started,
                on_stage_progress=record.add_progress,
                on_source_progress=record.add_source_progress,
                stop_requested=record.stop_requested,
                pause_requested=record.pause_requested,
                extra_sinks=record.sinks or None,
            )
            # Every step's progress was told before the run returned: its durations are whole. A
            # rerun's summary is the run it completes, whose durations stay that run's.
            if record.rerun_of is None:
                seconds = record.step_seconds()
                result = result.model_copy(
                    update={"summary": result.summary.model_copy(update={"step_seconds": seconds})}
                )
                self._record_step_seconds(record, seconds)
        except BaseException as exc:  # recorded for the API; the thread ends here anyway
            error = exc
            # Asked to stop or to pause, a run ends however its ending process lets it (an error
            # refused by the interpreter shutting down, its lock never taken): a stopped run is
            # stopped, a paused one is taken up by the next process. A stop wins over a pause.
            asked = record.stop_requested.is_set() or record.pause_requested.is_set()
            if asked and not _is_expected(exc):
                logger.warning("run %s ended while asked to end", record.run_id, exc_info=exc)
            if record.stop_requested.is_set() and not isinstance(exc, RunStoppedError):
                error = RunStoppedError(getattr(exc, "cost_usd", 0.0))
            elif record.pause_requested.is_set() and not isinstance(exc, RunStoppedError):
                error = RunPausedError(getattr(exc, "cost_usd", 0.0))
            elif not _is_expected(exc):
                logger.exception("run %s failed", record.run_id)
        finally:
            # A rerun that did not complete writes how it ended before it frees the place, so the
            # next rerun of the same run reads the run with it.
            completed = self._end_of_rerun(record, error) if result is None else None
            if record.rerun_of is not None:
                # Known before the place is free, for the next rerun to see it ran
                # (`_ran_again_since`).
                record.summary = result.summary if result is not None else completed
            # Free the place before marking the run finished, so that a client told the run is
            # over can start the next one at once.
            with self._lock:
                if self._active is record:
                    self._active = None
            record.finish(result, error, completed)
            took = (record.finished_at or record.graph_started_at) - record.graph_started_at
            if result is not None:
                record.log.run_completed(result.summary, took, rerun=record.rerun_of is not None)
            elif isinstance(error, RunStoppedError):
                record.log.run_stopped(error.cost_usd, took)
                if record.rerun_of is None:
                    self._record_stop(record, error.cost_usd)
            elif isinstance(error, RunPausedError):
                # Its row stays running: the next start of the API takes it up; a rerun's stays
                # the run it completes, ended.
                record.log.run_paused(error.cost_usd, took, taken_up=record.rerun_of is None)
            elif isinstance(error, RunNotResumableError):
                # The process it comes from ended it and wrote how: nothing to add, and the
                # banner reads that row rather than this record.
                record.log.run_failed(str(error), took)
                with self._lock:
                    self._runs.pop(record.run_id, None)
            elif error is not None:
                record.log.run_failed(_error_message(error), took)
                # A run refused before its graph started was raised to its caller, who answers
                # it; any other failure is kept with the results.
                if record.rerun_of is None and (record.graph_started or record.resumed):
                    self._record_failure(record, error)

    def _end_of_rerun(self, record: RunRecord, error: BaseException | None) -> RunSummary | None:
        """For a rerun that did not complete once its graph started, the run it completes with
        how it ended, written to its row: stopped by its user or interrupted by a restart, with
        what it spent, or failed. A rerun refused before its graph adds nothing. One interrupted
        is never taken up: its sources stay failed, offered again."""
        if record.rerun_of is None or not record.graph_started or error is None:
            return None
        if isinstance(error, RunNotResumableError):
            return record.rerun_of
        outcome: Literal["stopped", "interrupted", "failed"] = "failed"
        cost_usd: float | None = None
        if isinstance(error, RunStoppedError):
            outcome, cost_usd = "stopped", error.cost_usd
        elif isinstance(error, RunPausedError):
            outcome, cost_usd = "interrupted", error.cost_usd
        summary = record.rerun_of.with_rerun_ended(
            record.rerun_sources, record.graph_started_at, datetime.now(UTC), outcome, cost_usd
        )
        self._record(
            record, "rerun's end", lambda sink: sink.record_rerun_ended(record.run_id, summary)
        )
        return summary

    def _record(self, record: RunRecord, what: str, write: Callable[[RunRecorder], None]) -> None:
        """Write the run's row through each output that keeps runs; a failure is logged, never
        raised: the run itself goes on, and its outcome is written in full at its end."""
        for sink in record.sinks:
            if not isinstance(sink, RunRecorder):
                continue
            try:
                write(sink)
            except Exception:
                logger.exception("the %s of run %s could not be recorded", what, record.run_id)

    def _record_running(self, record: RunRecord) -> None:
        self._record(
            record, "start", lambda sink: sink.record_running_run(record.run_id, record.started_at)
        )

    def _record_failure(self, record: RunRecord, error: BaseException) -> None:
        message = _error_message(error)
        self._record(
            record,
            "failure",
            lambda sink: sink.record_failed_run(record.run_id, record.started_at, message),
        )

    def _record_step_seconds(self, record: RunRecord, step_seconds: dict[str, int]) -> None:
        """Keep how long each step took with the completed run, which the history shows."""
        self._record(
            record,
            "step durations",
            lambda sink: sink.record_step_seconds(record.run_id, step_seconds),
        )

    def _record_stop(self, record: RunRecord, cost_usd: float) -> None:
        """Keep the stopped run, so the history shows it and a stopped daily run counts as the
        day's run (a restart does not start it, and bill it, again)."""
        self._record(
            record,
            "stop",
            lambda sink: sink.record_stopped_run(record.run_id, record.started_at, cost_usd),
        )

    def pause_runs_for_restart(self, wait_seconds: float = PAUSE_WAIT_SECONDS) -> list[str]:
        """Before the process restarts: start no run any more, and pause the runs going, each
        at its next step or branch, a source reading its site at its next request or wait, waiting
        up to `wait_seconds` for them to end (a branch already going ends first, then its
        checkpoint is written). A run still going after the wait loses
        only what it does past its last checkpoint. Returns the runs paused, all of which the next
        start takes up."""
        with self._lock:
            self._pausing = True
            active = self._active
            going = [active] if active is not None and not active.is_finished else []
        for record in going:
            record.pause_requested.set()
        deadline = time.monotonic() + wait_seconds
        for record in going:
            if not record.ended.wait(max(0.0, deadline - time.monotonic())):
                logger.warning("run %s still going when the API stops", record.run_id)
        return [record.run_id for record in going]

    def stop_run(self, run_id: str) -> RunStatus:
        """Ask a run to stop: it ends at its next step or branch (its thread records it).
        `RunNotFoundError` for a run this process does not know, `RunAlreadyOverError` for one
        already over."""
        with self._lock:
            record = self._runs.get(run_id)
            if record is None:
                raise RunNotFoundError(run_id)
            if record.is_finished:
                raise RunAlreadyOverError(run_id)
            record.stop_requested.set()
        return record.status()

    def last_run(self, latest_stored_run: Callable[[], StoredRun | None]) -> LastRun | None:
        """The run going, or else the one with the latest news (its end, or its start while it
        has none) among those this process knows and the one stored with the latest news
        (`latest_stored_run`, read only when no run goes); none before the first run.

        A run going is the one the banner follows, whatever was recorded since: a daily run
        skipped while it goes is recorded after it started. A run this process knows is its own
        record, even once it is stored: only the record holds its steps, and the stored copy
        starts a little later (with the run's trace), so the steps would otherwise go the moment
        the run completes."""
        known = {status.run_id: LastRun(**status.model_dump()) for status in self.runs()}
        going = [run for run in known.values() if run.state == "running"]
        if going:  # one at a time
            return going[0]
        runs = list(known.values())
        stored = latest_stored_run()
        if stored is not None and stored.run_id not in known:
            last = LastRun(**stored.model_dump())
            # The API takes up at start every run recorded as going: one this process does not
            # know is one it could not take up, which no one runs (its user starts another; the
            # next start of the API tries it again).
            if last.state == "running":
                last = last.model_copy(update={"state": "interrupted"})
            runs.append(last)
        return max(runs, key=LastRun.latest_news, default=None)

    def delete_all_data_while_idle(self, delete_data: Callable[[], None]) -> None:
        """Start again from zero: `delete_data` deletes everything of the user's while no run
        goes (`delete_while_idle`), then the runs this process kept for the banner are forgotten.
        A deletion that fails forgets nothing."""

        def delete_and_forget() -> None:
            delete_data()
            self._runs.clear()

        self.delete_while_idle(delete_and_forget)

    def delete_while_idle[T](self, delete: Callable[[], T]) -> T:
        """Run `delete`, a deletion of the user's data, while no run goes, and return what it
        returns. Held under the lock, so no run starts meanwhile;
        `RunAlreadyActiveError` while a run goes, `ApiRestartingError` while the process is
        about to restart."""
        with self._lock:
            if self._pausing:
                raise ApiRestartingError()
            if self._active is not None:
                raise RunAlreadyActiveError(self._active.run_id)
            return delete()

    def _drop_oldest_finished_runs(self) -> None:
        """Keep at most `max_kept_runs` records; runs in progress are never dropped."""
        excess = len(self._runs) - self._max_kept_runs
        finished = [run_id for run_id, record in self._runs.items() if record.is_finished]
        for run_id in finished[: max(excess, 0)]:
            del self._runs[run_id]

    def is_run_going(self) -> bool:
        """Whether a run of this process goes now."""
        with self._lock:
            return self._active is not None

    def find_run(self, run_id: str) -> RunRecord | None:
        with self._lock:
            return self._runs.get(run_id)

    def runs(self) -> list[RunStatus]:
        """The runs kept in the process, oldest first."""
        with self._lock:
            records = list(self._runs.values())
        return [record.status() for record in records]
