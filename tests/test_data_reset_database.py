"""Starting again from zero on the test database (docs/database.md; skipped without one): every
datum of the user's goes, the interface's language and the records of the migrations stay, and a
table another session holds leaves everything as it was."""

from datetime import UTC, datetime

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.types.json import Jsonb

from indijobhunter.api.data_reset import DatabaseBusyError, delete_all_data
from indijobhunter.config.postgres_parameter_store import PROFILE_KEY, PostgresParameterStore
from indijobhunter.config.profile import Profile
from indijobhunter.memory_backends import connect_to_langgraph_schema, open_postgres_store

pytestmark = pytest.mark.database

RUN_ID = "0190f0f0-0000-7000-8000-000000000001"
USER_TABLES = (
    "app.profile",
    "app.runs",
    "app.offers",
    "langgraph.store",
    "langgraph.checkpoints",
    "langgraph.checkpoint_blobs",
    "langgraph.checkpoint_writes",
)
KEPT_RECORDS = (
    "public.schema_migrations",
    "langgraph.store_migrations",
    "langgraph.checkpoint_migrations",
)


def _count(database_url: str, table: str) -> int:
    with psycopg.connect(database_url) as connection:
        row = connection.execute(f"select count(*) from {table}").fetchone()
    assert row is not None
    return int(row[0])


def _fill(database_url: str, profile: Profile) -> None:
    """A profile with its keywords and settings, a run, an offer, memory and a checkpoint."""
    parameters = PostgresParameterStore(database_url)
    parameters.save_profile(profile)
    parameters.save_search_keywords(["data engineer"])
    parameters.change_settings(
        {"language": "fr", "time_zone": "Europe/Paris", "daily_run_enabled": True}
    )
    now = datetime.now(UTC)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "insert into app.runs (run_id, trigger, state, started_at)"
            " values (%s, 'manual', 'completed', %s)",
            (RUN_ID, now),
        )
        connection.execute(
            """
            insert into app.offers (offer_id, offer, score, published_at, first_run_id, last_run_id)
            values ('offer-1', %s, 80, %s, %s, %s)
            """,
            (Jsonb({"title": "Synthetic offer"}), now, RUN_ID, RUN_ID),
        )
    with open_postgres_store(database_url) as store:
        store.put((PROFILE_KEY, "seen"), "offer-1", {"seen": True})
    with connect_to_langgraph_schema(database_url) as connection:
        PostgresSaver(connection).setup()
        connection.execute(
            "insert into checkpoints"
            " (thread_id, checkpoint_ns, checkpoint_id, checkpoint, metadata)"
            " values (%s, '', 'checkpoint-1', '{}', '{}')",
            (RUN_ID,),
        )


def test_starting_again_deletes_every_datum_of_the_user_and_keeps_the_language_and_time_zone(
    database_url: str, profile: Profile
) -> None:
    _fill(database_url, profile)
    records = {table: _count(database_url, table) for table in KEPT_RECORDS}

    delete_all_data(database_url)

    for table in USER_TABLES:
        assert _count(database_url, table) == 0, table
    assert {table: _count(database_url, table) for table in KEPT_RECORDS} == records
    parameters = PostgresParameterStore(database_url)
    assert not parameters.has_profile()
    settings = parameters.load_settings()
    assert settings.language == "fr"
    assert settings.time_zone == "Europe/Paris"  # where the user is, which the onboarding keeps
    assert settings.daily_run_enabled is False  # back to the code's default
    # LangGraph opens its store again on the tables left.
    with open_postgres_store(database_url) as store:
        assert store.search((PROFILE_KEY,)) == []


def test_starting_again_before_any_run_or_language(database_url: str) -> None:
    # As on a database no run ever opened: no LangGraph table yet. Their setup creates them again
    # at the next test's first use.
    with psycopg.connect(database_url) as connection:
        for (table,) in connection.execute(
            "select tablename from pg_tables where schemaname = 'langgraph'"
        ).fetchall():
            connection.execute(f"drop table langgraph.{table} cascade")
        connection.execute(
            "insert into app.settings (overrides) values (%s)",
            (Jsonb({"daily_run_enabled": True}),),
        )

    delete_all_data(database_url)

    with psycopg.connect(database_url) as connection:
        row = connection.execute("select overrides from app.settings").fetchone()
    assert row == ({},)


def test_a_table_another_session_holds_leaves_everything_as_it_was(
    database_url: str, profile: Profile
) -> None:
    _fill(database_url, profile)
    # A session left open on the offers, as a psql session or the night's dump would be.
    with psycopg.connect(database_url) as holder:
        holder.execute("select count(*) from app.offers").fetchone()
        with pytest.raises(DatabaseBusyError):
            delete_all_data(database_url)
    for table in ("app.profile", "app.runs", "app.offers", "langgraph.store"):
        assert _count(database_url, table) == 1, table
