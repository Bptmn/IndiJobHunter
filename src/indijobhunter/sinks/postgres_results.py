"""Output module writing a run's results to the database, for the interface.

One row per run in `app.runs`, written once the API's run starts (running, so that a restart of
the API takes it up again) and completed with its outcome, and one row per qualified offer in
`app.offers`: the offers a filter excluded, or whose LLM step failed, are not results to sort, so
only the run's counts keep them (and memory, so they are not processed again while the profile
stays the same; a failed one is retried). An offer is qualified once and later runs merge into it,
so a merge adds its source and URL to the stored offer, and an offer retried after an error
replaces its row (docs/database.md).
The user's decision on an offer (its `tracking_*` columns) is never written here, so a later run
never changes it.

It writes for the app's one user, through the API, so it is not built from the settings: the API
plugs it into the runs it starts. While the run goes, it writes each offer qualified as soon as its
way ends (`emit_offer`), so the inbox shows it at once; once the run ends, like every output module
it writes the run and its offers before memory is committed, in one transaction, and writing the
same events twice changes nothing.
"""

from datetime import UTC, datetime
from typing import Any, Literal

import psycopg
from langsmith import uuid7
from psycopg.types.json import Jsonb

from indijobhunter.domain.output import (
    Event,
    OfferEvent,
    OfferMergedEvent,
    OfferStatus,
    QualifiedOffer,
    RunSummary,
)

RunTrigger = Literal["scheduled", "manual"]
# How a run ended, as `app.runs.state` stores it: every statement below passes its state typed
# as such, and the inbox reads them back with this type. `interrupted`: a restart of the API cut
# it short and the API gave up taking it up again (api/run_recovery.py).
RunEnd = Literal["completed", "failed", "skipped", "stopped", "interrupted"]
# `running`: a run recorded while it goes, so a restart takes it up again.
StoredRunState = Literal["running"] | RunEnd


class PostgresResultsSink:
    name = "postgres_results"

    def __init__(self, conninfo: str, trigger: RunTrigger) -> None:
        self.conninfo = conninfo
        self.trigger = trigger

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        """Write the run, then its qualified offers and the sources merged into stored offers,
        in one transaction; a dry run writes only the run."""
        offers = {e.offer.offer_id: e.offer for e in events if isinstance(e, OfferEvent)}
        merges = [e for e in events if isinstance(e, OfferMergedEvent)]
        with psycopg.connect(self.conninfo) as connection:
            self._write_run(connection, summary)
            if summary.dry_run:
                return  # a test run: its offers are not results to sort
            for offer in sorted(offers.values(), key=lambda o: o.offer_id):
                if offer.status is OfferStatus.QUALIFIED:
                    self._write_offer(connection, offer)
            for merge in merges:
                self._add_source(connection, merge)

    def emit_offer(self, event: OfferEvent) -> None:
        """Write an offer qualified while the run goes, so the inbox shows it at once; `emit`
        writes it again with the run, and the sources merged into it."""
        if event.offer.status is not OfferStatus.QUALIFIED:
            return
        with psycopg.connect(self.conninfo) as connection:
            self._write_offer(connection, event.offer)

    def record_skipped_run(self, reason: str) -> str:
        """Record a run that did not start (another run of the profile in progress, parameters or
        settings refused), so the banner shows it; returns its id."""
        run_id = str(uuid7())
        now = datetime.now(UTC)
        state: RunEnd = "skipped"
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                """
                insert into app.runs
                  (run_id, trigger, state, started_at, finished_at, error)
                values (%s, %s, %s, %s, %s, %s)
                """,
                (run_id, self.trigger, state, now, now, reason),
            )
        return run_id

    def record_failed_run(self, run_id: str, started_at: datetime, error: str) -> None:
        """Record a run that ended in an error, so the history and the banner keep it after a
        restart, and a failed daily run counts as the day's run (it is not started, and billed,
        again at each restart)."""
        state: RunEnd = "failed"
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                """
                insert into app.runs
                  (run_id, trigger, state, started_at, finished_at, error)
                values (%s, %s, %s, %s, %s, %s)
                on conflict (run_id) do update set
                  state = excluded.state, finished_at = excluded.finished_at,
                  error = excluded.error
                """,
                (run_id, self.trigger, state, started_at, datetime.now(UTC), error),
            )

    def record_stopped_run(self, run_id: str, started_at: datetime, cost_usd: float) -> None:
        """Record a run its user stopped, with what its LLM calls cost until then, so the history
        keeps it and a stopped daily run counts as the day's run (it is not started again)."""
        state: RunEnd = "stopped"
        finished_at = datetime.now(UTC)
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                """
                insert into app.runs
                  (run_id, trigger, state, started_at, finished_at, cost_usd)
                values (%s, %s, %s, %s, %s, %s)
                on conflict (run_id) do update set
                  state = excluded.state, finished_at = excluded.finished_at,
                  cost_usd = excluded.cost_usd
                """,
                (run_id, self.trigger, state, started_at, finished_at, cost_usd),
            )

    def record_step_seconds(self, run_id: str, step_seconds: dict[str, int]) -> None:
        """Add to a completed run's summary how long each step took, which the API knows once the
        run returned, after its results were written."""
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                """
                update app.runs set summary = jsonb_set(summary, '{step_seconds}', %s)
                where run_id = %s and summary is not null
                """,
                (Jsonb(step_seconds), run_id),
            )

    def record_rerun_ended(self, run_id: str, summary: RunSummary) -> None:
        """Write the summary of a completed run whose failed sources a rerun read again, and that
        did not complete (`RunSummary.with_rerun_ended`): stopped, with what it spent, or failed.
        A rerun that completed writes its summary as any run does (`emit`)."""
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                """
                update app.runs set summary = %s
                where run_id = %s and state = 'completed'
                """,
                (Jsonb(summary.model_dump(mode="json")), run_id),
            )

    def record_running_run(self, run_id: str, started_at: datetime) -> None:
        """Record a run whose graph starts (or starts again after a restart), so a restart of the
        API takes it up; `started_at` is its trace's start, the run's own."""
        state: StoredRunState = "running"
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                """
                insert into app.runs (run_id, trigger, state, started_at)
                values (%s, %s, %s, %s)
                on conflict (run_id) do update set
                  state = excluded.state, started_at = excluded.started_at
                """,
                (run_id, self.trigger, state, started_at),
            )

    def record_interrupted_run(self, run_id: str) -> None:
        """Record a run a restart cut short that the API gave up taking up again."""
        state: RunEnd = "interrupted"
        with psycopg.connect(self.conninfo) as connection:
            connection.execute(
                """
                update app.runs set state = %s, finished_at = %s where run_id = %s
                """,
                (state, datetime.now(UTC), run_id),
            )

    def _write_run(self, connection: psycopg.Connection[Any], summary: RunSummary) -> None:
        state: RunEnd = "completed"
        connection.execute(
            """
            insert into app.runs
              (run_id, trigger, state, started_at, finished_at, summary)
            values (%s, %s, %s, %s, %s, %s)
            on conflict (run_id) do update set
              state = excluded.state, finished_at = excluded.finished_at,
              summary = excluded.summary, error = null
            """,
            (
                summary.run_id,
                self.trigger,
                state,
                summary.started_at,
                summary.finished_at,
                Jsonb(summary.model_dump(mode="json")),
            ),
        )

    def _write_offer(self, connection: psycopg.Connection[Any], offer: QualifiedOffer) -> None:
        # Never names the `tracking_*` columns: the user's decision outlives every run.
        connection.execute(
            """
            insert into app.offers
              (offer_id, offer, score, published_at, first_run_id, last_run_id)
            values (%s, %s, %s, %s, %s, %s)
            on conflict (offer_id) do update set
              offer = excluded.offer, score = excluded.score,
              published_at = excluded.published_at,
              last_run_id = excluded.last_run_id
            """,
            (
                offer.offer_id,
                Jsonb(offer.model_dump(mode="json")),
                offer.score.score if offer.score is not None else None,
                offer.published_at,
                offer.run_id,
                offer.run_id,
            ),
        )

    def _add_source(self, connection: psycopg.Connection[Any], merge: OfferMergedEvent) -> None:
        """A copy of a known offer, found again: the stored offer lists its source and URL."""
        row = connection.execute(
            "select offer from app.offers where offer_id = %s for update", (merge.offer_id,)
        ).fetchone()
        if row is None:
            return  # merged into an offer never stored: excluded, in error, or deleted since
        offer = QualifiedOffer.model_validate(row[0])
        updated = offer.with_merged_copy(merge)
        if updated is offer:
            return
        connection.execute(
            "update app.offers set offer = %s where offer_id = %s",
            (Jsonb(updated.model_dump(mode="json")), merge.offer_id),
        )
