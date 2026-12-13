"""The parameters in Postgres: the profile, its search keywords and the settings, one row each, as
the app has one user (docs/database.md); the profile's row also keeps where its onboarding stands
and the AI's last keyword proposal. Of the settings, only what differs from the defaults of
the code is stored (`config/settings.py`). JSON columns are validated by their models on the way in
and on the way out, as the files are.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.keywords import KeywordsProposal, SearchKeywordsList
from indijobhunter.config.loader import validate_config_data
from indijobhunter.config.onboarding import OnboardingStep
from indijobhunter.config.parameter_store import ProfileNotFoundError, RunParameters
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import (
    CLI_ONLY_SETTINGS,
    Settings,
    overrides_of,
    settings_from,
    settings_with_changes,
)
from indijobhunter.domain.triage import (
    MAX_TRIAGE_DECISIONS,
    TRIAGE_WINDOW_DAYS,
    TriageDecision,
)
from indijobhunter.sources.base import option_defaults

PROFILE_SOURCE = Path("profile")
KEYWORDS_SOURCE = Path("keywords")
KEYWORDS_PROPOSAL_SOURCE = Path("keywords_proposal")
SETTINGS_SOURCE = Path("settings")
# The API adds its own output to each run: the settings' outputs read as none.
NO_OUTPUTS: dict[str, Any] = {"sinks": []}
# The prefix of the runs' memory in the store: one profile, one memory.
PROFILE_KEY = "profile"


def _profile_of(stored: Any) -> Profile:
    return validate_config_data(PROFILE_SOURCE, Profile, stored)


def _keywords_of(stored: Any) -> list[str] | None:
    if stored is None:
        return None
    return validate_config_data(KEYWORDS_SOURCE, SearchKeywordsList, {"keywords": stored}).keywords


def _settings_of(row: tuple[Any, ...] | None) -> Settings:
    overrides = row[0] if row is not None else {}
    return settings_from(overrides, SETTINGS_SOURCE).model_copy(update=NO_OUTPUTS)


class PostgresParameterStore:
    """The `app` tables of `docs/database.md`.

    `conninfo` is the API's connection string; a connection is opened per call, which is enough for
    one user and a few calls a minute (the interface reads the settings and the profile on every
    page).
    """

    def __init__(self, conninfo: str) -> None:
        self.conninfo = conninfo

    def _fetch_one(self, query: str, params: tuple[Any, ...]) -> tuple[Any, ...] | None:
        with psycopg.connect(self.conninfo) as connection:
            return connection.execute(query, params).fetchone()

    def has_profile(self) -> bool:
        return self._fetch_one("select 1 from app.profile", ()) is not None

    def load_profile(self) -> Profile:
        row = self._fetch_one("select profile from app.profile", ())
        if row is None:
            raise ProfileNotFoundError
        return _profile_of(row[0])

    def save_profile(self, profile: Profile, onboarding_step: OnboardingStep | None = None) -> None:
        data = profile.model_dump(mode="json", exclude_unset=True)
        with psycopg.connect(self.conninfo) as connection:
            # One statement: a new profile never exists without the step its onboarding starts on.
            connection.execute(
                """
                insert into app.profile (profile, onboarding_step) values (%s, %s)
                on conflict (only_row) do update set profile = excluded.profile
                """,
                (Jsonb(data), onboarding_step),
            )

    def load_search_keywords(self) -> list[str] | None:
        row = self._fetch_one("select search_keywords from app.profile", ())
        if row is None:
            raise ProfileNotFoundError
        return _keywords_of(row[0])

    def save_search_keywords(self, keywords: list[str]) -> None:
        checked = validate_config_data(
            KEYWORDS_SOURCE, SearchKeywordsList, {"keywords": keywords}
        ).keywords
        row = self._fetch_one(
            "update app.profile set search_keywords = %s returning only_row", (Jsonb(checked),)
        )
        if row is None:
            raise ProfileNotFoundError

    def _update_profile_row(self, query: str, value: Any) -> None:
        """Run an update of the profile's row; `ProfileNotFoundError` before the profile exists."""
        row = self._fetch_one(query, (value,))
        if row is None:
            raise ProfileNotFoundError

    def load_onboarding_step(self) -> OnboardingStep | None:
        row = self._fetch_one("select onboarding_step from app.profile", ())
        if row is None:
            raise ProfileNotFoundError
        step: OnboardingStep | None = row[0]  # the column's check keeps it to the steps
        return step

    def save_onboarding_step(self, step: OnboardingStep | None) -> None:
        self._update_profile_row(
            "update app.profile set onboarding_step = %s returning only_row", step
        )

    def load_keywords_proposal(self) -> KeywordsProposal | None:
        row = self._fetch_one("select keywords_proposal from app.profile", ())
        if row is None:
            raise ProfileNotFoundError
        if row[0] is None:
            return None
        return validate_config_data(KEYWORDS_PROPOSAL_SOURCE, KeywordsProposal, row[0])

    def save_keywords_proposal(self, proposal: KeywordsProposal | None) -> None:
        stored = Jsonb(proposal.model_dump(mode="json")) if proposal is not None else None
        self._update_profile_row(
            "update app.profile set keywords_proposal = %s returning only_row", stored
        )

    def load_settings(self) -> Settings:
        return _settings_of(self._fetch_one("select overrides from app.settings", ()))

    def change_settings(
        self, changes: dict[str, Any], check: Callable[[Settings], None] | None = None
    ) -> Settings:
        # Where the runs' results go is the CLI's alone: the API's runs keep them in its
        # database. Refused rather than dropped, so the user is told.
        if fixed := sorted(set(changes) & set(CLI_ONLY_SETTINGS)):
            issues = [
                ConfigIssue(field=name, message="set in the CLI's file only") for name in fixed
            ]
            raise ConfigError(SETTINGS_SOURCE, issues)
        # One transaction on the one row, locked from its read to its write: two changes at once
        # (the time zone the interface saves and a setting) both apply, one after the other.
        with psycopg.connect(self.conninfo) as connection:
            connection.execute("insert into app.settings default values on conflict do nothing")
            row = connection.execute("select overrides from app.settings for update").fetchone()
            stored = _settings_of(row)
            settings = settings_with_changes(stored, changes, SETTINGS_SOURCE)
            if check is not None:
                check(settings)
            # Without the outputs the API adds itself (`NO_OUTPUTS`), unlike the defaults.
            overrides = {
                name: value
                for name, value in overrides_of(settings, option_defaults()).items()
                if name not in CLI_ONLY_SETTINGS
            }
            connection.execute("update app.settings set overrides = %s", (Jsonb(overrides),))
        # As `load_settings` reads them back.
        return settings_from(overrides, SETTINGS_SOURCE).model_copy(update=NO_OUTPUTS)

    def load_recent_triage(self) -> list[TriageDecision]:
        """The offers the user decided on in the last `TRIAGE_WINDOW_DAYS`, newest first, the
        newest `MAX_TRIAGE_DECISIONS` at most: interested, applied or dismissed, with the reason,
        the note, the title, client and stack of the offer, and its score with its justification."""
        with psycopg.connect(self.conninfo) as connection:
            return _read_recent_triage(connection)

    def load_run_parameters(self) -> RunParameters:
        # One connection for the whole, rather than one (and its handshake) per part, and the
        # profile with its keywords from one read of their row, so they always go together.
        with psycopg.connect(self.conninfo) as connection:
            row = connection.execute("select profile, search_keywords from app.profile").fetchone()
            if row is None:
                raise ProfileNotFoundError
            settings = _settings_of(
                connection.execute("select overrides from app.settings").fetchone()
            )
            recent_triage = _read_recent_triage(connection)
        return RunParameters(
            profile_key=PROFILE_KEY,
            profile=_profile_of(row[0]),
            settings=settings,
            search_keywords=_keywords_of(row[1]),
            settings_source=SETTINGS_SOURCE,
            keywords_source=KEYWORDS_SOURCE,
            recent_triage=recent_triage,
        )


def _read_recent_triage(connection: psycopg.Connection[Any]) -> list[TriageDecision]:
    """`load_recent_triage` on an open connection; each column named after the field it fills."""
    with connection.cursor(row_factory=class_row(TriageDecision)) as cursor:
        return cursor.execute(
            """
            select offer_id, tracking_status as decision, tracking_reason as reason,
              tracking_note as note, tracking_updated_at as decided_at,
              offer->>'title' as title, offer->'extracted'->>'client' as client,
              coalesce(offer->'extracted'->'stack', '[]'::jsonb) as stack, score,
              offer->'score'->>'justification' as score_reason
            from app.offers
            where tracking_status in ('interested', 'applied', 'dismissed')
              and tracking_updated_at >= now() - make_interval(days => %s)
            order by tracking_updated_at desc, offer_id
            limit %s
            """,
            (TRIAGE_WINDOW_DAYS, MAX_TRIAGE_DECISIONS),
        ).fetchall()
