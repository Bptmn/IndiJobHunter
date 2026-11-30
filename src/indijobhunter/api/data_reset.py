"""Starting again from zero: everything the app holds about its user leaves the database at once,
from the Settings page's button (docs/database.md, "Starting again from zero").

What goes: the profile and its keywords, the settings but the interface's language and the time
zone, the offers with the user's decisions, the runs, and LangGraph's memory and checkpoints. What
stays: the records of the migrations applied, the app's and LangGraph's own, so the tables match
them; and whatever the app reads from its environment, its password and keys among them. The run
manager calls it while no run goes (`RunManager.delete_all_data_while_idle`).
"""

import psycopg
from psycopg import errors, sql

# The app's tables of the user's data; the settings keep the interface's language and the time
# zone (below).
APP_TABLES = ("offers", "runs", "profile")
# LangGraph's records of the migrations it applied: its setup reads them to know its tables exist.
LANGGRAPH_MIGRATION_RECORDS = "%\\_migrations"
# How long the deletion waits for a table another session holds (a psql session left open, the
# night's dump): past it, nothing is deleted and the user is told to try again, rather than the
# deletion waiting on, and committing long after the interface gave up.
LOCK_WAIT = "5s"


class DatabaseBusyError(Exception):
    """Another session held a table past `LOCK_WAIT`: nothing was deleted."""


def delete_all_data(database_url: str) -> None:
    """Delete everything of the user's, in one transaction; `DatabaseBusyError` when a table stays
    held. LangGraph's tables are those its setup created, none before the first run."""
    try:
        _delete_all_data(database_url)
    except errors.LockNotAvailable as exc:
        raise DatabaseBusyError from exc


def _delete_all_data(database_url: str) -> None:
    with psycopg.connect(database_url) as connection:
        connection.execute(sql.SQL("set local lock_timeout = {}").format(sql.Literal(LOCK_WAIT)))
        langgraph_tables = [
            name
            for (name,) in connection.execute(
                """
                select tablename from pg_tables
                where schemaname = 'langgraph' and tablename not like %s
                order by tablename
                """,
                (LANGGRAPH_MIGRATION_RECORDS,),
            )
        ]
        tables = [sql.Identifier("app", name) for name in APP_TABLES]
        tables += [sql.Identifier("langgraph", name) for name in langgraph_tables]
        connection.execute(sql.SQL("truncate {}").format(sql.SQL(", ").join(tables)))
        # The interface's language stays, as the theme does in the browser: the onboarding that
        # follows speaks the user's language. So does the time zone, where the user is.
        connection.execute(
            """
            update app.settings
            set overrides = jsonb_strip_nulls(jsonb_build_object(
              'language', overrides -> 'language', 'time_zone', overrides -> 'time_zone'
            ))
            """
        )
