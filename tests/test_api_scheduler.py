"""The daily run: started once a day at the time the settings say, caught up after a
restart, recorded as skipped when another run is in progress, and started with the API process."""

import shutil
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml
from api_services import api_services
from fastapi.testclient import TestClient

from indijobhunter.api import create_app
from indijobhunter.api.run_manager import ApiRestartingError, RunAlreadyActiveError
from indijobhunter.api.scheduler import DailyRunScheduler
from indijobhunter.config.parameter_store import FileParameterStore
from indijobhunter.config.settings import default_settings, overrides_of, settings_with_changes
from indijobhunter.runner import RunnerError
from indijobhunter.sources.base import option_defaults

ROOT = Path(__file__).parent.parent
PARIS = ZoneInfo("Europe/Paris")
# When the store's settings are changed unless a test says: before every test's clock, so a daily
# run switched on then is due from that day.
BEFORE_THE_TESTS = datetime(2026, 10, 1, 0, 0, tzinfo=PARIS)


def _store(folder: Path) -> FileParameterStore:
    profiles_dir = folder / "profiles"
    profiles_dir.mkdir(parents=True)
    shutil.copy(ROOT / "profiles" / "example.profile.yaml", profiles_dir / "me.profile.yaml")
    settings = yaml.safe_load((ROOT / "settings.example.yaml").read_text("utf-8"))
    settings_path = folder / "settings.yaml"
    settings_path.write_text(yaml.safe_dump(settings, allow_unicode=True), "utf-8")
    store = FileParameterStore(profiles_dir / "me.profile.yaml", settings_path)
    # Off until switched on; the time zone, the browser's once the interface saved it.
    _change_settings(store, daily_run_enabled=True, time_zone="Europe/Paris")
    return store


def _change_settings(
    store: FileParameterStore, now: datetime = BEFORE_THE_TESTS, **changes: Any
) -> None:
    """As `FileParameterStore.change_settings` does, at the test's `now` rather than the machine's,
    which draws the daily run's first day."""
    settings = settings_with_changes(store.load_settings(), changes, store.settings_path, now=now)
    overrides = overrides_of(settings, option_defaults())
    store.settings_path.write_text(yaml.safe_dump(overrides, allow_unicode=True), "utf-8")


class FakeRuns:
    """The run manager's `start_run`: records each run, or refuses with `refusal`."""

    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []
        self.refusal: Exception | None = None

    def start_run(self, parameters, options, extra_sinks=None):
        if self.refusal is not None:
            raise self.refusal
        run_id = f"run-{len(self.started) + 1}"
        self.started.append({"parameters": parameters, "options": options, "sinks": extra_sinks})
        return SimpleNamespace(run_id=run_id, state="running")


class FakeResults:
    name = "postgres_results"

    def __init__(self) -> None:
        self.skipped: list[str] = []

    def emit(self, events, summary) -> None:
        pass

    def emit_offer(self, event) -> None:
        pass

    def record_skipped_run(self, reason: str) -> str:
        self.skipped.append(reason)
        return "skipped-run"


class FakeRunLog:
    def __init__(self) -> None:
        self.recorded: set[date] = set()
        self.time_zones: list[str] = []

    def has_scheduled_run_on(self, day: date, time_zone: str) -> bool:
        self.time_zones.append(time_zone)
        return day in self.recorded


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def store(tmp_path: Path) -> FileParameterStore:
    return _store(tmp_path)


@pytest.fixture
def runs() -> FakeRuns:
    return FakeRuns()


@pytest.fixture
def results() -> FakeResults:
    return FakeResults()


@pytest.fixture
def run_log() -> FakeRunLog:
    return FakeRunLog()


@pytest.fixture
def clock() -> Clock:
    return Clock(datetime(2026, 10, 26, 6, 59, tzinfo=PARIS))


def _scheduler(store, runs, results, run_log, clock) -> DailyRunScheduler:
    return DailyRunScheduler(
        parameters=store, results=lambda: results, run_log=run_log, runs=runs, now=clock
    )


def test_the_daily_run_starts_once_its_time_has_passed_then_once_a_day(
    store, runs, results, run_log, clock
) -> None:
    scheduler = _scheduler(store, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []  # 06:59, the default time is 07:00

    clock.now += timedelta(minutes=1)
    assert scheduler.start_due_runs() == ["run-1"]
    started = runs.started[0]
    assert started["parameters"].profile_key == "me"
    assert not started["options"].dry_run and started["options"].limit is None
    assert started["sinks"] == [results]  # its results are written as a scheduled run

    clock.now += timedelta(hours=3)
    assert scheduler.start_due_runs() == []
    clock.now += timedelta(days=1)
    assert scheduler.start_due_runs() == ["run-2"]


def test_the_day_and_its_time_are_the_user_s_time_zone(store, runs, results, run_log) -> None:
    _change_settings(store, time_zone="America/New_York")
    # 07:00 in Paris is 01:00 in New York: not yet.
    clock = Clock(datetime(2026, 10, 26, 7, 0, tzinfo=PARIS))
    scheduler = _scheduler(store, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []
    clock.now = datetime(2026, 10, 26, 7, 0, tzinfo=ZoneInfo("America/New_York"))
    assert scheduler.start_due_runs() == ["run-1"]
    assert run_log.time_zones == ["America/New_York"]  # the recorded runs, by its days too


def test_utc_until_the_time_zone_is_saved(store, runs, results, run_log) -> None:
    _change_settings(store, time_zone=None)
    clock = Clock(datetime(2026, 10, 26, 6, 59, tzinfo=ZoneInfo("UTC")))
    scheduler = _scheduler(store, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []
    clock.now += timedelta(minutes=1)
    assert scheduler.start_due_runs() == ["run-1"]


def test_the_time_comes_from_the_settings(store, runs, results, run_log, clock) -> None:
    _change_settings(store, daily_run_time=time(18, 30))
    scheduler = _scheduler(store, runs, results, run_log, clock)
    clock.now = clock.now.replace(hour=18, minute=29)
    assert scheduler.start_due_runs() == []
    clock.now = clock.now.replace(minute=30)
    assert scheduler.start_due_runs() == ["run-1"]


def test_a_daily_run_never_switched_on_never_starts(store, runs, results, run_log, clock) -> None:
    _change_settings(store, daily_run_enabled=default_settings().daily_run_enabled, time_zone=None)
    assert yaml.safe_load(store.settings_path.read_text("utf-8")) == {}  # the defaults alone
    scheduler = _scheduler(store, runs, results, run_log, clock)
    clock.now = clock.now.replace(hour=10)
    assert scheduler.start_due_runs() == []


def test_a_daily_run_switched_off_is_not_started(store, runs, results, run_log, clock) -> None:
    _change_settings(store, daily_run_enabled=False)
    scheduler = _scheduler(store, runs, results, run_log, clock)
    clock.now = clock.now.replace(hour=10)
    assert scheduler.start_due_runs() == []
    assert results.skipped == []  # not a skipped run: there is no daily run at all

    # Switched on again after the day's time, its first run is the next day's, never one at once.
    _change_settings(store, now=clock.now, daily_run_enabled=True)
    assert scheduler.start_due_runs() == []
    clock.now = clock.now.replace(hour=23, minute=59)
    assert scheduler.start_due_runs() == []
    clock.now = clock.now + timedelta(days=1, minutes=-1)  # the next day, 23:58
    clock.now = clock.now.replace(hour=7, minute=0)
    assert scheduler.start_due_runs() == ["run-1"]


def test_a_daily_run_switched_on_before_its_time_runs_that_day(
    store, runs, results, run_log, clock
) -> None:
    _change_settings(store, daily_run_enabled=False)
    clock.now = clock.now.replace(hour=6, minute=30)
    _change_settings(store, now=clock.now, daily_run_enabled=True)
    scheduler = _scheduler(store, runs, results, run_log, clock)
    clock.now = clock.now.replace(hour=7, minute=0)
    assert scheduler.start_due_runs() == ["run-1"]


def test_a_daily_run_stored_with_no_first_day_runs_any_day(
    store, runs, results, run_log, clock
) -> None:
    # As every row with the daily run on was stored before the first day existed.
    settings = yaml.safe_load(store.settings_path.read_text("utf-8"))
    del settings["daily_run_due_from"]
    store.settings_path.write_text(yaml.safe_dump(settings, allow_unicode=True), "utf-8")
    assert store.load_settings().daily_run_due_from is None
    scheduler = _scheduler(store, runs, results, run_log, clock)
    clock.now = clock.now.replace(hour=7, minute=0)
    assert scheduler.start_due_runs() == ["run-1"]


def test_a_restart_the_day_the_daily_run_is_switched_on_late_catches_nothing_up(
    store, runs, results, run_log, clock
) -> None:
    _change_settings(store, daily_run_enabled=False)
    clock.now = clock.now.replace(hour=10)
    _change_settings(store, now=clock.now, daily_run_enabled=True)
    # A new process, as after a redeployment: nothing of the first one's memory.
    after_restart = _scheduler(store, runs, results, run_log, clock)
    assert after_restart.start_due_runs() == []
    assert results.skipped == []


def test_a_time_moved_before_now_waits_for_the_next_day(
    store, runs, results, run_log, clock
) -> None:
    # On, at 07:00, since before the day: at 10:00 its time moves to 09:00, already passed.
    clock.now = clock.now.replace(hour=10, minute=0)
    _change_settings(store, now=clock.now, daily_run_time=time(9, 0))
    scheduler = _scheduler(store, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []
    clock.now = (clock.now + timedelta(days=1)).replace(hour=9, minute=0)
    assert scheduler.start_due_runs() == ["run-1"]


def test_a_restart_after_the_run_time_catches_up_only_a_missing_run(
    store, runs, results, run_log, clock
) -> None:
    clock.now = clock.now.replace(hour=10)
    run_log.recorded.add(clock.now.date())
    assert _scheduler(store, runs, results, run_log, clock).start_due_runs() == []

    run_log.recorded.clear()  # the process stopped before the day's run
    assert _scheduler(store, runs, results, run_log, clock).start_due_runs() == ["run-1"]


@pytest.mark.parametrize(
    "refusal",
    [
        RunAlreadyActiveError("run-0"),
        RunnerError("a run is already in progress for this profile in another process"),
    ],
)
def test_a_run_refused_because_another_is_in_progress_is_recorded_as_skipped(
    store, runs, results, run_log, clock, refusal
) -> None:
    clock.now = clock.now.replace(hour=7)
    runs.refusal = refusal
    scheduler = _scheduler(store, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []
    assert len(results.skipped) == 1
    assert results.skipped[0].startswith("skipped: ")
    assert scheduler.start_due_runs() == []  # tried once a day
    assert len(results.skipped) == 1


def test_a_run_refused_because_the_api_is_restarting_is_not_recorded(
    store, runs, results, run_log, clock
) -> None:
    # The check outlived the API's stop: the next process starts the day's run.
    clock.now = clock.now.replace(hour=7)
    runs.refusal = ApiRestartingError()
    assert _scheduler(store, runs, results, run_log, clock).start_due_runs() == []
    assert results.skipped == []


def test_a_run_whose_parameters_are_refused_is_recorded_as_skipped(
    store, runs, results, run_log, clock
) -> None:
    clock.now = clock.now.replace(hour=7)
    keywords = store.profile_path.with_name("me.keywords.yaml")
    keywords.write_text("search_keywords: [a, a]\nunknown: 1\n", "utf-8")
    scheduler = _scheduler(store, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []
    assert runs.started == []
    assert len(results.skipped) == 1
    assert results.skipped[0].startswith("skipped: ")


def test_the_profile_is_looked_for_at_each_check(store, runs, results, run_log, clock) -> None:
    """An onboarding finished while the API runs gets its daily run, with no restart."""
    clock.now = clock.now.replace(hour=7)
    profile = store.profile_path.read_text("utf-8")
    store.profile_path.unlink()
    scheduler = _scheduler(store, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []
    assert results.skipped == []
    store.profile_path.write_text(profile, "utf-8")  # the onboarding done
    assert scheduler.start_due_runs() == ["run-1"]


def test_a_check_that_fails_starts_no_run_and_stops_nothing(
    store, runs, results, run_log, clock
) -> None:
    clock.now = clock.now.replace(hour=7)

    class Unreadable(FileParameterStore):
        def has_profile(self) -> bool:
            raise ConnectionError("the database is restarting")

    unreadable = Unreadable(store.profile_path, store.settings_path)
    scheduler = _scheduler(unreadable, runs, results, run_log, clock)
    assert scheduler.start_due_runs() == []
    assert runs.started == []
    # The next check reads it again.
    assert _scheduler(store, runs, results, run_log, clock).start_due_runs() == ["run-1"]


def test_the_api_starts_the_scheduler_and_stops_it(store, runs, results, run_log, clock) -> None:
    clock.now = clock.now.replace(hour=7)
    scheduler = _scheduler(store, runs, results, run_log, clock)
    services = api_services(store, scheduler=scheduler)
    with TestClient(create_app(services)):
        scheduler._thread.join(timeout=0.2)  # the first check runs at once
        assert len(runs.started) == 1
    assert not scheduler._thread.is_alive()
