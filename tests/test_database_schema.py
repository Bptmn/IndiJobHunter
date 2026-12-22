"""The app's schema on the test database (docs/database.md; skipped without one): the constraints
of `src/indijobhunter/database/migrations/`, checked with SQL straight to the tables, below the
code that writes them, and the migrations applied once each.

The profile and the settings are one row each, as the app has one user; a run is in one of
its states, and keeps a cost of its own only when stopped; an offer's score, tracking status,
reason, note and archive hold together, and its runs exist.
"""

import shutil
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

import indijobhunter.database
from indijobhunter.analysis.application_draft import MAX_DRAFT_CHARS
from indijobhunter.config.profile import Profile, load_profile
from indijobhunter.config.settings import settings_from
from indijobhunter.database import DatabaseNewerThanCodeError, apply_migrations, migrations
from indijobhunter.domain.items import ExtractedOffer, MissionDuration, RemotePolicy, WorkMode
from indijobhunter.domain.triage import DismissalReason
from indijobhunter.memory import SeenOffer
from indijobhunter.memory_backends import open_postgres_store
from indijobhunter.reporting.inbox import MAX_NOTE_CHARS, ApplicationDraft, TrackingStatus
from indijobhunter.sinks.postgres_results import RunTrigger, StoredRunState

pytestmark = pytest.mark.database

EXAMPLE_PROFILE_PATH = Path(__file__).parent.parent / "profiles" / "example.profile.yaml"


def _values(literal: object) -> tuple[str, ...]:
    """The values of a `Literal` type, or of a union of them."""
    return tuple(
        value
        for member in get_args(literal)
        for value in (_values(member) if get_args(member) else (member,))
    )


# The values the code writes, read from its types: a value added to a type without the migration
# that lets its column take it fails here rather than as a refused write in production.
RUN_STATES = _values(StoredRunState)
RUN_TRIGGERS = _values(RunTrigger)
TRACKING_STATUSES = _values(TrackingStatus)
DISMISSAL_REASONS = _values(DismissalReason)


def _execute(conninfo: str, query: str, *params: object) -> list[tuple[Any, ...]]:
    """Run `query` in a transaction of its own, so a refused statement leaves the database as it
    was for the next one; return its rows."""
    with psycopg.connect(conninfo) as connection:
        cursor = connection.execute(query, params or None)
        return cursor.fetchall() if cursor.description else []


def _insert_run(conninfo: str, state: str = "completed", **columns: object) -> UUID:
    run_id = uuid4()
    values = {"run_id": run_id, "trigger": "manual", "state": state, **columns}
    names = ", ".join(values)
    placeholders = ", ".join(["%s"] * len(values))
    _execute(
        conninfo,
        f"insert into app.runs ({names}, started_at) values ({placeholders}, now())",
        *values.values(),
    )
    return run_id


def _insert_offer(
    conninfo: str, run_id: UUID, offer_id: str = "offer-1", **columns: object
) -> None:
    values = {
        "offer_id": offer_id,
        "offer": "{}",
        "score": 86,
        "first_run_id": run_id,
        "last_run_id": run_id,
        **columns,
    }
    names = ", ".join(values)
    placeholders = ", ".join(["%s"] * len(values))
    _execute(
        conninfo,
        f"insert into app.offers ({names}, published_at) values ({placeholders}, now())",
        *values.values(),
    )


# Parameters ---------------------------------------------------------------------------------------


# Each table with its JSON column.
@pytest.mark.parametrize(("table", "column"), [("profile", "profile"), ("settings", "overrides")])
def test_the_profile_and_the_settings_hold_one_row_at_most(
    database_url: str, table: str, column: str
) -> None:
    _execute(database_url, f"insert into app.{table} ({column}) values ('{{}}')")
    with pytest.raises(errors.UniqueViolation):
        _execute(database_url, f"insert into app.{table} ({column}) values ('{{}}')")
    with pytest.raises(errors.CheckViolation):
        _execute(
            database_url, f"insert into app.{table} (only_row, {column}) values (false, '{{}}')"
        )
    assert _execute(database_url, f"select count(*) from app.{table}") == [(1,)]


def test_the_parameters_are_json_of_their_shape(database_url: str) -> None:
    with pytest.raises(errors.NotNullViolation):
        _execute(database_url, "insert into app.profile (profile) values (null)")
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "insert into app.profile (profile) values ('[]')")
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "insert into app.settings (overrides) values ('[]')")
    _execute(database_url, "insert into app.settings default values")
    assert _execute(database_url, "select overrides from app.settings") == [({},)]

    _execute(database_url, "insert into app.profile (profile) values ('{}')")
    assert _execute(database_url, "select search_keywords from app.profile") == [(None,)]
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, """update app.profile set search_keywords = '"IA"'""")
    _execute(database_url, """update app.profile set search_keywords = '["IA"]'""")
    assert _execute(database_url, "select search_keywords from app.profile") == [(["IA"],)]


# Runs ---------------------------------------------------------------------------------------------


def test_a_run_is_in_one_of_its_states_with_one_of_its_triggers(database_url: str) -> None:
    for state in RUN_STATES:
        _insert_run(database_url, state)
    for trigger in RUN_TRIGGERS:
        _insert_run(database_url, trigger=trigger)
    with pytest.raises(errors.CheckViolation):
        _insert_run(database_url, "queued")
    with pytest.raises(errors.CheckViolation):
        _insert_run(database_url, trigger="weekly")
    count = len(RUN_STATES) + len(RUN_TRIGGERS)
    assert _execute(database_url, "select count(*) from app.runs") == [(count,)]


def test_only_a_stopped_run_keeps_a_cost_of_its_own_never_below_zero(database_url: str) -> None:
    _insert_run(database_url, "stopped", cost_usd=0.0123)
    _insert_run(database_url, "stopped", cost_usd=0)
    # A completed run carries its cost in its summary.
    with pytest.raises(errors.CheckViolation):
        _insert_run(database_url, "completed", cost_usd=0.5)
    with pytest.raises(errors.CheckViolation):
        _insert_run(database_url, "stopped", cost_usd=-0.01)


def test_a_run_starts_with_no_resume_and_never_a_negative_count(database_url: str) -> None:
    run_id = _insert_run(database_url, "running")
    assert _execute(database_url, "select resumes from app.runs") == [(0,)]
    _execute(database_url, "update app.runs set resumes = resumes + 1 where run_id = %s", run_id)
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "update app.runs set resumes = -1 where run_id = %s", run_id)
    assert _execute(database_url, "select resumes from app.runs") == [(1,)]


# Offers -------------------------------------------------------------------------------------------


@pytest.fixture
def run_id(database_url: str) -> UUID:
    """A run, which the offers of a test name as theirs."""
    return _insert_run(database_url)


def test_an_offer_is_a_json_object_scored_from_0_to_100(database_url: str, run_id: UUID) -> None:
    _insert_offer(database_url, run_id, "lowest", score=0)
    _insert_offer(database_url, run_id, "highest", score=100)
    for score in (-1, 101):
        with pytest.raises(errors.CheckViolation):
            _insert_offer(database_url, run_id, "out-of-range", score=score)
    with pytest.raises(errors.NotNullViolation):
        _insert_offer(database_url, run_id, "unscored", score=None)
    with pytest.raises(errors.CheckViolation):
        _insert_offer(database_url, run_id, "a-list", offer="[]")


def test_an_offer_is_to_review_and_unopened_until_its_user_decides(
    database_url: str, run_id: UUID
) -> None:
    _insert_offer(database_url, run_id)
    assert _execute(
        database_url,
        "select tracking_status, tracking_updated_at, opened_at, archived_at from app.offers",
    ) == [("to_review", None, None, None)]
    for status in TRACKING_STATUSES:
        _execute(database_url, "update app.offers set tracking_status = %s", status)
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "update app.offers set tracking_status = 'maybe'")


def test_a_note_is_as_long_as_the_api_takes_at_most(database_url: str, run_id: UUID) -> None:
    _insert_offer(database_url, run_id)
    note = "update app.offers set tracking_note = repeat('x', %s)"
    _execute(database_url, note, MAX_NOTE_CHARS)
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, note, MAX_NOTE_CHARS + 1)


def test_an_application_draft_is_kept_whole_and_as_long_as_the_api_takes_at_most(
    database_url: str, run_id: UUID
) -> None:
    _insert_offer(database_url, run_id)
    draft = """
        update app.offers set application_draft = repeat('x', %s),
          application_draft_gaps = '[]', application_draft_answers = '[]',
          application_draft_updated_at = now()
    """
    _execute(database_url, draft, MAX_DRAFT_CHARS)
    for length in (0, MAX_DRAFT_CHARS + 1):
        with pytest.raises(errors.CheckViolation):
            _execute(database_url, draft, length)
    # Its text, its gaps, its answers and when it was saved go together.
    for partial in (
        "application_draft = null",
        "application_draft_gaps = null",
        "application_draft_answers = null",
        "application_draft_updated_at = null",
    ):
        with pytest.raises(errors.CheckViolation):
            _execute(database_url, f"update app.offers set {partial}")
    for not_a_list in ("application_draft_gaps = '{}'", "application_draft_answers = '{}'"):
        with pytest.raises(errors.CheckViolation):
            _execute(database_url, f"update app.offers set {not_a_list}")


def test_a_draft_kept_before_the_answers_gets_none(database_url: str, run_id: UUID) -> None:
    """`0011` gives each draft kept before it an empty list of answers, as a draft written by hand,
    which the code then reads; an offer without a draft keeps none."""
    migration = next(path for path in migrations() if path.name.startswith("0011_"))
    # The table as the migrations before it left it, a draft kept on one offer of two.
    _execute(
        database_url,
        "alter table app.offers drop constraint offers_application_draft_answers_whole_check,"
        " drop column application_draft_answers",
    )
    _insert_offer(database_url, run_id, offer_id="drafted")
    _insert_offer(database_url, run_id, offer_id="bare")
    _execute(
        database_url,
        """
        update app.offers set application_draft = 'Hello', application_draft_gaps = '["Go"]',
          application_draft_updated_at = now()
        where offer_id = 'drafted'
        """,
    )
    _execute(database_url, migration.read_text())
    rows = _execute(
        database_url,
        "select offer_id, application_draft_answers from app.offers order by offer_id",
    )
    assert rows == [("bare", None), ("drafted", [])]
    [(text, gaps, answers, updated_at)] = _execute(
        database_url,
        "select application_draft, application_draft_gaps, application_draft_answers,"
        " application_draft_updated_at from app.offers where offer_id = 'drafted'",
    )
    draft = ApplicationDraft(text=text, gaps=gaps, answers=answers, updated_at=updated_at)
    assert (draft.gaps, draft.answers) == (["Go"], [])  # the shape the code reads


def test_only_a_dismissed_offer_has_a_reason_one_of_those_offered(
    database_url: str, run_id: UUID
) -> None:
    _insert_offer(database_url, run_id)
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "update app.offers set tracking_reason = 'rate'")
    for reason in DISMISSAL_REASONS:
        _execute(
            database_url,
            "update app.offers set tracking_status = 'dismissed', tracking_reason = %s",
            reason,
        )
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "update app.offers set tracking_reason = 'boring'")
    # The reason goes with the dismissal: another status keeps none.
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "update app.offers set tracking_status = 'interested'")


def test_only_an_application_is_archived_by_hand(database_url: str, run_id: UUID) -> None:
    _insert_offer(database_url, run_id)
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "update app.offers set archived_at = now()")
    _execute(database_url, "update app.offers set tracking_status = 'applied', archived_at = now()")
    # Its status changed, an offer leaves the archive kept by hand.
    with pytest.raises(errors.CheckViolation):
        _execute(database_url, "update app.offers set tracking_status = 'interested'")


def test_an_offers_runs_exist(database_url: str, run_id: UUID) -> None:
    with pytest.raises(errors.ForeignKeyViolation):
        _insert_offer(database_url, run_id, first_run_id=uuid4())
    with pytest.raises(errors.ForeignKeyViolation):
        _insert_offer(database_url, run_id, last_run_id=uuid4())
    _insert_offer(database_url, run_id)
    # Nor does a run go while an offer names it.
    with pytest.raises(errors.ForeignKeyViolation):
        _execute(database_url, "delete from app.runs where run_id = %s", run_id)


# The schema as a whole ----------------------------------------------------------------------------


def test_every_foreign_key_of_app_has_an_index_that_starts_with_its_columns(
    database_url: str,
) -> None:
    # Postgres indexes the referenced key, never the referencing one: without an index, a run's
    # offers and a run's deletion each read the whole table.
    unindexed = _execute(
        database_url,
        """
        select c.conname from pg_constraint c
        where c.contype = 'f' and c.connamespace = 'app'::regnamespace
          and not exists (
            select from pg_index i
            where i.indrelid = c.conrelid
              and (select array_agg(k order by ord)
                   from unnest(i.indkey::int2[]) with ordinality as u(k, ord)
                   where ord <= cardinality(c.conkey)) = c.conkey)
        """,
    )
    assert unindexed == []
    foreign_keys = _execute(
        database_url,
        "select count(*) from pg_constraint"
        " where contype = 'f' and connamespace = 'app'::regnamespace",
    )
    assert foreign_keys == [(2,)]  # an offer's first and last runs: the check above has keys


def test_each_migration_applies_once(database_url: str) -> None:
    assert apply_migrations(database_url) == []  # the session applied them already
    applied = _execute(database_url, "select name from public.schema_migrations order by name")
    assert [name for (name,) in applied] == [path.name for path in migrations()]
    assert applied[0] == ("0001_schema.sql",)


def test_memory_s_records_get_the_profile_that_excluded_them(database_url: str) -> None:
    """`0003` gives each offer memory saw before it a verdict: none for an offer the inbox holds
    (qualified), a value no profile's fingerprint equals for any other, which the next run judges
    again; what the sources read with, in the former shape, goes. Run twice, it changes nothing."""
    migration = next(path for path in migrations() if path.name.startswith("0003_"))
    with open_postgres_store(database_url) as store:  # LangGraph's tables, as at an API's start
        store.put(("profile", "collected_keywords"), "free_work", {"keywords": ["RAG"]})
        for offer_id in ("kept", "excluded"):
            store.put(
                ("profile", "seen_offers"),
                offer_id,
                {
                    "offer_id": offer_id,
                    "keys": [f"native:free_work:{offer_id}"],
                    "title_norm": "ingenieur ia",
                    "client_norm": None,
                    "sources": ["free_work"],
                    "urls": [],
                    "first_seen_at": "2026-11-20T08:00:00+00:00",
                    "last_seen_at": "2026-11-20T08:00:00+00:00",
                },
            )
        _insert_offer(database_url, _insert_run(database_url), offer_id="kept")
        for _ in range(2):
            _execute(database_url, migration.read_text())

        def seen(offer_id: str) -> SeenOffer:
            item = store.get(("profile", "seen_offers"), offer_id)
            assert item is not None
            return SeenOffer.model_validate(item.value)  # the shape the code reads

        assert seen("kept").excluded_under is None
        excluded_under = seen("excluded").excluded_under
        assert excluded_under is not None and len(excluded_under) != 64  # no sha256: judged again
        assert store.get(("profile", "collected_keywords"), "free_work") is None


def test_the_settings_lose_how_far_back_a_first_run_read(database_url: str) -> None:
    """`0004` removes `first_run_lookback_days`, a setting no longer, from the settings stored, and
    keeps every other value, which the code then reads. Run twice, it changes nothing."""
    migration = next(path for path in migrations() if path.name.startswith("0004_"))
    stored = {"first_run_lookback_days": 3, "archive_after_days": 5}
    _execute(database_url, "insert into app.settings (overrides) values (%s)", Jsonb(stored))
    for _ in range(2):
        _execute(database_url, migration.read_text())
    [(overrides,)] = _execute(database_url, "select overrides from app.settings")
    assert overrides == {"archive_after_days": 5}
    assert settings_from(overrides).archive_after_days == 5  # the shape the code reads


def test_the_settings_lose_the_language_of_the_interface(database_url: str) -> None:
    """`0006` removes `language`, a setting no longer as the interface is in English only, from the
    settings stored, and keeps every other value, which the code then reads. Run twice, it changes
    nothing."""
    migration = next(path for path in migrations() if path.name.startswith("0006_"))
    stored = {"language": "fr", "time_zone": "Europe/Paris", "archive_after_days": 5}
    _execute(database_url, "insert into app.settings (overrides) values (%s)", Jsonb(stored))
    for _ in range(2):
        _execute(database_url, migration.read_text())
    [(overrides,)] = _execute(database_url, "select overrides from app.settings")
    assert overrides == {"time_zone": "Europe/Paris", "archive_after_days": 5}
    assert settings_from(overrides).time_zone == "Europe/Paris"  # the shape the code reads


def test_the_offers_keep_only_the_indexes_a_query_reads(database_url: str) -> None:
    """`0007` drops `offers_inbox_idx`, which no query reads; the offers keep their key and the
    indexes of their two runs. Run again, it changes nothing."""
    migration = next(path for path in migrations() if path.name.startswith("0007_"))
    _execute(database_url, migration.read_text())
    indexes = _execute(
        database_url,
        "select indexname from pg_indexes"
        " where schemaname = 'app' and tablename = 'offers' order by indexname",
    )
    assert [name for (name,) in indexes] == [
        "offers_first_run_idx",
        "offers_last_run_idx",
        "offers_pkey",
    ]


def test_the_profile_s_experiences_become_positions(database_url: str) -> None:
    """`0009` turns each experience stored as a free text into a position whose description is
    that text, whole, a blank one dropped, which the code then reads. Run twice, it changes
    nothing."""
    migration = next(path for path in migrations() if path.name.startswith("0009_"))
    stored = load_profile(EXAMPLE_PROFILE_PATH).model_dump(mode="json")
    description = "Data engineer, Acme\n- Moved the warehouse\n" + "x" * 558
    stored["identity"]["experiences"] = [f" {description} ", "  \n", "Second"]
    del stored["cv"]  # a profile saved before the CV's details
    _execute(database_url, "insert into app.profile (profile) values (%s)", Jsonb(stored))
    for _ in range(2):
        _execute(database_url, migration.read_text())
    [(profile,)] = _execute(database_url, "select profile from app.profile")
    assert profile["identity"]["experiences"] == [
        {"description": description},
        {"description": "Second"},
    ]
    positions = Profile.model_validate(profile).identity.experiences  # the shape the code reads
    assert [(p.role, p.description) for p in positions] == [("", description), ("", "Second")]


def test_a_profile_without_experiences_keeps_none(database_url: str) -> None:
    migration = next(path for path in migrations() if path.name.startswith("0009_"))
    stored = load_profile(EXAMPLE_PROFILE_PATH).model_dump(mode="json")
    stored["identity"]["experiences"] = []
    _execute(database_url, "insert into app.profile (profile) values (%s)", Jsonb(stored))
    _execute(database_url, migration.read_text())
    [(profile,)] = _execute(database_url, "select profile from app.profile")
    assert profile["identity"]["experiences"] == []


def test_an_offer_that_states_no_duration_becomes_long_unless_it_is_a_fixed_price(
    database_url: str,
) -> None:
    """`0012` takes as long, marked assumed, each stored offer the extraction read with no
    duration and no fixed price, as the code now does; a stated duration, a fixed-price project
    and an offer never read are left alone. Run twice, it changes nothing."""
    migration = next(path for path in migrations() if path.name.startswith("0012_"))

    def extracted_before(**fields: object) -> dict[str, Any]:
        # As the code stored it before: none of the fields this change adds.
        read = ExtractedOffer(work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN), **fields)
        stored = read.model_dump(mode="json")
        for added in ("duration_assumed", "days_a_week", "workload"):
            del stored[added]
        return stored

    run = _insert_run(database_url)
    rows = {
        "unstated": {"extracted": extracted_before(), "title": "Mission"},
        "stated": {"extracted": extracted_before(duration="intermediate", duration_months=3)},
        "fixed-price": {"extracted": extracted_before(budget_max=2000)},
        "never-read": {"extracted": None},
    }
    for offer_id, offer in rows.items():
        _insert_offer(database_url, run, offer_id=offer_id, offer=Jsonb(offer))
    for _ in range(2):
        _execute(database_url, migration.read_text())
    stored = dict(_execute(database_url, "select offer_id, offer from app.offers"))
    unstated = ExtractedOffer.model_validate(stored["unstated"]["extracted"])  # what the code reads
    assert unstated.duration is MissionDuration.LONG and unstated.duration_assumed
    assert stored["unstated"]["title"] == "Mission"
    assert stored["stated"]["extracted"] == rows["stated"]["extracted"]
    assert stored["fixed-price"]["extracted"] == rows["fixed-price"]["extracted"]
    assert stored["never-read"] == {"extracted": None}


def test_a_tailored_cv_is_kept_whole_with_its_date(database_url: str) -> None:
    _insert_offer(database_url, _insert_run(database_url))
    offer = "offer-1"
    with pytest.raises(errors.CheckViolation):
        _execute(
            database_url,
            "update app.offers set tailored_cv = '{}'::jsonb where offer_id = %s",
            offer,
        )
    with pytest.raises(errors.CheckViolation):
        _execute(
            database_url,
            "update app.offers set tailored_cv = '[]'::jsonb, tailored_cv_updated_at = now()"
            " where offer_id = %s",
            offer,
        )


def test_a_migration_that_fails_leaves_the_database_as_it_was(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "migrations"
    folder.mkdir()
    for path in migrations():
        shutil.copy(path, folder / path.name)
    (folder / "9999_broken.sql").write_text("create table app.half (id int); select 1 / 0;")
    monkeypatch.setattr(indijobhunter.database, "MIGRATIONS", folder)

    with pytest.raises(errors.DivisionByZero):
        apply_migrations(database_url)
    assert _execute(database_url, "select to_regclass('app.half')") == [(None,)]
    recorded = _execute(database_url, "select name from public.schema_migrations")
    assert ("9999_broken.sql",) not in recorded


def test_a_database_a_newer_version_updated_is_refused_before_anything_applies(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An older code on a database a newer version updated would run on a schema it does not
    know: it applies nothing, not even a migration it has and the database lacks."""
    folder = tmp_path / "migrations"
    folder.mkdir()
    for path in migrations():
        shutil.copy(path, folder / path.name)
    (folder / "9998_pending.sql").write_text("create table app.pending (id int);")
    monkeypatch.setattr(indijobhunter.database, "MIGRATIONS", folder)
    newer = "9999_from_a_newer_version.sql"
    _execute(database_url, "insert into public.schema_migrations (name) values (%s)", newer)
    try:
        with pytest.raises(DatabaseNewerThanCodeError) as refused:
            apply_migrations(database_url)
        assert refused.value.unknown == [newer]
        assert _execute(database_url, "select to_regclass('app.pending')") == [(None,)]
    finally:
        _execute(database_url, "delete from public.schema_migrations where name = %s", newer)


def test_a_migration_removed_before_the_publication_is_no_newer_version(database_url: str) -> None:
    removed = "0002_settings_without_upwork_apify.sql"  # as the databases of the time record it
    _execute(database_url, "insert into public.schema_migrations (name) values (%s)", removed)
    try:
        assert apply_migrations(database_url) == []
    finally:
        _execute(database_url, "delete from public.schema_migrations where name = %s", removed)


def test_the_public_schema_holds_only_the_record_of_the_migrations(database_url: str) -> None:
    tables = _execute(
        database_url,
        "select table_name from information_schema.tables where table_schema = 'public'",
    )
    assert tables == [("schema_migrations",)]
