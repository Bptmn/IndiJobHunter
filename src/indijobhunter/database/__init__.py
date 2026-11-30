"""The app's database schema: the SQL files of `migrations/`, applied in order by the API at its
start (`apply_migrations`), each once (docs/database.md).

A migration runs in a transaction with the record that it ran, in `public.schema_migrations`, so a
failure leaves the database as it was; an advisory lock keeps two processes from applying the same
one at once. A migration is never edited once on a branch someone deploys, nor removed, as an
install updates from any older version: a change of the schema is a new file, named after the next
number. A database that records a migration this code does not have was updated by a newer
version, and is refused rather than run on a schema the code does not know.
"""

from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).parent / "migrations"
# A number of the app's own for its advisory lock (Postgres's locks are keyed by an integer).
_MIGRATION_LOCK = 1_764_000_001
# The numbers of the migrations removed before the repository was published, each of which only
# rewrote stored data and had been applied by every database of the time: the only gaps the series
# has, and records with no file that are not a newer version's.
REMOVED_MIGRATIONS = frozenset({2})


class DatabaseNewerThanCodeError(Exception):
    """The database records migrations this code does not have: a newer version of the app
    updated it. Its message is written for the person who starts the app."""

    def __init__(self, unknown: list[str]) -> None:
        super().__init__(
            "the database was updated by a newer version of the app, whose migrations this one "
            f"does not have ({', '.join(unknown)}): start that version again, or restore the "
            "backup taken before the update, as going back to an older version is not supported"
        )
        self.unknown = unknown


def migrations() -> list[Path]:
    """The migrations, in the order they apply (their names start with their number)."""
    return sorted(MIGRATIONS.glob("*.sql"))


def apply_migrations(conninfo: str) -> list[str]:
    """Apply the migrations the database has not run yet; return their names. A database that
    records a migration this code does not have raises `DatabaseNewerThanCodeError`, before
    anything is applied."""
    applied: list[str] = []
    with psycopg.connect(conninfo, autocommit=True) as connection:
        connection.execute("select pg_advisory_lock(%s)", (_MIGRATION_LOCK,))
        try:
            connection.execute(
                """
                create table if not exists public.schema_migrations (
                  name text primary key,
                  applied_at timestamptz not null default now()
                )
                """
            )
            done = {
                name for (name,) in connection.execute("select name from public.schema_migrations")
            }
            unknown = sorted(name for name in done - {path.name for path in migrations()})
            newer = [name for name in unknown if _number(name) not in REMOVED_MIGRATIONS]
            if newer:
                raise DatabaseNewerThanCodeError(newer)
            for path in migrations():
                if path.name in done:
                    continue
                with connection.transaction():
                    connection.execute(path.read_text(encoding="utf-8"))
                    connection.execute(
                        "insert into public.schema_migrations (name) values (%s)", (path.name,)
                    )
                applied.append(path.name)
        finally:
            # A connection lost on the way has released the lock already, with its session.
            if not connection.closed:
                connection.execute("select pg_advisory_unlock(%s)", (_MIGRATION_LOCK,))
    return applied


def _number(name: str) -> int | None:
    """A migration's number, read from the start of its name (`0003_...sql`)."""
    prefix = name[:4]
    return int(prefix) if prefix.isdigit() else None
