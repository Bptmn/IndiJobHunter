"""Deleting offers from the Settings page on the test database (docs/database.md, "Deleting
offers"; skipped without one): the offers of the tabs chosen go with what memory knows of them and
every source's cursor, the profile's whole memory once no offer is left, and the history of the
runs stays; refused while a run holds the profile's lock."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from api_services import api_services
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from sign_in import sign_in_headers

from indijobhunter.api import create_app
from indijobhunter.api.offer_deletion import RunGoingError, delete_offers, read_stored_offers
from indijobhunter.config.postgres_parameter_store import PROFILE_KEY, PostgresParameterStore
from indijobhunter.config.profile import Profile
from indijobhunter.memory import Memory, SeenOffer
from indijobhunter.memory_backends import hold_run_lock, open_postgres_store
from indijobhunter.reporting.inbox import PostgresInbox

pytestmark = pytest.mark.database

RECENT_RUN = "0190f0f0-0000-7000-8000-000000000001"
OLD_RUN = "0190f0f0-0000-7000-8000-000000000002"
ARCHIVE_AFTER_DAYS = 15
# Offer id -> (its tracking status, the run that found it): one offer per tab.
OFFERS = {
    "to-review-1": ("to_review", RECENT_RUN),
    "to-review-2": ("to_review", RECENT_RUN),
    "interested-1": ("interested", RECENT_RUN),
    "dismissed-1": ("dismissed", RECENT_RUN),
    "archived-1": ("to_review", OLD_RUN),  # found long ago: in the archive
}


def _seen(offer_id: str, now: datetime, excluded_under: str | None = None) -> SeenOffer:
    return SeenOffer(
        offer_id=offer_id,
        keys=[f"url:{offer_id}", f"title:{offer_id}"],
        title_norm=offer_id,
        client_norm=None,
        sources=["free_work"],
        urls=[f"https://example.com/{offer_id}"],
        first_seen_at=now,
        last_seen_at=now,
        excluded_under=excluded_under,
    )


def _fill(database_url: str, profile: Profile) -> None:
    """A profile, two runs, an offer in each tab (one scored below any lowest score shown), and
    memory: each offer seen, an offer excluded, the sources' cursors and windows, the summary."""
    PostgresParameterStore(database_url).save_profile(profile)
    now = datetime.now(UTC)
    with psycopg.connect(database_url) as connection:
        for run_id, started in ((RECENT_RUN, now), (OLD_RUN, now - timedelta(days=20))):
            connection.execute(
                "insert into app.runs (run_id, trigger, state, started_at, finished_at)"
                " values (%s, 'manual', 'completed', %s, %s)",
                (run_id, started, started),
            )
        for offer_id, (status, run_id) in OFFERS.items():
            connection.execute(
                """
                insert into app.offers
                  (offer_id, offer, score, published_at, first_run_id, last_run_id, tracking_status)
                values (%s, %s, %s, %s, %s, %s, %s)
                """,
                (offer_id, Jsonb({"title": offer_id}), 5, now, run_id, run_id, status),
            )
    with open_postgres_store(database_url) as store:
        memory = Memory(store, PROFILE_KEY)
        memory.record_seen(*(_seen(offer_id, now) for offer_id in OFFERS))
        memory.record_seen(_seen("excluded-1", now, excluded_under="fingerprint"))
        memory.set_cursor("free_work", now)
        memory.set_cursor("codeur", now)
        store.put((PROFILE_KEY, "collected_with"), "free_work", {"profile": "fingerprint"})
        store.put((PROFILE_KEY, "triage_summary"), "last", {"summary": "synthetic"})


def _memory(database_url: str) -> dict[str, set[str]]:
    """The keys memory holds, by kind."""
    held: dict[str, set[str]] = {}
    with open_postgres_store(database_url) as store:
        for item in store.search((PROFILE_KEY,), limit=1000):
            held.setdefault(item.namespace[1], set()).add(item.key)
    return held


def _offers(database_url: str) -> set[str]:
    with psycopg.connect(database_url) as connection:
        return {row[0] for row in connection.execute("select offer_id from app.offers")}


def _runs(database_url: str) -> int:
    with psycopg.connect(database_url) as connection:
        row = connection.execute("select count(*) from app.runs").fetchone()
    assert row is not None
    return int(row[0])


def test_the_offers_stored_are_counted_by_tab_whatever_their_score(
    database_url: str, profile: Profile
) -> None:
    _fill(database_url, profile)
    stored = read_stored_offers(database_url, ARCHIVE_AFTER_DAYS)
    assert stored.counts == {
        "to_review": 2,
        "interested": 1,
        "applied": 0,
        "dismissed": 1,
        "archived": 1,
    }
    assert stored.first_run is False  # the sources have read


def test_deleting_some_tabs_forgets_their_offers_and_every_cursor(
    database_url: str, profile: Profile
) -> None:
    _fill(database_url, profile)

    stored = delete_offers(database_url, ["to_review", "archived"], ARCHIVE_AFTER_DAYS)

    assert _offers(database_url) == {"interested-1", "dismissed-1"}
    assert stored.counts["to_review"] == stored.counts["archived"] == 0
    assert stored.counts["interested"] == stored.counts["dismissed"] == 1
    assert stored.first_run is True  # no cursor left: the next run reads back its days
    memory = _memory(database_url)
    # The offers left, and the one a run excluded, stay known; the deleted ones are not.
    assert memory["seen_offers"] == {"interested-1", "dismissed-1", "excluded-1"}
    assert memory["seen_keys"] == {
        f"{kind}:{offer_id}"
        for offer_id in ("interested-1", "dismissed-1", "excluded-1")
        for kind in ("url", "title")
    }
    assert "source_cursors" not in memory
    assert memory["collected_with"] == {"free_work"}
    assert memory["triage_summary"] == {"last"}
    assert _runs(database_url) == 2  # the history stays


def test_deleting_every_offer_forgets_the_whole_memory_and_keeps_the_history(
    database_url: str, profile: Profile
) -> None:
    _fill(database_url, profile)

    stored = delete_offers(
        database_url, ["to_review", "interested", "dismissed", "archived"], ARCHIVE_AFTER_DAYS
    )

    assert _offers(database_url) == set()
    assert set(stored.counts.values()) == {0}
    assert stored.first_run is True
    assert _memory(database_url) == {}
    assert _runs(database_url) == 2
    assert PostgresParameterStore(database_url).has_profile()


def test_a_run_going_leaves_everything_as_it_was(database_url: str, profile: Profile) -> None:
    _fill(database_url, profile)
    with hold_run_lock(PROFILE_KEY) as held:  # as a run of another process holds it
        assert held
        with pytest.raises(RunGoingError):
            delete_offers(database_url, ["to_review"], ARCHIVE_AFTER_DAYS)
    assert _offers(database_url) == set(OFFERS)
    assert "source_cursors" in _memory(database_url)


def test_before_any_run_nothing_is_stored_and_the_next_run_is_the_first(
    database_url: str,
) -> None:
    # As on a database no run ever opened: no LangGraph table yet. Their setup creates them again
    # at the next test's first use.
    with psycopg.connect(database_url) as connection:
        for (table,) in connection.execute(
            "select tablename from pg_tables where schemaname = 'langgraph'"
        ).fetchall():
            connection.execute(f"drop table langgraph.{table} cascade")

    stored = delete_offers(database_url, ["to_review"], ARCHIVE_AFTER_DAYS)

    assert set(stored.counts.values()) == {0}
    assert stored.first_run is True


def test_the_routes_count_and_delete_signed_in(database_url: str, profile: Profile) -> None:
    _fill(database_url, profile)
    parameters = PostgresParameterStore(database_url)
    client = TestClient(create_app(api_services(parameters, inbox=PostgresInbox(database_url))))
    headers = sign_in_headers()

    stored = client.get("/stored-offers", headers=headers)
    assert stored.status_code == 200
    assert stored.json()["counts"]["to_review"] == 2
    assert client.delete("/stored-offers", headers=headers).status_code == 422  # no tab
    with hold_run_lock(PROFILE_KEY):
        refused = client.delete("/stored-offers", params={"tab": "to_review"}, headers=headers)
    assert refused.status_code == 409
    deleted = client.delete(
        "/stored-offers", params={"tab": ["to_review", "dismissed"]}, headers=headers
    )
    assert deleted.status_code == 200
    assert deleted.json() == {
        "counts": {"to_review": 0, "interested": 1, "applied": 0, "dismissed": 0, "archived": 1},
        "first_run": True,
    }
