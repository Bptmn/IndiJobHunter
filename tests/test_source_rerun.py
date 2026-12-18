"""A run of a run's failed sources again: its totals added to that run's summary, the run graph
completing that run under its id, and the run options it takes."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeSink, FakeSource
from graph_runs import (
    AGENTS_SLUG,
    PROFILE_KEY,
    STARTED_AT,
    emitted_events,
    fw_item,
    other_item,
    run,
    run_context,
    run_summary,
)
from langgraph.store.memory import InMemoryStore

from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings, load_settings
from indijobhunter.domain.output import KeywordYield, RunSummary, TriageLearning
from indijobhunter.graph.build import compile_run_graph
from indijobhunter.memory import Memory
from indijobhunter.runner import RunOptions
from indijobhunter.sources.base import SourceError, SourceErrorKind

START = datetime(2026, 12, 18, 7, 0, tzinfo=UTC)
ROOT = Path(__file__).parent.parent


@pytest.fixture
def settings() -> Settings:
    return load_settings(ROOT / "settings.example.yaml")


def summary(**fields: object) -> RunSummary:
    values: dict[str, object] = {
        "run_id": "019b0000-0000-7000-8000-000000000001",
        "profile_key": "me",
        "started_at": START,
        "finished_at": START + timedelta(minutes=10),
        "dry_run": False,
        "items_by_source": {},
        "qualified_by_source": {},
        "search_keywords": [],
        "keywords_by_source": {},
        "offers_by_status": {},
        "merged_count": 0,
        "already_seen_count": 0,
        "stopped_by_step": {},
        "failed_sources": [],
        "cost_by_step": {},
        "total_cost_usd": 0.0,
        "triage_learning": TriageLearning(outcome="reused", decisions=12, patterns=4),
    }
    return RunSummary.model_validate(values | fields)


def test_a_rerun_adds_its_totals_to_the_run_it_completes() -> None:
    first = summary(
        items_by_source={"free_work": 40, "upwork": 0, "linkedin": 0},
        qualified_by_source={"free_work": 3, "upwork": 0, "linkedin": 0},
        search_keywords=["agents IA"],
        keywords_by_source={"free_work": {"agents IA": KeywordYield(found=40, qualified=3)}},
        offers_by_status={"qualified": 3, "excluded": 20},
        average_score=80.0,
        merged_count=2,
        already_seen_count=15,
        stopped_by_step={"pre_filter_offers": {"title": 12}, "rate_relevance": {"relevance": 8}},
        failed_sources=["linkedin", "upwork"],
        cost_by_step={"relevance": 0.02, "score": 0.03},
        total_cost_usd=0.05,
        step_seconds={"collect_offers": 300},
        lookback_days=7,
    )
    rerun = summary(
        started_at=START + timedelta(hours=2),
        finished_at=START + timedelta(hours=2, minutes=3),
        items_by_source={"upwork": 10},
        qualified_by_source={"upwork": 1},
        search_keywords=["agents IA", "RAG"],
        keywords_by_source={"upwork": {"agents IA": KeywordYield(found=10, qualified=1)}},
        offers_by_status={"qualified": 1, "excluded": 4},
        average_score=60.0,
        merged_count=1,
        already_seen_count=4,
        stopped_by_step={"pre_filter_offers": {"title": 2}, "qualify_offer": {"score": 2}},
        cost_by_step={"relevance": 0.01, "triage_summary": 0.004},
        total_cost_usd=0.014,
        step_seconds={"collect_offers": 20},
        triage_learning=TriageLearning(outcome="learned", decisions=13, patterns=5),
    )

    merged = first.with_rerun(rerun)

    assert merged.items_by_source == {"free_work": 40, "upwork": 10, "linkedin": 0}
    assert merged.qualified_by_source == {"free_work": 3, "upwork": 1, "linkedin": 0}
    assert merged.offers_by_status == {"qualified": 4, "excluded": 24}
    assert merged.average_score == 75.0  # weighed by the offers each qualified
    assert (merged.merged_count, merged.already_seen_count) == (3, 19)
    assert merged.stopped_by_step == {
        "pre_filter_offers": {"title": 14},
        "qualify_offer": {"score": 2},
        "rate_relevance": {"relevance": 8},
    }
    assert merged.search_keywords == ["agents IA", "RAG"]
    assert merged.keywords_by_source.keys() == {"free_work", "upwork"}
    # LinkedIn was not read again: it stays failed; Upwork read, it is failed no more.
    assert merged.failed_sources == ["linkedin"]
    assert merged.cost_by_step == pytest.approx(
        {"relevance": 0.03, "score": 0.03, "triage_summary": 0.004}
    )
    assert merged.total_cost_usd == pytest.approx(0.064)
    # The run's own time stays its own, and so does what it learned from the triage.
    assert (merged.run_id, merged.started_at, merged.finished_at) == (
        first.run_id,
        first.started_at,
        first.finished_at,
    )
    assert merged.step_seconds == {"collect_offers": 300}
    assert merged.triage_learning == first.triage_learning
    assert merged.lookback_days == 7
    (entry,) = merged.reruns
    assert entry.sources == ["upwork"]
    assert (entry.started_at, entry.finished_at) == (rerun.started_at, rerun.finished_at)
    assert (entry.outcome, entry.failed_sources) == ("completed", [])
    assert (entry.new_offers, entry.qualified, entry.cost_usd) == (5, 1, 0.014)


def test_a_source_that_fails_again_stays_failed_and_reruns_add_up() -> None:
    first = summary(items_by_source={"upwork": 0}, failed_sources=["upwork"])
    again = summary(items_by_source={"upwork": 0}, failed_sources=["upwork"], total_cost_usd=0.0)
    twice = first.with_rerun(again).with_rerun(again)
    assert twice.failed_sources == ["upwork"]
    assert [entry.failed_sources for entry in twice.reruns] == [["upwork"], ["upwork"]]
    assert twice.average_score is None


def test_a_rerun_that_did_not_complete_adds_only_what_it_spent() -> None:
    first = summary(failed_sources=["upwork"], total_cost_usd=0.05)
    at = START + timedelta(hours=1)
    stopped = first.with_rerun_ended(["upwork"], at, at, "stopped", 0.01)
    failed = stopped.with_rerun_ended(["upwork"], at, at, "failed", None)
    assert failed.total_cost_usd == pytest.approx(0.06)
    assert failed.failed_sources == ["upwork"]
    assert [(e.outcome, e.cost_usd) for e in failed.reruns] == [("stopped", 0.01), ("failed", None)]


def test_a_summary_stored_before_reruns_reads_with_none() -> None:
    stored = summary().model_dump(mode="json")
    del stored["reruns"], stored["lookback_days"]
    read = RunSummary.model_validate(stored)
    assert (read.reruns, read.lookback_days) == ([], 1)


def test_a_rerun_completes_the_run_under_its_id(profile: Profile, settings: Settings) -> None:
    """A run whose second source failed, then a run of that source alone again: the outputs get
    the first run completed, the source's cursor moves on, and the copy it lists of an offer the
    first run kept is merged into it, as memory knows it."""
    store = InMemoryStore()
    graph = compile_run_graph(store)
    copy_url = f"https://www.free-work.com/fr/tech-it/job-mission/ingenieur-ia/{AGENTS_SLUG}"
    free_work = FakeSource(
        "free_work", [fw_item("101", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, 30)]
    )
    down = FakeSource("other_source", error=SourceError(SourceErrorKind.ACCESS_DENIED, "refused"))
    first = run_context(
        profile, settings, {"free_work": free_work, "other_source": down}, lookback_days=2
    )
    run(graph, first)
    first_summary = run_summary(emitted_events(first))
    assert first_summary.failed_sources == ["other_source"]
    assert first_summary.lookback_days == first.lookback_days

    cursor = STARTED_AT - timedelta(hours=2)
    back = FakeSource(
        "other_source",
        [
            other_item("o1", "Ingénieur IA Agents", "ACME", hours_ago=10, url=copy_url),
            other_item("o2", "Développeur Python RAG", "Globex", hours_ago=9),
        ],
        cursor=cursor,
    )
    sink = FakeSink()
    rerun = replace(
        first,
        sources={"other_source": back},
        sinks=[sink],
        rerun_of=first_summary,
        started_at=STARTED_AT + timedelta(hours=1),
    )
    run(graph, rerun)
    events = emitted_events(rerun)
    completed = run_summary(events)

    assert {event.run_id for event in events} == {first.run_id}
    assert completed.run_id == first.run_id
    assert completed.failed_sources == []
    assert completed.items_by_source == {"free_work": 1, "other_source": 2}
    assert completed.merged_count == first_summary.merged_count + 1  # o1, a copy of 101
    (entry,) = completed.reruns
    assert entry.new_offers == 1  # o2: o1 was merged
    assert (
        sum(completed.offers_by_status.values()) == sum(first_summary.offers_by_status.values()) + 1
    )
    assert entry.sources == ["other_source"]
    assert entry.outcome == "completed"
    assert entry.started_at == STARTED_AT + timedelta(hours=1)
    assert Memory(store, PROFILE_KEY).get_cursor("other_source") == cursor
    # With nothing read yet, the source reads the window the run would have read, counted from
    # the run's start, not the rerun's.
    assert back.fetch_calls == [STARTED_AT - timedelta(days=2)]


def test_a_rerun_takes_the_run_s_id_and_how_far_back_it_read() -> None:
    first = summary(failed_sources=["upwork"], lookback_days=5)
    options = RunOptions(only_sources=["upwork"], rerun_of=first)
    assert (options.run_id, options.lookback_days) == (first.run_id, 5)
    for refused in (
        {"only_sources": None},
        {"only_sources": ["upwork"], "dry_run": True},
        {"only_sources": ["upwork"], "limit": 3},
        {"only_sources": ["upwork"], "run_id": "019b0000-0000-7000-8000-000000000009"},
    ):
        with pytest.raises(ValueError):
            RunOptions(rerun_of=first, **refused)  # type: ignore[arg-type]
