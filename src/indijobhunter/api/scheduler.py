"""The daily run, started by the API process at the time the settings say.

A background thread looks every minute whether the profile exists, read again at each check, so an
onboarding finished while the API runs gets its daily run: once the day's run time, in the user's
time zone (the settings' `time_zone`), has passed and no daily run of that day is recorded, unless
the user switched it off or the day comes before its first (`daily_run_due_from`, so a change of
the settings never starts one at once), it starts one through the `RunManager`, like "run now", so
it shows in the banner. The check against the recorded runs is what catches up after a restart; a
run is tried once per day and process, so a run that fails is not started again every minute. A
run refused before it starts (another run in progress, parameters or settings refused) is recorded
as skipped; one that fails once started is recorded as failed by the `RunManager`.
"""

import logging
from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from indijobhunter.api.periodic_check import PeriodicCheck, now_utc
from indijobhunter.api.run_manager import ApiRestartingError, RunAlreadyActiveError, RunManager
from indijobhunter.config.errors import ConfigError
from indijobhunter.config.parameter_store import ParameterStore
from indijobhunter.runner import RunnerError, RunOptions
from indijobhunter.sinks.base import Sink

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 60.0


class ScheduledRunResults(Sink, Protocol):
    """The output writing a scheduled run's results (`PostgresResultsSink`)."""

    def record_skipped_run(self, reason: str) -> str: ...


class ScheduledRunLog(Protocol):
    """What is recorded of the runs (`PostgresInbox`)."""

    def has_scheduled_run_on(self, day: date, time_zone: str) -> bool: ...


class DailyRunScheduler(PeriodicCheck):
    """Starts the daily run once its time has passed, from its first day, once the profile
    exists."""

    thread_name = "daily-runs"

    def __init__(
        self,
        parameters: ParameterStore,
        results: Callable[[], ScheduledRunResults],
        run_log: ScheduledRunLog,
        runs: RunManager,
        now: Callable[[], datetime] = now_utc,
        check_interval: float = CHECK_INTERVAL_SECONDS,
    ) -> None:
        self._parameters = parameters
        self._results = results
        self._run_log = run_log
        self._runs = runs
        self._now = now
        self._tried: date | None = None  # the last day a daily run was tried
        super().__init__(check_interval)

    def check(self) -> list[str]:
        return self.start_due_runs()

    def start_due_runs(self) -> list[str]:
        """Start the day's run when it is due; return its id, in a list. An error is logged, not
        raised: none stops the thread, and the next check tries again."""
        try:
            run_id = self._start_due_run()
        except Exception:
            logger.exception("could not check the daily run")
            return []
        return [run_id] if run_id is not None else []

    def _start_due_run(self) -> str | None:
        # Read at each check: an onboarding finished while the API runs gets its daily run.
        if not self._parameters.has_profile():
            return None
        settings = self._parameters.load_settings()
        now = self._now().astimezone(ZoneInfo(settings.time_zone_in_force))
        today = now.date()
        if not settings.daily_run_enabled or now.time() < settings.daily_run_time:
            return None
        # Switched on or moved after that day's time: its first day is the next.
        if settings.daily_run_due_from is not None and today < settings.daily_run_due_from:
            return None
        if self._tried == today:
            return None
        # Read before the day is marked tried: a database hiccup here is retried next check.
        already_ran = self._run_log.has_scheduled_run_on(today, settings.time_zone_in_force)
        # Tried once a day from here: a run that fails to start is not retried every minute.
        self._tried = today
        if already_ran:
            return None
        return self._start_run()

    def _start_run(self) -> str | None:
        results = self._results()
        try:
            # Refused parameters or settings are a skipped day too, recorded for the history.
            run_parameters = self._parameters.load_run_parameters()
            status = self._runs.start_run(run_parameters, RunOptions(), extra_sinks=[results])
        except ApiRestartingError:
            # The check outlived the API's stop: the next process starts the day's run.
            return None
        except (RunAlreadyActiveError, RunnerError, ConfigError) as refused:
            reason = f"skipped: {refused}"
            results.record_skipped_run(reason)
            logger.warning("daily run %s", reason)
            return None
        logger.info("daily run %s started", status.run_id)
        return status.run_id
