"""A run paused for a restart and taken up again from its checkpoints (runner.py, graph/build.py):
on fake sources and a scripted model, with LangGraph's in-memory checkpointer standing in for
Postgres's."""

import dataclasses
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import psycopg
import pytest
from fakes import FakeSink, FakeSource, ScriptedLLM, realistic_llm
from graph_runs import llm_pausing_at_extraction, new_offers_source
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langsmith import Client, tracing_context

from indijobhunter.config.parameter_store import FileParameterStore, RunParameters
from indijobhunter.config.profile import Profile
from indijobhunter.domain.items import OfferCandidate, RawItem, RemotePolicy
from indijobhunter.domain.output import QualifiedOffer
from indijobhunter.graph import build
from indijobhunter.graph.build import (
    STATE_VERSION_KEY,
    build_run_config,
    checkpointed_types,
    state_version,
)
from indijobhunter.memory import Memory
from indijobhunter.runner import (
    RunNotResumableError,
    RunOptions,
    RunPausedError,
    run_watch_pass,
    run_watch_pass_with_parameters,
)
from indijobhunter.sources.base import CollectionStopped, FetchResult, SearchRequest

ROOT = Path(__file__).parent.parent
PROFILE = ROOT / "profiles" / "example.profile.yaml"
SETTINGS = ROOT / "settings.example.yaml"
RUN_ID = "019a0000-0000-7000-8000-000000000042"
OFFERS = 12
# The extraction call (one per offer qualified) after which the test asks the run to pause.
PAUSE_AT_EXTRACTION = 5


def _source() -> FakeSource:
    return new_offers_source(OFFERS)


def _pausing_llm(profile: Profile, pause: threading.Event | None) -> ScriptedLLM:
    return llm_pausing_at_extraction(profile, pause, PAUSE_AT_EXTRACTION)


def _run(
    profile: Profile,
    options: RunOptions,
    *,
    store: InMemoryStore,
    checkpointer: InMemorySaver,
    source: FakeSource,
    sink: FakeSink,
    pause: threading.Event | None = None,
    llm: ScriptedLLM | None = None,
) -> Any:
    return run_watch_pass(
        PROFILE,
        SETTINGS,
        options,
        llm=llm or _pausing_llm(profile, pause),
        sources=[source],
        sinks=[sink],
        store=store,
        checkpointer=checkpointer,
        pause_requested=pause,
    )


def _calls(llm: ScriptedLLM, step: str) -> int:
    return sum(1 for called, _ in llm.calls if called == step)


def _parameters_with_keywords(keywords: list[str]) -> RunParameters:
    parameters = FileParameterStore.of_profile_file(PROFILE, SETTINGS).load_run_parameters()
    return dataclasses.replace(parameters, search_keywords=keywords)


def _paused_run(profile: Profile) -> tuple[InMemoryStore, InMemorySaver, datetime]:
    """A run paused in its qualification, its checkpoints kept; returns its memory, its
    checkpoints and its start."""
    store, checkpointer, pause = InMemoryStore(), InMemorySaver(), threading.Event()
    started: list[datetime] = []
    with pytest.raises(RunPausedError):
        run_watch_pass(
            PROFILE,
            SETTINGS,
            RunOptions(run_id=RUN_ID),
            llm=_pausing_llm(profile, pause),
            sources=[_source()],
            sinks=[FakeSink()],
            store=store,
            checkpointer=checkpointer,
            pause_requested=pause,
            on_run_started=lambda _run_id, started_at: started.append(started_at),
        )
    return store, checkpointer, started[0]


class _SourcePausedWhileReading(FakeSource):
    """Free-Work, whose reading meets the run pausing, as a restart's SIGTERM would while it reads
    its site: it ends at its next request."""

    def __init__(self, pause: threading.Event) -> None:
        super().__init__("free_work", supports_keywords=True)  # as `_source()`, which takes it up
        self.pause = pause

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        self.fetch_calls.append(request.since)
        self.pause.set()
        raise CollectionStopped()


def test_a_run_taken_up_keeps_the_days_it_was_started_to_read_back(profile: Profile) -> None:
    """The collection's plan is in the checkpoints: a run started to read a week back, as the
    onboarding's first run is, still reads it once taken up, though the run taken up is given no
    such option (`RunRecovery` does not record it)."""
    store, checkpointer, pause = InMemoryStore(), InMemorySaver(), threading.Event()
    started: list[datetime] = []
    with pytest.raises(RunPausedError):
        run_watch_pass(
            PROFILE,
            SETTINGS,
            RunOptions(run_id=RUN_ID, lookback_days=7),
            llm=realistic_llm(profile),
            sources=[_SourcePausedWhileReading(pause)],
            sinks=[FakeSink()],
            store=store,
            checkpointer=checkpointer,
            pause_requested=pause,
            on_run_started=lambda _run_id, started_at: started.append(started_at),
        )
    source = _source()
    _run(
        profile,
        RunOptions(run_id=RUN_ID, resume=True, started_at=started[0]),
        store=store,
        checkpointer=checkpointer,
        source=source,
        sink=FakeSink(),
        llm=realistic_llm(profile),
    )
    assert source.fetch_calls == [started[0] - timedelta(days=7)]


def test_a_paused_run_commits_nothing_and_keeps_its_checkpoints(profile: Profile) -> None:
    store, checkpointer, _ = _paused_run(profile)
    assert checkpointer.get_tuple(build_run_config(RUN_ID)) is not None
    memory = Memory(store, "example")
    assert memory.get_cursor("free_work") is None
    assert memory.recent_seen(datetime.now(UTC) - timedelta(days=30)) == []


def test_a_run_taken_up_goes_on_from_where_it_paused(profile: Profile) -> None:
    store, checkpointer, started_at = _paused_run(profile)
    source, sink = _source(), FakeSink()
    llm = _pausing_llm(profile, pause=None)
    summary = _run(
        profile,
        RunOptions(run_id=RUN_ID, resume=True, started_at=started_at),
        store=store,
        checkpointer=checkpointer,
        source=source,
        sink=sink,
        llm=llm,
    ).summary
    # Its collection was done before the pause: not again, and not billed.
    assert source.fetch_calls == []
    # The offers whose way ended before the pause are kept; only the others go theirs again, from
    # their relevance (an offer's way keeps no checkpoints of its own).
    redone = _calls(llm, "relevance")
    assert 0 < redone < OFFERS
    assert _calls(llm, "score") == redone
    assert summary.offers_by_status == {"qualified": OFFERS}
    assert (summary.run_id, summary.started_at) == (RUN_ID, started_at)
    assert len(sink.emitted) == 1
    assert len(Memory(store, "example").recent_seen(started_at - timedelta(days=1))) == OFFERS
    assert checkpointer.get_tuple(build_run_config(RUN_ID)) is None  # deleted once it ended


def test_a_run_whose_checkpoints_no_longer_fit_the_code_starts_again(
    profile: Profile, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, checkpointer, started_at = _paused_run(profile)
    saved = checkpointer.get_tuple(build_run_config(RUN_ID))
    assert saved is not None and saved.metadata[STATE_VERSION_KEY] == state_version()
    # The process that takes it up runs code whose state has another shape.
    monkeypatch.setattr(build, "state_version", lambda: "a-newer-shape")
    source = _source()
    llm = _pausing_llm(profile, pause=None)
    summary = _run(
        profile,
        RunOptions(run_id=RUN_ID, resume=True, started_at=started_at),
        store=store,
        checkpointer=checkpointer,
        source=source,
        sink=FakeSink(),
        llm=llm,
    ).summary
    assert len(source.fetch_calls) == 1
    assert _calls(llm, "relevance") == OFFERS
    assert summary.offers_by_status == {"qualified": OFFERS}


def test_a_run_taken_up_without_checkpoints_has_nothing_to_do(profile: Profile) -> None:
    # The process it comes from ended it meanwhile, which deleted them: not run twice.
    source = _source()
    with pytest.raises(RunNotResumableError):
        _run(
            profile,
            RunOptions(run_id=RUN_ID, resume=True, started_at=datetime.now(UTC)),
            store=InMemoryStore(),
            checkpointer=InMemorySaver(),
            source=source,
            sink=FakeSink(),
        )
    assert source.fetch_calls == []


def test_a_run_whose_sources_changed_meanwhile_starts_again(profile: Profile) -> None:
    store, checkpointer, started_at = _paused_run(profile)
    other = new_offers_source(OFFERS)
    other.name = "other_source"  # the settings now read another site
    summary = run_watch_pass(
        PROFILE,
        SETTINGS,
        RunOptions(run_id=RUN_ID, resume=True, started_at=started_at),
        llm=_pausing_llm(profile, None),
        sources=[_source(), other],
        sinks=[FakeSink()],
        store=store,
        checkpointer=checkpointer,
    ).summary
    assert set(summary.items_by_source) == {"free_work", "other_source"}


def test_a_run_whose_keywords_changed_meanwhile_starts_again(profile: Profile) -> None:
    store, checkpointer, started_at = _paused_run(profile)
    source = _source()
    llm = _pausing_llm(profile, None)
    run_watch_pass_with_parameters(
        _parameters_with_keywords(["intelligence artificielle", "MLOps"]),  # saved meanwhile
        RunOptions(run_id=RUN_ID, resume=True, started_at=started_at),
        llm=llm,
        sources=[source],
        sinks=[FakeSink()],
        store=store,
        checkpointer=checkpointer,
    )
    assert len(source.fetch_calls) == 1
    assert _calls(llm, "relevance") == OFFERS


def test_a_run_whose_profile_changed_meanwhile_starts_again(profile: Profile) -> None:
    """A run taken up under another profile judges every offer again under it: its checkpoints
    would commit the former profile's verdicts as the new one's, and mark every source as having
    read its window with it."""
    store, checkpointer, started_at = _paused_run(profile)
    source = _source()
    llm = _pausing_llm(profile, None)
    parameters = FileParameterStore.of_profile_file(PROFILE, SETTINGS).load_run_parameters()
    changed = parameters.profile.model_copy(update={"min_daily_rate": 300.0})  # saved meanwhile
    run_watch_pass_with_parameters(
        dataclasses.replace(parameters, profile=changed),
        RunOptions(run_id=RUN_ID, resume=True, started_at=started_at),
        llm=llm,
        sources=[source],
        sinks=[FakeSink()],
        store=store,
        checkpointer=checkpointer,
    )
    assert len(source.fetch_calls) == 1
    assert _calls(llm, "relevance") == OFFERS


def test_a_database_error_reading_the_checkpoints_is_no_unreadable_checkpoint(
    profile: Profile,
) -> None:
    # A broken connection fails the run like any database error; it never starts the run again
    # from its beginning, as a checkpoint the code cannot read does.
    store, _, started_at = _paused_run(profile)

    class Unreachable(InMemorySaver):
        def get_tuple(self, config: Any) -> Any:
            raise psycopg.OperationalError("the connection to the pooler was lost")

    unreachable = Unreachable()
    source = _source()
    with pytest.raises(psycopg.OperationalError):
        _run(
            profile,
            RunOptions(run_id=RUN_ID, resume=True, started_at=started_at),
            store=store,
            checkpointer=unreachable,
            source=source,
            sink=FakeSink(),
        )
    assert source.fetch_calls == []


def test_a_run_ended_by_its_process_while_pausing_is_still_paused(profile: Profile) -> None:
    """Past the pause's wait, the process ends under the run: Python then refuses LangGraph's
    next task. The run keeps its checkpoints, to be taken up."""
    llm = realistic_llm(profile)
    score = llm.handlers["score"]
    pause = threading.Event()
    scored: list[int] = []

    def score_then_end_with_the_process(schema: Any, messages: Any) -> Any:
        scored.append(1)
        if len(scored) == 3:
            pause.set()
            raise RuntimeError("cannot schedule new futures after interpreter shutdown")
        return score(schema, messages)

    llm.handlers["score"] = score_then_end_with_the_process
    checkpointer = InMemorySaver()
    with pytest.raises(RunPausedError):
        _run(
            profile,
            RunOptions(run_id=RUN_ID),
            store=InMemoryStore(),
            checkpointer=checkpointer,
            source=_source(),
            sink=FakeSink(),
            pause=pause,
            llm=llm,
        )
    assert checkpointer.get_tuple(build_run_config(RUN_ID)) is not None


def test_a_run_that_ends_deletes_its_checkpoints(profile: Profile) -> None:
    checkpointer = InMemorySaver()
    _run(
        profile,
        RunOptions(run_id=RUN_ID),
        store=InMemoryStore(),
        checkpointer=checkpointer,
        source=_source(),
        sink=FakeSink(),
    )
    assert checkpointer.get_tuple(build_run_config(RUN_ID)) is None


def test_a_run_taken_up_keeps_its_id_and_its_start() -> None:
    with pytest.raises(ValueError, match="keeps its id and its start"):
        RunOptions(resume=True, run_id=RUN_ID)
    with pytest.raises(ValueError, match="keeps its id and its start"):
        RunOptions(resume=True, started_at=datetime.now(UTC))


def test_checkpoints_rebuild_the_projects_models_only() -> None:
    types = checkpointed_types()
    assert {RawItem, OfferCandidate, QualifiedOffer, RemotePolicy} <= types
    assert all(t.__module__.startswith("indijobhunter.") for t in types)


def test_the_shape_of_the_checkpoints_has_one_fingerprint() -> None:
    assert state_version() == state_version()
    assert len(state_version()) == 16


def test_a_paused_run_closes_its_trace_and_goes_on_in_another(profile: Profile) -> None:
    client = MagicMock(spec=Client)
    with tracing_context(enabled=True, client=client):
        store, checkpointer, started_at = _paused_run(profile)
        _run(
            profile,
            RunOptions(run_id=RUN_ID, resume=True, started_at=started_at),
            store=store,
            checkpointer=checkpointer,
            source=_source(),
            sink=FakeSink(),
        )
    roots = [
        call.kwargs
        for call in client.method_calls
        if call[0] == "create_run" and call.kwargs.get("name") == "indijobhunter.run"
    ]
    first, resumed = roots
    assert str(first["id"]) == RUN_ID
    assert str(resumed["id"]) != RUN_ID  # LangSmith starts a trace at its first write
    assert resumed["extra"]["metadata"]["run_id"] == RUN_ID
    assert resumed["extra"]["metadata"]["resumed"] is True
    ends = [call.kwargs for call in client.method_calls if call[0] == "update_run"]
    first_end = next(end for end in ends if str(end["run_id"]) == RUN_ID)
    assert "RunPausedError" in first_end["error"]
