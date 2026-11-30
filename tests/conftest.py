"""Shared test setup: the tests never send traces to LangSmith, share the example profile, and the
database tests share a test database.

The CLI loads `.env`, which may turn tracing on for the whole test session; `load_dotenv` keeps
a variable already set, and LangSmith caches what it reads, so tracing is turned off here,
before any test imports the package. A test that checks tracing turns it on for itself with
`tracing_context` and a mocked client.

The `profile` fixture, which pytest offers to every test file, is the example profile
(`profiles/example.profile.yaml`). A file that needs it changed defines its own `profile`
fixture, which replaces this one in that file.

The database tests (marked `database`) run on a throwaway Postgres, named by
`INDIJOBHUNTER_TEST_DATABASE_URL`, whose user owns the database (docs/database.md); they are
skipped when it is not set. The `database_url` fixture gives it to them with its tables emptied,
its migrations applied once for the session.
"""

import os
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

if TYPE_CHECKING:
    from indijobhunter.config.profile import Profile

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGSMITH_TRACING_V2"] = "false"

EXAMPLE_PROFILE = Path(__file__).resolve().parent.parent / "profiles" / "example.profile.yaml"

TEST_DATABASE_URL_ENV = "INDIJOBHUNTER_TEST_DATABASE_URL"
# The database tests empty its tables: they run only on a database named as a test one, never on
# the one a local app or production works with.
TEST_DATABASE_SUFFIX = "_test"
APP_TABLES = ("app.offers", "app.runs", "app.profile", "app.settings")
# LangGraph's memory and checkpoints, whose tables its own setup creates when a run first opens
# them. Its `*_migrations` tables stay, so they match the tables still there.
LANGGRAPH_TABLES = (
    "langgraph.store",
    "langgraph.checkpoints",
    "langgraph.checkpoint_blobs",
    "langgraph.checkpoint_writes",
)


@pytest.fixture(autouse=True)
def no_proxy_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A source's proxy fallback is read from the environment, and httpx reads its own proxy
    variables when it builds a client: a developer's `HTTP_PROXY` must not change what a test
    exercises. A test that wants the fallback sets the variable itself."""
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def profile() -> "Profile":
    # Imported here so that the package loads only after tracing is turned off above.
    from indijobhunter.config.profile import load_profile

    return load_profile(EXAMPLE_PROFILE)


@pytest.fixture(scope="session")
def migrated_database() -> str:
    """The test database's URL, its schema built anew from the migrations once for the session
    (so a migration edited on a branch nobody deploys yet is the one tested); the tests skip
    without one, and fail on a database whose name does not say it is a test one."""
    url = os.environ.get(TEST_DATABASE_URL_ENV)
    if not url:
        pytest.skip("no test database set (docs/database.md)")
    name = conninfo_to_dict(url).get("dbname")
    if not (isinstance(name, str) and name.endswith(TEST_DATABASE_SUFFIX)):
        pytest.fail(
            f"{TEST_DATABASE_URL_ENV} names the database {name!r}: the database tests empty its "
            f"tables, so they run only on one whose name ends with `{TEST_DATABASE_SUFFIX}`",
            pytrace=False,
        )
    from indijobhunter.database import apply_migrations

    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("drop schema if exists app, langgraph cascade")
        connection.execute("drop table if exists public.schema_migrations")
    apply_migrations(url)
    return url


@pytest.fixture
def database_url(migrated_database: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """The test database's URL, the app's tables and LangGraph's emptied: each test starts from a
    database with no profile, run, offer nor memory. It is also the database of the environment
    (`INDIJOBHUNTER_DATABASE_URL`), where the API's runs keep their memory and checkpoints."""
    from indijobhunter.memory_backends import DATABASE_URL_ENV

    with psycopg.connect(migrated_database) as connection:
        connection.execute(f"truncate {', '.join(APP_TABLES)}")
        created = [table for table in LANGGRAPH_TABLES if _table_exists(connection, table)]
        if created:
            connection.execute(f"truncate {', '.join(created)}")
    monkeypatch.setenv(DATABASE_URL_ENV, migrated_database)
    return migrated_database


def _table_exists(connection: psycopg.Connection, table: str) -> bool:
    row = connection.execute("select to_regclass(%s)", (table,)).fetchone()
    return row is not None and row[0] is not None
