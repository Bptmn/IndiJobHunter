"""Deleting offers with what memory knows of them, from the Settings page's "Delete offers"
(docs/database.md, "Deleting offers"), so the user starts again from a clean inbox while keeping
their profile, keywords, settings and the history of the runs.

The user picks tabs of the inbox (each tracking status's current offers, and the archive). What
goes, in one transaction:

- the offers of those tabs, with the user's decisions;
- memory's record of each (`seen_offers`) and the keys that point to it (`seen_keys`), so a run
  that reads one again judges it as new rather than as already seen;
- every source's cursor (`source_cursors`), so the next run reads back the days the user chooses
  for it, as a first run does (`next_run_is_first`); the offers left stay known, so reading them
  again costs nothing;
- and, once no offer is left, the whole of the profile's memory: the offers a run excluded, what
  each source read its window with and the summary of the triage too, as on the first day.

The summary of the triage needs nothing more after a partial deletion: drawn from the decisions
of the last two weeks, it is drawn again at the next run when deleted decisions were among them.
Refused while a run goes: the route calls it through the run manager, so no run of this process
starts meanwhile, and the transaction takes the runs' advisory lock, which a run of another
process (one taken up after a restart) holds while it goes.
"""

from collections.abc import Iterable

import psycopg
from psycopg import errors, sql
from pydantic import BaseModel, Field

from indijobhunter.api.data_reset import LOCK_WAIT, DatabaseBusyError
from indijobhunter.config.postgres_parameter_store import PROFILE_KEY
from indijobhunter.memory import SEEN_KEYS, SEEN_OFFERS, SOURCE_CURSORS
from indijobhunter.memory_backends import LANGGRAPH_SCHEMA, RUN_LOCK_ID_SQL, run_lock_name
from indijobhunter.reporting.inbox import INBOX_TABS, InboxTab, read_offer_tabs

# LangGraph's store writes a namespace as its parts joined by dots: ("profile", "seen_offers")
# is the prefix "profile.seen_offers".
_PROFILE_PREFIX = f"{PROFILE_KEY}."


class RunGoingError(Exception):
    """A run holds the profile's lock: nothing was deleted."""

    def __init__(self) -> None:
        super().__init__("a run is in progress: stop it or wait for its end, then delete again")


class StoredOffers(BaseModel):
    """The offers stored, counted by the tab each is listed in, and whether the next run starts
    from scratch."""

    counts: dict[InboxTab, int] = Field(
        description="Every offer stored, by the inbox's tab it is listed in; the lowest score "
        "shown hides none here."
    )
    first_run: bool = Field(
        description="Whether no source has read anything yet (before the first run, or after a "
        "deletion of offers): the next run then reads back the days it is started with "
        "(`lookback_days` of `POST /runs`), every source from scratch."
    )


def read_stored_offers(database_url: str, archive_after_days: int) -> StoredOffers:
    """The offers stored by tab, with `archive_after_days`, the user's preference, and whether
    the next run is a first run."""
    with psycopg.connect(database_url) as connection:
        return _stored_offers(connection, archive_after_days)


def delete_offers(
    database_url: str, tabs: Iterable[InboxTab], archive_after_days: int
) -> StoredOffers:
    """Delete the offers of `tabs` with what memory knows of them, and every source's cursor, in
    one transaction (the module's docstring), then count what is left. `RunGoingError` while a
    run holds the profile's lock, `DatabaseBusyError` when another session holds a table past
    `LOCK_WAIT`: nothing is deleted either way."""
    try:
        with psycopg.connect(database_url) as connection:
            _delete_offers(connection, set(tabs), archive_after_days)
            return _stored_offers(connection, archive_after_days)
    except errors.LockNotAvailable as exc:
        raise DatabaseBusyError from exc


def _delete_offers(
    connection: psycopg.Connection[tuple[object, ...]], tabs: set[InboxTab], archive_after_days: int
) -> None:
    connection.execute(sql.SQL("set local lock_timeout = {}").format(sql.Literal(LOCK_WAIT)))
    locked = connection.execute(
        f"select pg_try_advisory_xact_lock({RUN_LOCK_ID_SQL})", (run_lock_name(PROFILE_KEY),)
    ).fetchone()
    if not (locked and locked[0]):
        raise RunGoingError()
    offer_tabs = read_offer_tabs(connection, archive_after_days, for_update=True)
    deleted = sorted(offer_id for offer_id, tab in offer_tabs.items() if tab in tabs)
    connection.execute("delete from app.offers where offer_id = any(%s)", (deleted,))
    if not _store_exists(connection):
        return  # no run ever opened memory: nothing to forget
    store = sql.Identifier(LANGGRAPH_SCHEMA, "store")
    if len(deleted) == len(offer_tabs):
        connection.execute(
            sql.SQL("delete from {} where prefix like %s").format(store),
            (_PROFILE_PREFIX + "%",),
        )
        return
    connection.execute(
        sql.SQL("delete from {} where prefix = %s and key = any(%s)").format(store),
        (_PROFILE_PREFIX + SEEN_OFFERS, deleted),
    )
    connection.execute(
        sql.SQL("delete from {} where prefix = %s and value ->> 'offer_id' = any(%s)").format(
            store
        ),
        (_PROFILE_PREFIX + SEEN_KEYS, deleted),
    )
    connection.execute(
        sql.SQL("delete from {} where prefix = %s").format(store),
        (_PROFILE_PREFIX + SOURCE_CURSORS,),
    )


def _stored_offers(
    connection: psycopg.Connection[tuple[object, ...]], archive_after_days: int
) -> StoredOffers:
    counts: dict[InboxTab, int] = dict.fromkeys(INBOX_TABS, 0)
    for tab in read_offer_tabs(connection, archive_after_days).values():
        counts[tab] += 1
    first_run = True
    if _store_exists(connection):
        row = connection.execute(
            sql.SQL("select exists (select 1 from {} where prefix = %s)").format(
                sql.Identifier(LANGGRAPH_SCHEMA, "store")
            ),
            (_PROFILE_PREFIX + SOURCE_CURSORS,),
        ).fetchone()
        first_run = not (row and row[0])
    return StoredOffers(counts=counts, first_run=first_run)


def _store_exists(connection: psycopg.Connection[tuple[object, ...]]) -> bool:
    """Whether LangGraph created its store, which its setup does at the first run."""
    row = connection.execute(
        "select to_regclass(%s) is not null", (f"{LANGGRAPH_SCHEMA}.store",)
    ).fetchone()
    return bool(row and row[0])
