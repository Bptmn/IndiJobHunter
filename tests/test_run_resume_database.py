"""Runs taken up after a restart, on the test database (docs/database.md; skipped without one):
checkpoints in the `langgraph` schema, a run paused or killed taken up, the rows of the runs
going."""

import itertools
import multiprocessing
import os
import signal
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fakes import REALISTIC_KEYWORDS, ScriptedLLM, realistic_llm
from graph_runs import llm_pausing_at_extraction, new_offers_source

from indijobhunter import memory_backends
from indijobhunter.api.run_recovery import PostgresUnfinishedRuns
from indijobhunter.config.postgres_parameter_store import PROFILE_KEY, PostgresParameterStore
from indijobhunter.config.profile import Profile, load_profile
from indijobhunter.memory_backends import (
    checkpointed_runs,
    delete_checkpoints_except,
    hold_run_lock,
)
from indijobhunter.reporting.inbox import PostgresInbox
from indijobhunter.runner import RunOptions, RunPausedError, run_watch_pass_with_parameters
from indijobhunter.sinks.postgres_results import PostgresResultsSink

ROOT = Path(__file__).parent.parent
OFFERS = 8
PARIS = ZoneInfo("Europe/Paris")

pytestmark = pytest.mark.database


@pytest.fixture
def profile() -> Profile:
    return load_profile(ROOT / "profiles" / "example.profile.yaml")


@pytest.fixture
def store(database_url: str, profile: Profile) -> PostgresParameterStore:
    """The parameters in the database, where the API's runs keep memory and checkpoints."""
    parameters = PostgresParameterStore(database_url)
    parameters.save_profile(profile)
    parameters.save_search_keywords(REALISTIC_KEYWORDS)  # the fake source searches by keyword
    return parameters


def _checkpointed_runs(conninfo: str) -> set[str]:
    """The runs with checkpoints, read straight from the table; none before LangGraph created it
    (a fresh database)."""
    with psycopg.connect(conninfo) as connection:
        table = connection.execute("select to_regclass('langgraph.checkpoints')").fetchone()
        if table is None or table[0] is None:
            return set()
        rows = connection.execute("select distinct thread_id from langgraph.checkpoints").fetchall()
    return {row[0] for row in rows}


def _run(
    store: PostgresParameterStore,
    profile: Profile,
    options: RunOptions,
    pause: threading.Event | None = None,
):
    return run_watch_pass_with_parameters(
        store.load_run_parameters(),
        options,
        llm=llm_pausing_at_extraction(profile, pause, at=3),
        sources=[new_offers_source(OFFERS)],
        extra_sinks=[PostgresResultsSink(store.conninfo, "manual")],
        pause_requested=pause,
    )


def test_a_paused_run_is_taken_up_from_its_checkpoints_by_the_next_process(
    store: PostgresParameterStore, profile: Profile
) -> None:
    run_id = str(uuid4())
    started: list[datetime] = []
    pause = threading.Event()
    with pytest.raises(RunPausedError):
        run_watch_pass_with_parameters(
            store.load_run_parameters(),
            RunOptions(run_id=run_id, memory_in_database=True),
            llm=llm_pausing_at_extraction(profile, pause, at=3),
            sources=[new_offers_source(OFFERS)],
            pause_requested=pause,
            on_run_started=lambda _run_id, started_at: started.append(started_at),
        )
    assert run_id in _checkpointed_runs(store.conninfo)

    # The next process: its own connections, the profile's lock free again.
    summary = _run(
        store, profile, RunOptions(run_id=run_id, resume=True, started_at=started[0])
    ).summary
    assert summary.offers_by_status == {"qualified": OFFERS}
    assert summary.started_at == started[0]
    assert run_id not in _checkpointed_runs(store.conninfo)
    with psycopg.connect(store.conninfo) as connection:
        stored = connection.execute("select count(*) from app.offers").fetchone()
    assert stored == (OFFERS,)


def _llm_killing_its_process_at_extraction(profile: Profile, at: int) -> ScriptedLLM:
    """The scripted model, killing its own process at its `at`-th extraction, while other
    extractions are going: SIGKILL, so no `finally` runs and nothing is paused."""
    llm = realistic_llm(profile)
    extract = llm.handlers["extract"]
    extractions = itertools.count(1)  # counted atomically: the branches run in parallel

    def extract_then_die(schema: Any, messages: Any) -> Any:
        if next(extractions) == at:
            os.kill(os.getpid(), signal.SIGKILL)
        return extract(schema, messages)

    llm.handlers["extract"] = extract_then_die
    return llm


def _run_killed_at_extraction(database_url: str, run_id: str) -> None:
    """A run of the API in a process of its own, which dies in the middle of its qualifications,
    as a process manager kills an API that outlasts its stop wait. The process has the
    environment of the test, so its memory and checkpoints go to the test database."""
    profile = load_profile(ROOT / "profiles" / "example.profile.yaml")
    sink = PostgresResultsSink(database_url, "manual")
    # As the API does before a run's graph starts: the offers the run qualifies are written while
    # it goes, and each names its run.
    sink.record_running_run(run_id, datetime.now(UTC))
    run_watch_pass_with_parameters(
        PostgresParameterStore(database_url).load_run_parameters(),
        RunOptions(run_id=run_id, memory_in_database=True),
        llm=_llm_killing_its_process_at_extraction(profile, at=3),
        sources=[new_offers_source(OFFERS)],
        extra_sinks=[sink],
    )


def test_a_run_whose_process_was_killed_is_taken_up_from_the_steps_it_finished(
    store: PostgresParameterStore, profile: Profile
) -> None:
    run_id = str(uuid4())
    # A process of its own, started afresh (not forked from this one and its threads).
    process = multiprocessing.get_context("spawn").Process(
        target=_run_killed_at_extraction, args=(store.conninfo, run_id)
    )
    process.start()
    process.join(60)
    assert process.exitcode == -signal.SIGKILL
    assert run_id in _checkpointed_runs(store.conninfo)  # those of the steps it finished

    # The next process: the steps the killed one finished are neither done nor billed again (the
    # collection, asserted here). The offers whose way had not been saved go it again from their
    # relevance (an offer's way keeps no checkpoints of its own): how many depends on what
    # LangGraph had saved at the kill, so their count is only bounded.
    source, llm = new_offers_source(OFFERS), realistic_llm(profile)
    summary = run_watch_pass_with_parameters(
        store.load_run_parameters(),
        RunOptions(run_id=run_id, resume=True, started_at=datetime.now(UTC)),
        llm=llm,
        sources=[source],
        extra_sinks=[PostgresResultsSink(store.conninfo, "manual")],
    ).summary
    assert source.fetch_calls == []
    steps = Counter(step for step, _ in llm.calls)
    assert set(steps) <= {"relevance", "extract", "score"}
    assert 1 <= steps["relevance"] <= OFFERS and steps["extract"] == steps["relevance"]
    assert summary.offers_by_status == {"qualified": OFFERS}
    assert run_id not in _checkpointed_runs(store.conninfo)


def test_a_day_skipped_while_a_run_goes_does_not_supersede_it(database_url: str) -> None:
    """A manual run goes at the daily run's time: the day is recorded skipped, after the run's
    start. A restart then takes the run up rather than give it up for that row."""
    going = str(uuid4())
    PostgresResultsSink(database_url, "manual").record_running_run(
        going, datetime.now(UTC) - timedelta(minutes=5)
    )
    PostgresResultsSink(database_url, "scheduled").record_skipped_run("skipped: a run goes")

    [run] = PostgresUnfinishedRuns(database_url).list_unfinished_runs()
    assert (run.run_id, run.superseded) == (going, False)


def test_a_run_is_recorded_going_and_listed_until_it_ends(database_url: str) -> None:
    sink = PostgresResultsSink(database_url, "scheduled")
    unfinished = PostgresUnfinishedRuns(database_url)
    older, later = str(uuid4()), str(uuid4())
    started_at = datetime.now(UTC) - timedelta(minutes=5)
    sink.record_running_run(older, started_at)
    sink.record_running_run(later, started_at + timedelta(minutes=1))

    going = unfinished.list_unfinished_runs()
    # In the order they started, the older one superseded by the later one.
    assert [(run.run_id, run.superseded) for run in going] == [(older, True), (later, False)]
    assert going[0].started_at == started_at  # the run's own start
    assert going[0].trigger == "scheduled"
    assert going[0].resumes == 0
    # Going, the day's run is recorded: the scheduler does not start another.
    inbox = PostgresInbox(database_url)
    assert inbox.has_scheduled_run_on(started_at.astimezone(PARIS).date(), "Europe/Paris")

    unfinished.count_resume(later)
    assert [run.resumes for run in unfinished.list_unfinished_runs()] == [0, 1]
    assert inbox.run_started_at(later) is None  # taken up: its trace is no longer one

    sink.record_interrupted_run(older)
    sink.record_stopped_run(later, started_at, 0.0)
    states = {
        run.run_id: (run.state, run.finished_at is not None) for run in inbox.list_run_history()
    }
    assert states == {older: ("interrupted", True), later: ("stopped", True)}
    assert unfinished.list_unfinished_runs() == []


def test_the_checkpoints_of_runs_not_taken_up_are_deleted(
    store: PostgresParameterStore, profile: Profile
) -> None:
    kept, left = str(uuid4()), str(uuid4())
    for run_id in (kept, left):
        pause = threading.Event()
        with pytest.raises(RunPausedError):
            _run(store, profile, RunOptions(run_id=run_id, memory_in_database=True), pause)
    assert {kept, left} == _checkpointed_runs(store.conninfo) == checkpointed_runs()
    assert delete_checkpoints_except([kept]) == [left]
    assert _checkpointed_runs(store.conninfo) == {kept}


def test_a_run_taken_up_waits_for_the_lock_of_the_process_it_comes_from(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(memory_backends, "LOCK_RETRY_SECONDS", 0.05)
    released = threading.Event()

    def hold_then_release() -> None:
        with hold_run_lock(PROFILE_KEY) as held:
            assert held
            released.wait(5)

    holder = threading.Thread(target=hold_then_release)
    holder.start()
    time.sleep(0.2)
    with hold_run_lock(PROFILE_KEY, wait_seconds=0.1) as held:
        assert not held  # still held, past the wait
    threading.Timer(0.2, released.set).start()
    with hold_run_lock(PROFILE_KEY, wait_seconds=5) as held:
        assert held  # taken once the other process let it go
    holder.join()
