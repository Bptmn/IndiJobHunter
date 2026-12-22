"""Runs on the test database (docs/database.md; skipped without one): LangGraph's memory in the
`langgraph` schema, the lock that keeps two processes from running the profile at once, and the
results written to `app.runs` and `app.offers` by the results output.
"""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fakes import FakeSource, realistic_llm
from langgraph.store.memory import InMemoryStore
from langsmith import uuid7

from indijobhunter.analysis.application_draft import DraftAnswer
from indijobhunter.config.postgres_parameter_store import PROFILE_KEY, PostgresParameterStore
from indijobhunter.config.profile import Profile, load_profile
from indijobhunter.domain.items import RawItem, RemotePolicy, SourceFacts
from indijobhunter.domain.output import (
    Event,
    OfferEvent,
    OfferMergedEvent,
    QualifiedOffer,
    RunResult,
    RunSummary,
)
from indijobhunter.graph.state import RunStoppedError
from indijobhunter.memory_backends import hold_run_lock
from indijobhunter.reporting.inbox import InboxFilters, PostgresInbox
from indijobhunter.runner import RunnerError, RunOptions, run_watch_pass_with_parameters
from indijobhunter.sinks.postgres_results import PostgresResultsSink
from indijobhunter.sources.base import SourceError, SourceErrorKind

ROOT = Path(__file__).parent.parent
PARIS = ZoneInfo("Europe/Paris")

pytestmark = pytest.mark.database


@pytest.fixture
def profile() -> Profile:
    # The title word the fake source's internship is excluded by, set here rather than read from
    # the example profile, whose title words may change.
    example = load_profile(ROOT / "profiles" / "example.profile.yaml")
    return example.model_copy(update={"title_exclusions": ["Stage"]})


@pytest.fixture
def store(database_url: str, profile: Profile) -> PostgresParameterStore:
    """The parameters in the database, on the default settings."""
    parameters = PostgresParameterStore(database_url)
    parameters.save_profile(profile)
    return parameters


def _source() -> FakeSource:
    return FakeSource(
        "free_work",
        [
            RawItem(
                source="free_work",
                native_id="101",
                url="https://www.free-work.com/fr/tech-it/jobs/101",
                published_at=datetime.now(UTC),
                title="Ingénieur IA Agents",
                text="Ingénieur IA Agents. Mission longue.",
                facts=SourceFacts(
                    remote_policy=RemotePolicy.FULL_REMOTE, company="ACME", skills=["Python"]
                ),
            ),
            # Excluded by the profile's title exclusions: counted, never written to app.offers.
            RawItem(
                source="free_work",
                native_id="102",
                url="https://www.free-work.com/fr/tech-it/jobs/102",
                published_at=datetime.now(UTC),
                title="Stage Ingénieur IA",
                text="Stage Ingénieur IA. Six mois.",
                facts=SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, company="Beta"),
            ),
        ],
    )


def _run(store: PostgresParameterStore, profile: Profile, **options: Any) -> RunResult:
    return run_watch_pass_with_parameters(
        store.load_run_parameters(),
        RunOptions(memory_in_database=True, **options),
        llm=realistic_llm(profile),
        sources=[_source()],
        extra_sinks=[PostgresResultsSink(store.conninfo, "manual")],
    )


def _rows(conninfo: str, query: str, *params: object) -> list[tuple[Any, ...]]:
    with psycopg.connect(conninfo) as connection:
        return connection.execute(query, params or None).fetchall()


def test_a_run_keeps_its_memory_and_writes_its_results_in_the_database(
    store: PostgresParameterStore, profile: Profile
) -> None:
    database = store.conninfo
    first = _run(store, profile)
    assert first.summary.offers_by_status == {"qualified": 1, "excluded": 1}
    runs = _rows(database, "select run_id, trigger, state from app.runs")
    assert runs == [(UUID(first.summary.run_id), "manual", "completed")]
    offers = _rows(database, "select score, first_run_id from app.offers")
    assert offers == [(100, UUID(first.summary.run_id))]

    # The memory is in the database, under the profile's key, whatever the settings say: the
    # second run knows the offer and finds nothing new.
    assert _rows(database, "select 1 from langgraph.store where prefix like %s", f"{PROFILE_KEY}.%")
    second = _run(store, profile)
    assert second.summary.offers_by_status == {}
    assert len(_rows(database, "select 1 from app.runs")) == 2
    assert len(_rows(database, "select 1 from app.offers")) == 1


def test_a_dry_run_is_recorded_without_its_offers(
    store: PostgresParameterStore, profile: Profile
) -> None:
    _run(store, profile, dry_run=True)
    assert len(_rows(store.conninfo, "select 1 from app.runs")) == 1
    assert _rows(store.conninfo, "select 1 from app.offers") == []


def test_writing_the_same_events_twice_changes_nothing_and_merges_add_their_source(
    store: PostgresParameterStore, profile: Profile
) -> None:
    result = _run(store, profile)
    sink = PostgresResultsSink(store.conninfo, "manual")
    [offer] = [o for o in result.offers if o.status == "qualified"]
    merge = OfferMergedEvent(
        type="offer_merged",
        run_id=result.summary.run_id,
        profile_key=PROFILE_KEY,
        emitted_at=datetime.now(UTC),
        offer_id=offer.offer_id,
        merged_candidate_id="linkedin:9",
        source="linkedin",
        url="https://www.linkedin.com/jobs/view/9",
        rule="fuzzy",
        similarity=95.0,
        found_signed_in=True,
    )
    sink.emit([merge], result.summary)
    sink.emit([merge], result.summary)
    [(stored,)] = _rows(store.conninfo, "select offer from app.offers")
    merged = QualifiedOffer.model_validate(stored)
    assert merged.sources == ["free_work", "linkedin"]
    assert merged.urls_by_source == {
        **offer.urls_by_source,
        "linkedin": "https://www.linkedin.com/jobs/view/9",
    }
    assert merged.signed_in_sources == ["linkedin"]  # the copy was found signed in
    assert len(_rows(store.conninfo, "select 1 from app.runs")) == 1


def test_an_offer_qualified_while_the_run_goes_is_written_before_the_run_ends(
    store: PostgresParameterStore, profile: Profile
) -> None:
    stored_before_the_end: list[tuple[Any, ...]] = []

    class WatchingSink(PostgresResultsSink):
        """The database output, noting the offers already stored when the run's results come."""

        def emit(self, events: list[Event], summary: RunSummary) -> None:
            stored_before_the_end.extend(
                _rows(self.conninfo, "select offer_id, first_run_id from app.offers")
            )
            super().emit(events, summary)

    sink = WatchingSink(store.conninfo, "manual")
    run_id = str(uuid7())
    sink.record_running_run(run_id, datetime.now(UTC))  # the API records it as it takes it
    result = run_watch_pass_with_parameters(
        store.load_run_parameters(),
        RunOptions(run_id=run_id),
        llm=realistic_llm(profile),
        sources=[_source()],
        extra_sinks=[sink],
        store=InMemoryStore(),  # never the memory file of the checkout the tests run in
    )
    [offer] = [o for o in result.offers if o.status == "qualified"]
    assert stored_before_the_end == [(offer.offer_id, UUID(run_id))]
    # Written again with the run's results: still one row.
    assert _rows(store.conninfo, "select offer_id from app.offers") == [(offer.offer_id,)]


def test_the_offers_a_stopped_run_already_showed_stay_in_the_inbox(
    store: PostgresParameterStore, profile: Profile
) -> None:
    stop = threading.Event()

    class StoppingSink(PostgresResultsSink):
        """The database output, whose user stops the run once its first offer shows."""

        def emit_offer(self, event: OfferEvent) -> None:
            super().emit_offer(event)
            stop.set()

    sink = StoppingSink(store.conninfo, "manual")
    run_id, started_at = str(uuid7()), datetime.now(UTC)
    sink.record_running_run(run_id, started_at)  # the API records it as it takes it
    with pytest.raises(RunStoppedError) as stopped:
        run_watch_pass_with_parameters(
            store.load_run_parameters(),
            RunOptions(run_id=run_id),
            llm=realistic_llm(profile),
            sources=[_source()],
            extra_sinks=[sink],
            store=InMemoryStore(),  # never the memory file of the checkout the tests run in
            stop_requested=stop,
        )
    sink.record_stopped_run(run_id, started_at, stopped.value.cost_usd)  # as the API does

    assert _rows(store.conninfo, "select state from app.runs") == [("stopped",)]
    shown = PostgresInbox(store.conninfo).list_offers(
        ["to_review"], InboxFilters(), archive_after_days=15, time_zone="UTC"
    )
    assert [offer.title for offer in shown.offers] == ["Ingénieur IA Agents"]


def test_a_later_run_never_changes_the_users_decision_nor_draft_on_an_offer(
    store: PostgresParameterStore, profile: Profile
) -> None:
    result = _run(store, profile)
    [offer] = [o for o in result.offers if o.status == "qualified"]
    inbox = PostgresInbox(store.conninfo)
    decided = inbox.save_tracking(offer.offer_id, "applied", "sent on Monday")
    assert decided is not None
    [(opened_at,)] = _rows(store.conninfo, "select opened_at from app.offers")
    assert opened_at is not None  # a decision counts as opening the offer
    answer = DraftAnswer(question="Available next month?", choices=["Yes", "No"], answer="Yes")
    inbox.save_application_draft(offer.offer_id, "Hello,\n\nMy draft.", ["Kubernetes"], [answer])
    [draft_written] = _rows(
        store.conninfo,
        "select application_draft, application_draft_gaps, application_draft_answers,"
        " application_draft_updated_at from app.offers",
    )

    # A later run qualifies the same offer again: its row is updated, the decision is not.
    later_run_id = "019a0000-0000-7000-8000-00000000f002"
    later = result.summary.model_copy(update={"run_id": later_run_id})
    again = OfferEvent(
        type="offer_qualified",
        run_id=later_run_id,
        profile_key=PROFILE_KEY,
        emitted_at=datetime.now(UTC),
        offer=offer.model_copy(update={"run_id": later_run_id}),
    )
    PostgresResultsSink(store.conninfo, "scheduled").emit([again], later)

    rows = _rows(
        store.conninfo,
        """select first_run_id, last_run_id, tracking_status, tracking_note,
                  tracking_updated_at, opened_at,
                  application_draft, application_draft_gaps, application_draft_answers,
                  application_draft_updated_at
           from app.offers""",
    )
    assert rows == [
        (
            UUID(result.summary.run_id),
            UUID(later_run_id),
            "applied",
            "sent on Monday",
            decided.updated_at,
            opened_at,
            *draft_written,
        )
    ]


def test_a_run_of_the_profile_another_process_is_running_is_refused(
    store: PostgresParameterStore, profile: Profile
) -> None:
    key = store.load_run_parameters().profile_key
    assert key == PROFILE_KEY
    with hold_run_lock(key) as held:  # another process, as far as the run can tell
        assert held
        with pytest.raises(RunnerError, match="another process"):
            _run(store, profile)
    assert _run(store, profile).summary.offers_by_status["qualified"] == 1  # released


def test_a_runs_start_is_read_back_for_its_trace(
    store: PostgresParameterStore, profile: Profile
) -> None:
    summary = _run(store, profile).summary
    inbox = PostgresInbox(store.conninfo)
    assert inbox.run_started_at(summary.run_id) == summary.started_at  # the trace's start
    assert inbox.run_started_at("019a0000-0000-7000-8000-0000000000ff") is None


def test_a_failed_daily_run_is_recorded_and_counts_as_the_days_run(database_url: str) -> None:
    inbox = PostgresInbox(database_url)
    sink = PostgresResultsSink(database_url, "scheduled")
    run_id = "019a0000-0000-7000-8000-00000000f001"
    sink.record_failed_run(run_id, datetime.now(UTC), "the run stopped")
    # Not started, and billed, again at the next restart of the API that day.
    assert inbox.has_scheduled_run_on(datetime.now(PARIS).date(), "Europe/Paris")
    last = inbox.latest_run()
    assert last is not None
    assert (last.run_id, last.state, last.error) == (run_id, "failed", "the run stopped")


def test_a_completed_run_keeps_how_long_each_step_took(
    store: PostgresParameterStore, profile: Profile
) -> None:
    result = _run(store, profile)
    sink = PostgresResultsSink(store.conninfo, "manual")
    sink.record_step_seconds(result.summary.run_id, {"collect_offers": 4, "qualify_offer": 12})
    (completed,) = PostgresInbox(store.conninfo).list_run_history()
    assert completed.summary is not None
    assert completed.summary.step_seconds == {"collect_offers": 4, "qualify_offer": 12}
    assert completed.summary.items_by_source == result.summary.items_by_source  # the rest kept


def test_a_stopped_daily_run_is_recorded_with_its_cost_and_counts_as_the_days_run(
    database_url: str,
) -> None:
    inbox = PostgresInbox(database_url)
    sink = PostgresResultsSink(database_url, "scheduled")
    run_id = "019a0000-0000-7000-8000-00000000f002"
    sink.record_stopped_run(run_id, datetime.now(UTC), 0.0425)
    # Its user stopped it: a restart of the API that day does not start it again.
    assert inbox.has_scheduled_run_on(datetime.now(PARIS).date(), "Europe/Paris")
    (stopped,) = inbox.list_run_history()
    assert (stopped.run_id, stopped.state, stopped.summary) == (run_id, "stopped", None)
    assert stopped.cost_usd == pytest.approx(0.0425)


def test_a_skipped_daily_run_is_recorded_and_counts_as_the_days_run(
    store: PostgresParameterStore, profile: Profile
) -> None:
    inbox = PostgresInbox(store.conninfo)
    today = datetime.now(PARIS).date()
    assert not inbox.has_scheduled_run_on(today, "Europe/Paris")
    _run(store, profile)  # a manual run is not the daily run
    assert not inbox.has_scheduled_run_on(today, "Europe/Paris")

    sink = PostgresResultsSink(store.conninfo, "scheduled")
    run_id = sink.record_skipped_run("skipped: a run is in progress")
    assert inbox.has_scheduled_run_on(today, "Europe/Paris")
    last = inbox.latest_run()
    assert last is not None
    assert (last.run_id, last.state, last.error) == (
        run_id,
        "skipped",
        "skipped: a run is in progress",
    )


def test_the_inbox_lists_best_first_and_filters_on_the_work_modes(
    store: PostgresParameterStore, profile: Profile
) -> None:
    result = _run(store, profile)
    [offer] = [o for o in result.offers if o.status == "qualified"]
    assert offer.score is not None and offer.extracted is not None

    def scored(offer_id: str, score: int, mode: RemotePolicy) -> OfferEvent:
        assert offer.score is not None and offer.extracted is not None
        work_mode = offer.extracted.work_mode.model_copy(update={"remote_policy": mode})
        candidate = offer.candidate.model_copy(
            update={"facts": offer.candidate.facts.model_copy(update={"remote_policy": None})}
        )
        return OfferEvent(
            type="offer_qualified",
            run_id=offer.run_id,
            profile_key=PROFILE_KEY,
            emitted_at=datetime.now(UTC),
            offer=offer.model_copy(
                update={
                    "offer_id": offer_id,
                    "candidate": candidate,
                    "score": offer.score.model_copy(update={"score": score}),
                    "extracted": offer.extracted.model_copy(update={"work_mode": work_mode}),
                    "unconfirmed_requirements": ["work_mode"] if mode == "unknown" else [],
                }
            ),
        )

    PostgresResultsSink(store.conninfo, "manual").emit(
        [scored("unstated", 90, RemotePolicy.UNKNOWN), scored("hybrid", 40, RemotePolicy.HYBRID)],
        result.summary,
    )
    inbox = PostgresInbox(store.conninfo)
    everything = inbox.list_offers(
        ["to_review"], InboxFilters(), archive_after_days=15, time_zone="UTC"
    )
    ranked = [o.offer_id for o in everything.offers if o.offer_id in ("unstated", "hybrid")]
    assert ranked == ["unstated", "hybrid"]  # best score first, whatever it leaves unstated
    modes = everything.filter_counts.work_mode
    assert modes[RemotePolicy.HYBRID] >= 1
    assert modes[RemotePolicy.UNKNOWN] >= 1

    hybrid = inbox.list_offers(
        ["to_review"],
        InboxFilters(work_modes=[RemotePolicy.HYBRID]),
        archive_after_days=15,
        time_zone="UTC",
    )
    assert [o.offer_id for o in hybrid.offers] == ["hybrid"]
    assert hybrid.counts["to_review"] == 1
    assert hybrid.filter_counts.work_mode == modes  # a filter's counts ignore its own choices
    unstated = inbox.list_offers(
        ["to_review"],
        InboxFilters(work_modes=[RemotePolicy.UNKNOWN]),
        archive_after_days=15,
        time_zone="UTC",
    )
    assert [o.offer_id for o in unstated.offers] == ["unstated"]


def test_the_latest_run_is_the_one_with_the_latest_news(database_url: str) -> None:
    """A run started before a skipped day was recorded, and ended after it, is the latest."""
    inbox = PostgresInbox(database_url)
    sink = PostgresResultsSink(database_url, "manual")
    PostgresResultsSink(database_url, "scheduled").record_skipped_run("skipped: a run goes")
    run_id = "019a0000-0000-7000-8000-00000000f003"
    sink.record_failed_run(run_id, datetime.now(UTC) - timedelta(minutes=2), "the run stopped")
    last = inbox.latest_run()
    assert last is not None
    assert (last.run_id, last.state) == (run_id, "failed")


def test_a_rerun_completes_the_run_s_row_and_its_offers_stay_that_run_s(
    store: PostgresParameterStore, profile: Profile
) -> None:
    """A run whose second source failed, then a run of that source again: one row, completed, its
    totals added, the new offer written under that run, and its trace link searched for, as the
    run now has two traces."""
    database = store.conninfo
    down = FakeSource("collective", error=SourceError(SourceErrorKind.ACCESS_DENIED, "refused"))
    results = PostgresResultsSink(database, "manual")
    first = run_watch_pass_with_parameters(
        store.load_run_parameters(),
        RunOptions(memory_in_database=True),
        llm=realistic_llm(profile),
        sources=[_source(), down],
        extra_sinks=[results],
    ).summary
    assert first.failed_sources == ["collective"]
    PostgresResultsSink(database, "scheduled").record_skipped_run("skipped: a run goes")
    inbox = PostgresInbox(database)
    latest = inbox.latest_ran_run()  # a skipped day aside
    assert latest is not None and latest.run_id == first.run_id

    back = FakeSource(
        "collective",
        [
            RawItem(
                source="collective",
                native_id="c1",
                url="https://www.collective.work/job/c1",
                published_at=datetime.now(UTC),
                title="Développeur LLM",
                text="Développeur LLM. Mission longue.",
                facts=SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, company="Gamma"),
            )
        ],
    )
    run_watch_pass_with_parameters(
        store.load_run_parameters(),
        RunOptions(memory_in_database=True, only_sources=["collective"], rerun_of=first),
        llm=realistic_llm(profile),
        sources=[back],
        extra_sinks=[results],
    )

    rows = _rows(
        database, "select run_id, state, finished_at from app.runs where state <> 'skipped'"
    )
    assert rows == [(UUID(first.run_id), "completed", first.finished_at)]
    (stored,) = [run for run in inbox.list_run_history() if run.state == "completed"]
    assert stored.summary is not None
    assert stored.summary.failed_sources == []
    assert stored.summary.offers_by_status["qualified"] == 2
    assert [rerun.sources for rerun in stored.summary.reruns] == [["collective"]]
    offers = _rows(database, "select first_run_id from app.offers")
    assert offers == [(UUID(first.run_id),), (UUID(first.run_id),)]
    assert inbox.run_started_at(first.run_id) is None  # two traces: searched for by offer

    # A later rerun that did not complete writes the summary it was given, the row kept ended.
    ended = stored.summary.with_rerun_ended(
        ["collective"], datetime.now(UTC), datetime.now(UTC), "stopped", 0.01
    )
    results.record_rerun_ended(first.run_id, ended)
    (again,) = [run for run in inbox.list_run_history() if run.state == "completed"]
    assert again.summary == ended
