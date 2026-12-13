"""PostgresParameterStore against the test database (docs/database.md); skipped without one.

The app has one user, so the store reads and writes the one row of `app.profile` and of
`app.settings`; each test starts from an empty database (the `database_url` fixture).
"""

import copy
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest

from indijobhunter.config import settings as settings_module
from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.keywords import KeywordsProposal
from indijobhunter.config.parameter_store import ProfileNotFoundError
from indijobhunter.config.postgres_parameter_store import PostgresParameterStore
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings, default_settings

pytestmark = pytest.mark.database


@pytest.fixture
def store(database_url: str) -> PostgresParameterStore:
    return PostgresParameterStore(database_url)


def _stored_overrides(database_url: str) -> Any:
    with psycopg.connect(database_url) as connection:
        row = connection.execute("select overrides from app.settings").fetchone()
    return None if row is None else row[0]


LINKEDIN_OFF = {"sources": {"linkedin": {"enabled": False}}}


def test_a_saved_profile_reads_back(store: PostgresParameterStore, profile: Profile) -> None:
    assert not store.has_profile()
    with pytest.raises(ProfileNotFoundError):  # before the onboarding
        store.load_profile()
    with pytest.raises(ProfileNotFoundError):  # nor a run
        store.load_run_parameters()
    store.save_profile(profile)
    assert store.load_profile() == profile
    assert store.has_profile()


def test_saving_again_replaces_the_one_profile(
    store: PostgresParameterStore, profile: Profile, database_url: str
) -> None:
    store.save_profile(profile)
    changed = profile.model_copy(update={"min_project_budget": 4000})
    store.save_profile(changed)
    assert store.load_profile().min_project_budget == 4000
    with psycopg.connect(database_url) as connection:
        row = connection.execute("select count(*) from app.profile").fetchone()
    assert row == (1,)


def test_search_keywords_belong_to_the_profile(
    store: PostgresParameterStore, profile: Profile
) -> None:
    # Before the onboarding, there is no profile to hold them.
    with pytest.raises(ProfileNotFoundError):
        store.save_search_keywords(["RAG"])
    with pytest.raises(ProfileNotFoundError):
        store.load_search_keywords()
    store.save_profile(profile)
    assert store.load_search_keywords() is None
    store.save_search_keywords([" RAG ", "LangGraph"])
    assert store.load_search_keywords() == ["RAG", "LangGraph"]
    with pytest.raises(ConfigError):
        store.save_search_keywords(["RAG", "rag"])
    store.save_profile(profile)  # the profile saved again keeps its keywords
    assert store.load_search_keywords() == ["RAG", "LangGraph"]


def test_the_onboarding_step_and_the_keyword_proposal_belong_to_the_profile(
    store: PostgresParameterStore, profile: Profile, database_url: str
) -> None:
    proposal = KeywordsProposal(
        keywords=["RAG"], title_exclusions=["Stage"], looking_for="- Agents", avoid=""
    )
    with pytest.raises(ProfileNotFoundError):
        store.save_onboarding_step("criteria")
    with pytest.raises(ProfileNotFoundError):
        store.save_keywords_proposal(proposal)
    store.save_profile(profile, onboarding_step="criteria")
    assert store.load_onboarding_step() == "criteria"  # written with the new profile
    assert store.load_keywords_proposal() is None
    store.save_onboarding_step("keywords")
    store.save_keywords_proposal(proposal)
    store.save_profile(profile, onboarding_step="criteria")  # saving it again keeps both
    assert store.load_onboarding_step() == "keywords"
    assert store.load_keywords_proposal() == proposal
    store.save_onboarding_step(None)
    store.save_keywords_proposal(None)
    assert (store.load_onboarding_step(), store.load_keywords_proposal()) == (None, None)
    # The proposal is a JSON object, never another value.
    with psycopg.connect(database_url) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute("update app.profile set keywords_proposal = '[]'")
    # The column takes only the steps' names.
    with psycopg.connect(database_url) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute("update app.profile set onboarding_step = 'inbox'")


def test_the_settings_are_the_defaults_until_the_user_changes_them(
    store: PostgresParameterStore, database_url: str
) -> None:
    assert _stored_overrides(database_url) is None
    # The API adds its database's output to each run itself: no output of the settings' own.
    assert store.load_settings() == default_settings().model_copy(update={"sinks": []})


def test_only_what_differs_from_the_defaults_is_stored_and_applies_to_the_runs(
    store: PostgresParameterStore, profile: Profile, database_url: str
) -> None:
    store.save_profile(profile)
    store.change_settings({**LINKEDIN_OFF, "min_score_shown": 60})
    assert _stored_overrides(database_url) == {
        "sources": {"linkedin": {"enabled": False}},
        "min_score_shown": 60,
    }
    parameters = store.load_run_parameters()
    assert parameters.settings.sources["linkedin"]["enabled"] is False
    assert parameters.settings.sources["linkedin"] == {"enabled": False}  # options: the module's
    assert parameters.settings.min_score_shown == 60
    assert parameters.settings_source == Path("settings")
    assert parameters.profile == profile
    store.change_settings({"time_zone": "Europe/Paris"})
    assert store.load_settings().time_zone == "Europe/Paris"
    assert store.load_settings().min_score_shown == 60  # the rest kept


def test_the_daily_run_s_first_day_is_drawn_when_switched_on_never_sent(
    store: PostgresParameterStore, database_url: str
) -> None:
    store.change_settings({"daily_run_enabled": True, "time_zone": "Europe/Paris"})
    first_day = store.load_settings().daily_run_due_from
    # Today or tomorrow, as the time of the switch falls before or after 07:00 in Paris.
    today = datetime.now(ZoneInfo("Europe/Paris")).date()
    assert first_day in (today, today + timedelta(days=1))
    assert _stored_overrides(database_url)["daily_run_due_from"] == first_day.isoformat()

    with pytest.raises(ConfigError) as refused:
        store.change_settings({"daily_run_due_from": "2020-01-01"})
    assert [issue.field for issue in refused.value.issues] == ["daily_run_due_from"]
    assert store.load_settings().daily_run_due_from == first_day

    store.change_settings({"daily_run_enabled": False})
    assert store.load_settings().daily_run_due_from is None
    assert "daily_run_due_from" not in (_stored_overrides(database_url) or {})


def test_the_deployment_s_outputs_are_neither_stored_nor_read(
    store: PostgresParameterStore, database_url: str
) -> None:
    changes = {
        "output_dir": "/elsewhere",
        "sinks": ["console"],
        "min_score_shown": 60,
    }
    with pytest.raises(ConfigError) as refused:
        store.change_settings(changes)
    assert {issue.field for issue in refused.value.issues} == {"output_dir", "sinks"}
    assert _stored_overrides(database_url) is None  # nothing saved, not even the valid change
    with psycopg.connect(database_url) as connection:
        connection.execute("""update app.settings set overrides = '{"sinks": ["json_files"]}'""")
    assert store.load_settings().sinks == []


def test_a_default_changed_in_the_code_reaches_the_stored_settings(
    store: PostgresParameterStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.change_settings(LINKEDIN_OFF)
    defaults = copy.deepcopy(settings_module._defaults_data())
    defaults["sources"]["linkedin"]["max_detail_requests"] = 100
    defaults["models"]["extract"]["model"] = "another/model"
    monkeypatch.setattr(settings_module, "_defaults_data", lambda: defaults)
    settings = store.load_settings()
    assert settings.sources["linkedin"] == {
        **defaults["sources"]["linkedin"],
        "enabled": False,  # the user's own
    }
    assert settings.models["extract"].model == "another/model"


def test_two_changes_at_once_both_apply(store: PostgresParameterStore, database_url: str) -> None:
    store.change_settings({"min_score_shown": 60})
    with psycopg.connect(database_url) as connection:
        # Another change holds the row: this one waits for it, then applies over it.
        connection.execute("select overrides from app.settings for update")
        changing = threading.Thread(target=store.change_settings, args=({"archive_after_days": 3},))
        changing.start()
        changing.join(timeout=0.5)
        assert changing.is_alive()
        connection.execute(
            """update app.settings set overrides = overrides || '{"time_zone": "Europe/Paris"}'"""
        )
    changing.join(timeout=10)
    assert _stored_overrides(database_url) == {
        "min_score_shown": 60,
        "time_zone": "Europe/Paris",
        "archive_after_days": 3,
    }


def test_a_source_s_option_at_its_module_s_default_is_not_stored(
    store: PostgresParameterStore, database_url: str
) -> None:
    store.change_settings({"sources": {"linkedin": {"max_detail_requests": 100}}})
    store.change_settings({"sources": {"linkedin": {"max_detail_requests": 200}}})
    assert _stored_overrides(database_url) == {}


def test_a_change_its_check_refuses_keeps_nothing(
    store: PostgresParameterStore, database_url: str
) -> None:
    store.change_settings({"min_score_shown": 60})

    def refuse(settings: Settings) -> None:
        raise ConfigError(Path("settings"), [ConfigIssue(field="sources", message="no")])

    with pytest.raises(ConfigError):
        store.change_settings({"archive_after_days": 3}, check=refuse)
    assert _stored_overrides(database_url) == {"min_score_shown": 60}


def test_settings_changed_in_the_database_are_checked_when_read(
    store: PostgresParameterStore, database_url: str
) -> None:
    with psycopg.connect(database_url) as connection:
        connection.execute(
            """insert into app.settings (overrides) values ('{"min_score_shown": 20}')"""
        )
    with pytest.raises(ConfigError) as caught:
        store.load_settings()
    assert [issue.field for issue in caught.value.issues] == ["min_score_shown"]
    assert caught.value.source == Path("settings")


def test_a_profile_changed_in_the_database_is_checked_when_read(
    store: PostgresParameterStore, profile: Profile, database_url: str
) -> None:
    store.save_profile(profile)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            """update app.profile set profile = profile || '{"min_project_budget": "a lot"}'"""
        )
    with pytest.raises(ConfigError) as caught:
        store.load_profile()
    assert [issue.field for issue in caught.value.issues] == ["min_project_budget"]


def _insert_offer(
    connection: psycopg.Connection,
    run_id: UUID,
    offer_id: str,
    status: str,
    *,
    days_ago: int,
    reason: str | None = None,
) -> None:
    offer = {
        "title": f"Offer {offer_id}",
        "extracted": {"client": "Acme", "stack": ["Python", "n8n"]},
        "score": {"justification": "A close fit."},
    }
    connection.execute(
        """
        insert into app.offers (offer_id, offer, score, published_at, first_run_id, last_run_id,
                                tracking_status, tracking_reason, tracking_note,
                                tracking_updated_at)
        values (%s, %s, 70, now(), %s, %s, %s, %s, %s,
                case when %s = 'to_review' then null else now() - make_interval(days => %s) end)
        """,
        (
            offer_id,
            psycopg.types.json.Jsonb(offer),
            run_id,
            run_id,
            status,
            reason,
            "my own words" if reason else None,
            status,
            days_ago,
        ),
    )


def test_the_recent_triage_is_the_users_decisions_of_the_window_newest_first(
    store: PostgresParameterStore, profile: Profile, database_url: str
) -> None:
    store.save_profile(profile)
    with psycopg.connect(database_url) as connection:
        run_id = uuid4()
        connection.execute(
            "insert into app.runs (run_id, trigger, state, started_at)"
            " values (%s, 'manual', 'completed', now())",
            (run_id,),
        )
        _insert_offer(connection, run_id, "kept", "interested", days_ago=1)
        _insert_offer(connection, run_id, "out", "dismissed", days_ago=2, reason="trade")
        _insert_offer(connection, run_id, "old", "applied", days_ago=30)
        _insert_offer(connection, run_id, "undecided", "to_review", days_ago=0)

    triage = store.load_run_parameters().recent_triage
    assert [(d.offer_id, d.decision, d.reason) for d in triage] == [
        ("kept", "interested", None),
        ("out", "dismissed", "trade"),
    ]
    assert triage[1].note == "my own words"
    assert (triage[0].title, triage[0].client, triage[0].stack) == (
        "Offer kept",
        "Acme",
        ["Python", "n8n"],
    )
    assert (triage[0].score, triage[0].score_reason) == (70, "A close fit.")
    assert store.load_recent_triage() == triage
