"""The runs a restart of the API cut short, taken up when it starts again (docs/api.md,
"Restarts").

Before the process stops, `RunManager.pause_runs_for_restart` pauses the runs going, each at its
next step or branch: their rows in `app.runs` stay `running`, with their checkpoints. A process
that dies without pausing them (killed) leaves the same rows, with the checkpoints of the steps it
finished. When the API starts, before its daily runs are checked,
`RunRecovery.take_up_unfinished_runs`:

1. reads those rows, in the order the runs started;
2. takes each up through the `RunManager`, under its id and trigger, from its checkpoints,
   keeping its start (from its beginning when they no longer fit the code, or its sources,
   keywords or profile changed). Its parameters are read again from the database, as for any
   run: they are never in the checkpoints;
3. records as `interrupted` a run with no checkpoint (it ended without its end being written, or
   its process died before its first checkpoint: there is nothing to take up, and starting it
   again would bill it twice), one already taken up `MAX_RESUMES` times (it keeps ending with its
   process), one a later run was started after (the start before could not read the runs, and
   its user moved on: taking the older one up would stop the later one), and one that
   cannot be taken up;
4. deletes the checkpoints of every run it does not take up.
"""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import psycopg

from indijobhunter.api.run_manager import RunManager, RunRecorder
from indijobhunter.config.errors import ConfigError
from indijobhunter.config.parameter_store import ParameterStore, ProfileNotFoundError
from indijobhunter.runner import RunOptions
from indijobhunter.sinks.base import Sink
from indijobhunter.sinks.postgres_results import RunTrigger

logger = logging.getLogger(__name__)

# The times a run is taken up before the API gives up on it: legitimate restarts each let it go
# further, a run that brings its process down at the same point would be billed again each time.
MAX_RESUMES = 5


@dataclass(frozen=True)
class UnfinishedRun:
    """A run recorded as going when the API starts."""

    run_id: str
    trigger: RunTrigger
    started_at: datetime
    resumes: int
    superseded: bool = False  # a run (not a skipped day) is recorded after it


class UnfinishedRunLog(Protocol):
    """Where the runs are recorded (`PostgresUnfinishedRuns`)."""

    def list_unfinished_runs(self) -> list[UnfinishedRun]: ...

    def count_resume(self, run_id: str) -> None: ...  # a run taken up from its checkpoints


class InterruptedRunRecorder(RunRecorder, Sink, Protocol):
    """The output a run taken up writes to, which also records it interrupted
    (`PostgresResultsSink`)."""

    def record_interrupted_run(self, run_id: str) -> None: ...


class PostgresUnfinishedRuns:
    """The runs still going in `app.runs`."""

    def __init__(self, conninfo: str) -> None:
        self.conninfo = conninfo

    def list_unfinished_runs(self) -> list[UnfinishedRun]:
        with psycopg.connect(self.conninfo) as connection:
            rows = connection.execute(
                """
                select r.run_id, r.trigger, r.started_at, r.resumes,
                  -- A day skipped while the run went (recorded at once) replaces nothing.
                  exists (
                    select 1 from app.runs later
                    where later.started_at > r.started_at and later.state <> 'skipped'
                  )
                from app.runs r
                where r.state = 'running'
                order by r.started_at
                """
            ).fetchall()
        return [
            UnfinishedRun(str(run_id), trigger, started_at, resumes, superseded)
            for run_id, trigger, started_at, resumes, superseded in rows
        ]

    def count_resume(self, run_id: str) -> None:
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                "update app.runs set resumes = resumes + 1 where run_id = %s", (run_id,)
            )


class RunRecovery:
    """Takes up, once, the runs the database says were going (module docstring)."""

    def __init__(
        self,
        unfinished_runs: UnfinishedRunLog,
        runs: RunManager,
        parameters: ParameterStore,
        results_for_run: Callable[[RunTrigger], InterruptedRunRecorder],
        checkpointed_runs: Callable[[], set[str]],
        delete_checkpoints_except: Callable[[Iterable[str]], list[str]],
    ) -> None:
        self._unfinished_runs = unfinished_runs
        self._runs = runs
        self._parameters = parameters
        self._results_for_run = results_for_run
        self._checkpointed_runs = checkpointed_runs
        self._delete_checkpoints_except = delete_checkpoints_except

    def take_up_unfinished_runs(self) -> list[str]:
        """Take up the runs left going; return those taken up. An error is logged, never raised:
        the API starts whatever happens to the runs."""
        try:
            unfinished = self._unfinished_runs.list_unfinished_runs()
            checkpointed = self._checkpointed_runs()
        except Exception:
            logger.exception("the runs left by the last process could not be read")
            return []
        taken_up = []
        for run in unfinished:
            try:
                if self._take_up(run, has_checkpoints=run.run_id in checkpointed):
                    taken_up.append(run.run_id)
            except Exception:
                logger.exception("run %s could not be taken up", run.run_id)
                self._interrupt(run, "it could not be taken up")
        try:
            deleted = self._delete_checkpoints_except(taken_up)
            if deleted:
                logger.info("deleted the checkpoints of %d runs not taken up", len(deleted))
        except Exception:
            logger.exception("the checkpoints of the runs not taken up could not be deleted")
        return taken_up

    def _interrupt(self, run: UnfinishedRun, why: str) -> None:
        """Record `run` interrupted for good; a failure is logged (its row then stays for the next
        start)."""
        try:
            self._results_for_run(run.trigger).record_interrupted_run(run.run_id)
        except Exception:
            logger.exception("run %s could not be recorded interrupted", run.run_id)
            return
        logger.warning("run %s interrupted for good: %s", run.run_id, why)

    def _take_up(self, run: UnfinishedRun, has_checkpoints: bool) -> bool:
        if run.superseded:
            self._interrupt(run, "a later run was started")
            return False
        if not has_checkpoints:
            self._interrupt(run, "nothing to take it up from")
            return False
        if run.resumes >= MAX_RESUMES:
            self._interrupt(run, f"taken up {run.resumes} times already")
            return False
        results = self._results_for_run(run.trigger)
        self._unfinished_runs.count_resume(run.run_id)
        try:
            parameters = self._parameters.load_run_parameters()
        except (ConfigError, ProfileNotFoundError) as refused:
            # Its parameters changed meanwhile: it ends failed, and its user is told why.
            results.record_failed_run(run.run_id, run.started_at, str(refused))
            logger.warning("run %s not taken up: %s", run.run_id, refused)
            return False
        options = RunOptions(
            run_id=run.run_id,
            resume=True,
            started_at=run.started_at,
        )
        self._runs.start_run(parameters, options, extra_sinks=[results])
        return True
