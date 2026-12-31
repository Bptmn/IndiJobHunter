"""Where memory is stored: chosen by the assembly, never by the core.

The core reads and writes memory through LangGraph's `BaseStore`; it never knows where it lives.

- **The API's runs** keep it in the API's own database, always: LangGraph's `PostgresStore` on
  the database of `INDIJOBHUNTER_DATABASE_URL`, in the `langgraph` schema (docs/database.md),
  opened by `open_database_store`. So do their checkpoints (`open_checkpointer`, LangGraph's
  `PostgresSaver`), from which the next process takes up a run a restart cut short. A run holds
  its profile's lock (`hold_run_lock`) while it goes, so the run of a process that is ending and
  the same run taken up by the next one never share memory at once.
- **A CLI run**, which has no database, keeps it in RAM (LangGraph's `InMemoryStore`, which the
  assembly builds), dropped at the end of the run: no offer is known, every source reads the last
  day (`DEFAULT_LOOKBACK_DAYS`), and nothing is kept. It has no checkpoints: a CLI run that stops
  starts again.
- **The MCP server's runs** keep it in a SQLite file of the user's data folder (LangGraph's
  `SqliteStore`, opened by `open_sqlite_store`), so each day's run sets aside the offers the
  days before judged; one process at a time runs there, and it keeps no checkpoints.
"""

import os
import sqlite3
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.store.base import BaseStore
from langgraph.store.postgres import PostgresStore
from langgraph.store.sqlite import SqliteStore
from psycopg import Connection
from psycopg.rows import DictRow, dict_row

DATABASE_URL_ENV = "INDIJOBHUNTER_DATABASE_URL"
LANGGRAPH_SCHEMA = "langgraph"


def _database_url() -> str:
    """The database of the environment, from `INDIJOBHUNTER_DATABASE_URL`, which the API needs
    to start."""
    url = os.environ.get(DATABASE_URL_ENV)
    if not url:
        raise RuntimeError(f"{DATABASE_URL_ENV} is not set: the API's runs keep memory there")
    return url


@contextmanager
def connect_to_langgraph_schema(url: str) -> Iterator[Connection[DictRow]]:
    """A connection with the settings of LangGraph's `from_conn_string`, in the `langgraph`
    schema, which the app's migration creates."""
    with Connection.connect(
        url, autocommit=True, prepare_threshold=0, row_factory=dict_row
    ) as connection:
        connection.execute(f"set search_path to {LANGGRAPH_SCHEMA}")
        yield connection


@contextmanager
def open_database_store() -> Iterator[BaseStore]:
    """The memory store of the API's runs, in the database of the environment."""
    with open_postgres_store(_database_url()) as store:
        yield store


@contextmanager
def open_postgres_store(url: str) -> Iterator[BaseStore]:
    """Open the Postgres store, creating or migrating its tables (LangGraph tracks its own)."""
    with connect_to_langgraph_schema(url) as connection:
        store = PostgresStore(connection)
        store.setup()
        yield store


@contextmanager
def open_sqlite_store(path: Path) -> Iterator[BaseStore]:
    """Open the SQLite store of `path`, creating the file and its tables (LangGraph tracks its
    own). The run's branches reach it from their threads: the store serializes them itself."""
    connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    try:
        store = SqliteStore(connection)
        store.setup()
        yield store
    finally:
        connection.close()


@contextmanager
def open_checkpointer(checkpointed_types: Iterable[type]) -> Iterator[BaseCheckpointSaver[Any]]:
    """The checkpoints of the API's runs, in the database of the environment beside their memory.
    Their reader rebuilds only `checkpointed_types` and the types LangGraph holds safe."""
    serializer = JsonPlusSerializer(allowed_msgpack_modules=list(checkpointed_types))
    # A connection of its own: the store's serves the steps that read and write memory meanwhile.
    with connect_to_langgraph_schema(_database_url()) as connection:
        checkpointer = PostgresSaver(connection, serde=serializer)
        checkpointer.setup()
        yield checkpointer


def checkpointed_runs() -> set[str]:
    """The runs that have checkpoints, in the database of the environment."""
    with connect_to_langgraph_schema(_database_url()) as connection:
        PostgresSaver(connection).setup()  # the first start of a deployment has no table yet
        rows = connection.execute("select distinct thread_id from checkpoints").fetchall()
    return {row["thread_id"] for row in rows}


def delete_checkpoints_except(keep: Iterable[str]) -> list[str]:
    """Delete the checkpoints of every run but `keep` (the runs about to be taken up), in the
    database of the environment: those of runs a dead process left, or that will not be taken up.
    Returns the runs whose checkpoints went. A run deletes its own when it ends."""
    kept = set(keep)
    with connect_to_langgraph_schema(_database_url()) as connection:
        checkpointer = PostgresSaver(connection)
        checkpointer.setup()  # the first start of a deployment has no table yet
        rows = connection.execute("select distinct thread_id from checkpoints").fetchall()
        stale = sorted(row["thread_id"] for row in rows if row["thread_id"] not in kept)
        for run_id in stale:
            checkpointer.delete_thread(run_id)
    return stale


# The advisory lock a run of a profile holds while it goes, keyed by the profile's memory key:
# Postgres keys its locks by an integer, `RUN_LOCK_ID_SQL` makes it from `run_lock_name(key)`. A
# deletion of offers takes it for its transaction (api/offer_deletion.py), so no run goes meanwhile.
RUN_LOCK_ID_SQL = "hashtextextended(%s, 0)"


def run_lock_name(key: str) -> str:
    """The name the lock of the runs of the profile `key` is made from."""
    return f"run:{key}"


# How often a run taken up after a restart tries again for its profile's lock, which the process
# it comes from holds until it has ended.
LOCK_RETRY_SECONDS = 5.0


@contextmanager
def hold_run_lock(key: str, wait_seconds: float = 0.0) -> Iterator[bool]:
    """Hold the database's advisory lock of `key` while the block runs; False when another
    process still holds it after `wait_seconds`.

    The lock belongs to the connection, so Postgres releases it if the process dies.
    """
    deadline = time.monotonic() + wait_seconds
    with Connection.connect(_database_url(), autocommit=True) as connection:
        while True:
            row = connection.execute(
                f"select pg_try_advisory_lock({RUN_LOCK_ID_SQL})", (run_lock_name(key),)
            ).fetchone()
            held = bool(row and row[0])
            if held or time.monotonic() >= deadline:
                break
            time.sleep(LOCK_RETRY_SECONDS)
        yield held
