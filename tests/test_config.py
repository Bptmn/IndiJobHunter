from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml

from indijobhunter.analysis.application_draft import MAX_DRAFT_CHARS, MAX_DRAFT_NOTE_CHARS
from indijobhunter.config.errors import ConfigError
from indijobhunter.config.keywords import MAX_KEYWORDS
from indijobhunter.config.loader import validate_config_data
from indijobhunter.config.profile import MAX_COUNTRIES, load_profile
from indijobhunter.config.settings import (
    DEFAULTS_FILE,
    REQUIRED_STEPS,
    Settings,
    default_settings,
    load_settings,
    settings_with_changes,
    with_daily_run_due_from,
)
from indijobhunter.domain.items import RemotePolicy
from indijobhunter.domain.output import DEFAULT_LOOKBACK_DAYS, MAX_LOOKBACK_DAYS
from indijobhunter.runner import check_source_and_sink_options

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_PROFILE = ROOT / "profiles" / "example.profile.yaml"
EXAMPLE_SETTINGS = ROOT / "settings.example.yaml"


def _write_variant(tmp_path: Path, source: Path, mutate) -> Path:
    data: dict[str, Any] = yaml.safe_load(source.read_text(encoding="utf-8"))
    mutate(data)
    out = tmp_path / source.name
    out.write_text(yaml.safe_dump(data), encoding="utf-8")
    return out


def _fields(err: ConfigError) -> list[str]:
    return [i.field for i in err.issues]


def test_example_profile_loads():
    profile = load_profile(EXAMPLE_PROFILE)
    assert profile.identity.name == "Alex Martin"
    assert profile.work_mode.accepted == [RemotePolicy.FULL_REMOTE]


def test_a_profile_can_be_saved_before_it_says_what_it_looks_for(tmp_path):
    def mutate(data: dict[str, Any]) -> None:
        data["looking_for"] = "  "

    assert load_profile(_write_variant(tmp_path, EXAMPLE_PROFILE, mutate)).looking_for == ""


def test_unknown_is_not_a_work_mode_to_accept(tmp_path):
    def mutate(data: dict[str, Any]) -> None:
        data["work_mode"]["accepted"] = ["full_remote", "unknown"]

    with pytest.raises(ConfigError) as exc:
        load_profile(_write_variant(tmp_path, EXAMPLE_PROFILE, mutate))
    assert "work_mode.accepted" in _fields(exc.value)


def test_language_codes_are_read_in_their_short_form(tmp_path):
    def mutate(data: dict[str, Any]) -> None:
        data["identity"]["languages"] = ["FR", "fr-FR", "en_GB"]

    profile = load_profile(_write_variant(tmp_path, EXAMPLE_PROFILE, mutate))
    assert profile.identity.languages == ["fr", "en"]


def test_a_language_name_is_refused_since_it_would_set_every_offer_aside(tmp_path):
    def mutate(data: dict[str, Any]) -> None:
        data["identity"]["languages"] = ["French"]

    with pytest.raises(ConfigError) as exc:
        load_profile(_write_variant(tmp_path, EXAMPLE_PROFILE, mutate))
    assert "identity.languages" in _fields(exc.value)


def test_an_identity_too_large_for_the_prompts_is_refused(tmp_path):
    def mutate(data: dict[str, Any]) -> None:
        data["identity"]["skills"] = [f"skill {n}" for n in range(61)]

    with pytest.raises(ConfigError) as exc:
        load_profile(_write_variant(tmp_path, EXAMPLE_PROFILE, mutate))
    assert "identity.skills" in _fields(exc.value)


@pytest.mark.parametrize(
    ("terms", "field"),
    [
        ([f"term {n}" for n in range(51)], "title_exclusions"),
        (["x" * 61], "title_exclusions.0"),
    ],
)
def test_title_words_too_many_or_too_long_for_the_keyword_prompt_are_refused(
    tmp_path: Path, terms: list[str], field: str
) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["title_exclusions"] = terms

    with pytest.raises(ConfigError) as exc:
        load_profile(_write_variant(tmp_path, EXAMPLE_PROFILE, mutate))
    assert field in _fields(exc.value)


def test_unknown_key_names_field(tmp_path):
    def mutate(data):
        data["work_mode"]["acepted"] = data["work_mode"].pop("accepted")

    path = _write_variant(tmp_path, EXAMPLE_PROFILE, mutate)
    with pytest.raises(ConfigError) as exc:
        load_profile(path)
    assert "work_mode.acepted" in _fields(exc.value)
    assert "work_mode.accepted" in _fields(exc.value)


def test_missing_section_names_field(tmp_path):
    path = _write_variant(tmp_path, EXAMPLE_PROFILE, lambda d: d.pop("work_mode"))
    with pytest.raises(ConfigError) as exc:
        load_profile(path)
    assert "work_mode" in _fields(exc.value)


def test_invalid_yaml_reports_line(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("looking_for: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_profile(path)
    assert "line" in str(exc.value)


def test_empty_file_rejected(tmp_path):
    path = tmp_path / "empty.yaml"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_profile(path)
    assert "empty" in str(exc.value)


def test_missing_file(tmp_path):
    path = tmp_path / "nope.yaml"
    with pytest.raises(ConfigError) as exc:
        load_profile(path)
    assert str(path) in str(exc.value)


def test_error_str_one_line_per_issue(tmp_path):
    path = _write_variant(tmp_path, EXAMPLE_PROFILE, lambda d: d.pop("work_mode"))
    with pytest.raises(ConfigError) as exc:
        load_profile(path)
    line = str(exc.value).splitlines()[0]
    assert line.startswith(f"{path.name}: work_mode — ")


def test_example_settings_loads():
    settings = load_settings(EXAMPLE_SETTINGS)
    assert settings.models["score"].model == "deepseek/deepseek-v4.1-flash"
    assert settings.models["relevance"].fallback.model == "deepseek/deepseek-v4-flash"
    assert settings.sources["free_work"]["enabled"] is True


def test_the_default_settings_pass_a_run_s_checks():
    """The API runs with the defaults of the code until the user changes them: a mistake in them
    fails here, not at a run."""
    check_source_and_sink_options(DEFAULTS_FILE, default_settings())


def _models_without(step: str) -> dict[str, Any]:
    # A settings file cannot drop a step (it is laid over the defaults): the model is checked
    # on its own.
    data = default_settings().model_dump(mode="json")
    del data["models"][step]
    return data


def test_missing_model_step_names_field():
    with pytest.raises(ConfigError) as exc:
        validate_config_data(Path("settings"), Settings, _models_without("score"))
    assert "models.score" in _fields(exc.value)


def test_search_keywords_step_is_required():
    with pytest.raises(ConfigError) as exc:
        validate_config_data(Path("settings"), Settings, _models_without("search_keywords"))
    assert "models.search_keywords" in _fields(exc.value)


def test_example_settings_configure_search_keywords():
    settings = load_settings(EXAMPLE_SETTINGS)
    step = settings.models["search_keywords"]
    assert step.model == "anthropic/claude-haiku-5.5"
    assert step.fallback.model == "openai/gpt-6-luna"


def test_unknown_model_step_names_field(tmp_path):
    path = _write_variant(
        tmp_path,
        EXAMPLE_SETTINGS,
        lambda d: d.update(models={"draft": {"model": "some/model"}}),
    )
    with pytest.raises(ConfigError) as exc:
        load_settings(path)
    assert "models.draft" in _fields(exc.value)


def test_the_interface_knows_the_caps_the_models_refuse_to_go_past() -> None:
    """`web/src/lib/caps.ts` copies them, so the interface stops at the cap before saving."""
    caps = (ROOT / "web" / "src" / "lib" / "caps.ts").read_text()
    assert f"export const MAX_KEYWORDS = {MAX_KEYWORDS};" in caps
    assert f"export const MAX_COUNTRIES = {MAX_COUNTRIES};" in caps
    assert f"export const MAX_LOOKBACK_DAYS = {MAX_LOOKBACK_DAYS};" in caps
    assert f"export const DEFAULT_LOOKBACK_DAYS = {DEFAULT_LOOKBACK_DAYS};" in caps
    assert f"export const MAX_DRAFT_CHARS = {MAX_DRAFT_CHARS};" in caps
    assert f"export const MAX_DRAFT_NOTE_CHARS = {MAX_DRAFT_NOTE_CHARS};" in caps


def test_the_interface_shows_every_step_s_model() -> None:
    """`web/src/lib/model-steps.ts` copies the steps, in the order the Settings page shows them:
    a step it lacked would never show there."""
    steps = (ROOT / "web" / "src" / "lib" / "model-steps.ts").read_text()
    copied = steps.split("export const MODEL_STEPS = [", 1)[1].split("]", 1)[0]
    assert sorted(step.strip().strip('"') for step in copied.split(",")) == sorted(REQUIRED_STEPS)


def test_a_profile_s_fingerprint_ignores_the_order_of_its_sets(profile):
    # The interface puts a mode or a country chosen again at the end of its list: the same
    # profile, which must not make the next run judge again what it excluded.
    work_mode = profile.work_mode
    reordered = profile.model_copy(
        update={
            "work_mode": work_mode.model_copy(
                update={
                    "accepted": [RemotePolicy.HYBRID, *work_mode.accepted],
                    "countries": list(reversed(work_mode.countries)),
                }
            ),
            "durations": list(reversed(profile.durations)),
        }
    )
    added = profile.model_copy(
        update={"work_mode": work_mode.model_copy(update={"accepted": [RemotePolicy.HYBRID]})}
    )
    with_hybrid = profile.model_copy(
        update={
            "work_mode": work_mode.model_copy(
                update={"accepted": [*work_mode.accepted, RemotePolicy.HYBRID]}
            )
        }
    )
    assert reordered.fingerprint() == with_hybrid.fingerprint()
    assert added.fingerprint() != with_hybrid.fingerprint()
    skills = list(reversed(profile.identity.skills))
    other_skills = profile.model_copy(
        update={"identity": profile.identity.model_copy(update={"skills": skills})}
    )
    assert other_skills.fingerprint() != profile.fingerprint()  # the prompts show them in order


PARIS = ZoneInfo("Europe/Paris")


def _daily_run(enabled: bool, at: time = time(7, 0)) -> Settings:
    return default_settings().model_copy(
        update={"daily_run_enabled": enabled, "daily_run_time": at, "time_zone": "Europe/Paris"}
    )


@pytest.mark.parametrize(
    ("now", "first_day"),
    [
        (time(6, 59), date(2026, 3, 10)),
        (time(7, 0), date(2026, 3, 11)),
        (time(14, 0), date(2026, 3, 11)),
    ],
    ids=["before its time", "at its time", "after its time"],
)
def test_a_daily_run_switched_on_is_first_due_while_its_time_is_still_to_come(
    now: time, first_day: date
) -> None:
    at = datetime.combine(date(2026, 3, 10), now, PARIS)
    switched_on = with_daily_run_due_from(_daily_run(False), _daily_run(True), at)
    assert switched_on.daily_run_due_from == first_day


def test_the_daily_run_s_first_day_follows_the_user_s_time_zone() -> None:
    # 06:30 in UTC, before 07:00 there, is 07:30 in Paris, past the daily run's time: the next day.
    morning_in_utc = datetime(2026, 3, 10, 6, 30, tzinfo=UTC)
    switched_on = with_daily_run_due_from(_daily_run(False), _daily_run(True), morning_in_utc)
    assert switched_on.daily_run_due_from == date(2026, 3, 11)


def test_a_moved_time_draws_the_first_day_again_another_change_keeps_it() -> None:
    at_ten = datetime(2026, 3, 10, 10, 0, tzinfo=PARIS)
    on = _daily_run(True).model_copy(update={"daily_run_due_from": date(2026, 3, 1)})

    def after(**change: Any) -> Settings:
        return with_daily_run_due_from(on, on.model_copy(update=change), at_ten)

    assert after(daily_run_time=time(9, 0)).daily_run_due_from == date(2026, 3, 11)
    assert after(daily_run_time=time(18, 0)).daily_run_due_from == date(2026, 3, 10)
    assert after(min_score_shown=70).daily_run_due_from == date(2026, 3, 1)


def test_a_time_zone_changed_moves_the_daily_run_too() -> None:
    # On in New York since long ago; at 12:00 in Paris (06:00 there) Paris is chosen, past 07:00.
    on = _daily_run(True).model_copy(
        update={"time_zone": "America/New_York", "daily_run_due_from": date(2026, 3, 1)}
    )
    to_paris = on.model_copy(update={"time_zone": "Europe/Paris"})
    noon_in_paris = datetime(2026, 3, 10, 12, 0, tzinfo=PARIS)
    moved = with_daily_run_due_from(on, to_paris, noon_in_paris)
    assert moved.daily_run_due_from == date(2026, 3, 11)


def test_the_daily_run_s_first_day_is_refused_from_a_change() -> None:
    with pytest.raises(ConfigError) as refused:
        settings_with_changes(_daily_run(True), {"daily_run_due_from": "2099-01-01"})
    assert [issue.field for issue in refused.value.issues] == ["daily_run_due_from"]


def test_a_daily_run_switched_off_has_no_first_day() -> None:
    on = _daily_run(True).model_copy(update={"daily_run_due_from": date(2026, 3, 11)})
    off = on.model_copy(update={"daily_run_enabled": False})
    assert with_daily_run_due_from(on, off, datetime.now(UTC)).daily_run_due_from is None
