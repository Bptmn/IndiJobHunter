"""The demo's data written to the test database (docs/database.md; skipped without one): it fits
the current schema, as the inbox and History read it back, and writing it again replaces whatever
visitors changed."""

import pytest

from indijobhunter.api.data_reset import delete_all_data
from indijobhunter.api.demo import holds_data_a_demo_did_not_write, reset_demo
from indijobhunter.api.demo_data import (
    DEMO_DECISIONS,
    DEMO_DRAFTS,
    DEMO_KEYWORDS,
    DEMO_PROFILE,
    DEMO_RUNS,
)
from indijobhunter.api.offer_deletion import read_stored_offers
from indijobhunter.config.postgres_parameter_store import PostgresParameterStore
from indijobhunter.config.profile import Profile
from indijobhunter.reporting.inbox import InboxFilters, InboxOffer, PostgresInbox

pytestmark = pytest.mark.database

ALL_STATUSES = ["to_review", "interested", "applied", "dismissed"]


def _inbox(database_url: str) -> list[InboxOffer]:
    """Every current offer, as the inbox lists them in UTC (one page holds them all)."""
    inbox = PostgresInbox(database_url).list_offers(
        ALL_STATUSES, InboxFilters(), archive_after_days=30, time_zone="UTC"
    )
    assert len(inbox.offers) == inbox.total
    return inbox.offers


def test_the_demo_fills_the_inbox_and_history_on_the_current_schema(database_url: str) -> None:
    reset_demo(database_url)

    parameters = PostgresParameterStore(database_url)
    assert parameters.load_profile() == DEMO_PROFILE
    assert parameters.load_search_keywords() == DEMO_KEYWORDS
    history = PostgresInbox(database_url).list_run_history()
    assert [run.state for run in history] == ["completed"] * len(DEMO_RUNS)
    assert all(run.summary is not None and run.summary.total_cost_usd for run in history)

    offers = _inbox(database_url)
    assert len(offers) == sum(len(run.offers) for run in DEMO_RUNS)
    statuses = [offer.tracking for offer in offers]
    for status in ("interested", "applied", "dismissed"):
        expected = sum(1 for decision in DEMO_DECISIONS if decision.status == status)
        assert statuses.count(status) == expected
    # The latest run's offers stay to review, the morning's news.
    assert statuses.count("to_review") >= len(DEMO_RUNS[-1].offers)
    # The draft of an application shows on its offer.
    inbox = PostgresInbox(database_url)
    with_draft = [
        detail
        for offer in offers
        if (detail := inbox.read_offer(offer.offer_id, archive_after_days=30, time_zone="UTC"))
        and detail.application_draft is not None
    ]
    assert sorted(d.offer.candidate.native_id for d in with_draft) == sorted(
        d.native_id for d in DEMO_DRAFTS
    )
    # A draft answers the questions of its offer's site, one by one.
    for detail in with_draft:
        questions = detail.offer.candidate.facts.application_questions
        assert detail.application_draft is not None
        assert [a.question for a in detail.application_draft.answers] == [q.text for q in questions]
    # Every source knows where it would start again: the inbox offers no first run.
    assert read_stored_offers(database_url, archive_after_days=30).first_run is False


def test_a_demo_refuses_only_a_database_holding_data_it_did_not_write(
    database_url: str, profile: Profile
) -> None:
    assert holds_data_a_demo_did_not_write(database_url) is False  # empty
    reset_demo(database_url)
    PostgresParameterStore(database_url).save_search_keywords(["a visitor's keyword"])
    assert holds_data_a_demo_did_not_write(database_url) is False  # the demo's, changed
    delete_all_data(database_url)
    PostgresParameterStore(database_url).save_profile(profile)
    assert holds_data_a_demo_did_not_write(database_url) is True  # someone's own


def test_writing_the_demo_again_replaces_what_visitors_changed(database_url: str) -> None:
    reset_demo(database_url)
    parameters = PostgresParameterStore(database_url)
    parameters.save_search_keywords(["a visitor's keyword"])
    parameters.change_settings({"time_zone": "Europe/Paris", "daily_run_enabled": True})
    before = [(offer.title, offer.tracking) for offer in _inbox(database_url)]
    to_review = next(o for o in _inbox(database_url) if o.tracking == "to_review")
    PostgresInbox(database_url).save_tracking(to_review.offer_id, "dismissed", None, "other")

    reset_demo(database_url)

    assert parameters.load_search_keywords() == DEMO_KEYWORDS
    settings = parameters.load_settings()
    assert (settings.time_zone, settings.daily_run_enabled) == (None, False)
    assert [(offer.title, offer.tracking) for offer in _inbox(database_url)] == before
    assert len(PostgresInbox(database_url).list_run_history()) == len(DEMO_RUNS)
