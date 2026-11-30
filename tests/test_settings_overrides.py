"""The settings over their defaults: the defaults of the code (`config/defaults/settings.yaml`, each
source's options model and the fields of `Settings`), what is laid over them (`settings_from`, a
mapping merged key by key), what is stored of them (`overrides_of`, only what differs), and the
user's own choices validated with their field."""

import copy
from collections.abc import Callable
from datetime import time
from pathlib import Path
from typing import Any

import pytest

from indijobhunter.config import settings as settings_module
from indijobhunter.config.errors import ConfigError
from indijobhunter.config.settings import (
    MAX_ARCHIVE_AFTER_DAYS,
    available_sources,
    default_settings,
    load_settings,
    overrides_of,
    settings_from,
    settings_with_changes,
)
from indijobhunter.domain.output import (
    MAX_LOOKBACK_DAYS,
    MIN_SCORE_KEPT,
    SEEN_OFFERS_RETENTION_DAYS,
)

DEFAULT_SOURCES = [
    "free_work",
    "linkedin",
    "codeur",
    "collective",
    "freelancermap",
    "himalayas",
    "welcome_to_the_jungle",
    "upwork",
]


def _change_the_defaults(
    monkeypatch: pytest.MonkeyPatch, change: Callable[[dict[str, Any]], None]
) -> None:
    """The defaults of the code as a later version would ship them."""
    data = copy.deepcopy(settings_module._defaults_data())
    change(data)
    monkeypatch.setattr(settings_module, "_defaults_data", lambda: data)


def _fields(error: ConfigError) -> list[str]:
    return [issue.field for issue in error.issues]


def test_a_new_install_starts_from_the_defaults_of_the_code() -> None:
    defaults = default_settings()
    # A run spends the owner's model credit: the daily run waits for them to switch it on.
    assert defaults.daily_run_enabled is False
    assert defaults.daily_run_time == time(7, 0)
    assert defaults.min_score_shown == MIN_SCORE_KEPT == 50
    assert defaults.archive_after_days == MAX_ARCHIVE_AFTER_DAYS == 15
    assert defaults.language is None and defaults.language_in_force == "en"
    assert defaults.relevance_prefilter.threshold == 5
    assert defaults.models["score"].model == "deepseek/deepseek-v4.1-flash"
    assert available_sources(defaults) == DEFAULT_SOURCES  # every source on


def test_an_override_changes_its_own_keys_only() -> None:
    defaults = default_settings()
    settings = settings_from(
        {
            "sources": {"linkedin": {"max_results_per_keyword": 15}},
            "models": {"score": {"model": "some/model"}},
        }
    )
    assert settings.sources["linkedin"] == {
        **defaults.sources["linkedin"],
        "max_results_per_keyword": 15,
    }
    assert settings.sources["free_work"] == defaults.sources["free_work"]
    assert settings.models["score"].model == "some/model"
    assert settings.models["score"].fallback == defaults.models["score"].fallback
    assert settings.models["relevance"] == defaults.models["relevance"]


def test_only_what_differs_from_the_defaults_is_stored() -> None:
    defaults = default_settings()
    assert overrides_of(defaults) == {}
    sources = {**defaults.sources, "codeur": {**defaults.sources["codeur"], "enabled": False}}
    changed = defaults.model_copy(
        update={"min_score_shown": 60, "daily_run_time": time(6, 30), "sources": sources}
    )
    overrides = overrides_of(changed)
    assert overrides == {
        "min_score_shown": 60,
        "daily_run_time": "06:30:00",
        "sources": {"codeur": {"enabled": False}},
    }
    assert settings_from(overrides) == changed  # what is stored reads back whole


def test_a_value_set_back_to_its_default_is_no_longer_stored() -> None:
    changed = settings_from({"min_score_shown": 60, "language": "fr"})
    assert overrides_of(changed) == {"min_score_shown": 60, "language": "fr"}
    back = changed.model_copy(update={"min_score_shown": MIN_SCORE_KEPT})
    assert overrides_of(back) == {"language": "fr"}  # the default followed again


def test_a_default_changed_in_the_code_reaches_the_settings_that_kept_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    overrides = overrides_of(
        settings_from(
            {"min_score_shown": 60, "sources": {"linkedin": {"max_results_per_keyword": 15}}}
        )
    )

    def next_version(data: dict[str, Any]) -> None:
        data["models"]["extract"]["model"] = "another/model"
        data["sources"]["linkedin"]["max_results_per_keyword"] = 40
        data["sources"]["linkedin"]["max_detail_requests"] = 100

    _change_the_defaults(monkeypatch, next_version)
    settings = settings_from(overrides)
    assert settings.models["extract"].model == "another/model"
    assert settings.sources["linkedin"]["max_detail_requests"] == 100
    assert settings.sources["linkedin"]["max_results_per_keyword"] == 15  # the user's own
    assert settings.min_score_shown == 60


def _default_score_model_described(data: dict[str, Any]) -> None:
    data["models"]["score"] |= {"structured_output": "json_schema"}


def test_a_model_chosen_over_the_default_takes_nothing_of_its_description(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _change_the_defaults(monkeypatch, _default_score_model_described)
    default_score = default_settings().models["score"]
    score = settings_from({"models": {"score": {"model": "some/model"}}}).models["score"]
    assert (score.model, score.structured_output) == ("some/model", "function_calling")
    assert score.fallback == default_score.fallback  # not named: the default's
    # A change that names no model changes only its own fields.
    fallback_only = {"models": {"score": {"fallback": {"model": "other/model"}}}}
    changed = settings_from(fallback_only).models["score"]
    assert (changed.model, changed.structured_output) == (default_score.model, "json_schema")


def test_a_model_chosen_is_stored_whole_and_survives_a_change_of_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    overrides = overrides_of(settings_from({"models": {"score": {"model": "some/model"}}}))
    assert overrides == {
        "models": {"score": {"model": "some/model", "structured_output": "function_calling"}}
    }
    _change_the_defaults(monkeypatch, _default_score_model_described)
    score = settings_from(overrides).models["score"]
    assert score.structured_output == "function_calling"


def test_a_step_without_its_fallback_reads_back_without_it() -> None:
    settings = settings_from({"models": {"score": {"fallback": None}}})
    assert settings.models["score"].fallback is None
    assert overrides_of(settings) == {"models": {"score": {"fallback": None}}}
    assert settings_from(overrides_of(settings)) == settings
    # A fallback named again over none takes its own description.
    again = settings_with_changes(settings, {"models": {"score": {"fallback": {"model": "x/y"}}}})
    fallback = again.models["score"].fallback
    assert fallback is not None
    assert (fallback.model, fallback.structured_output) == ("x/y", "function_calling")


def test_a_list_is_replaced_whole() -> None:
    settings = settings_from({"sinks": ["console"]})
    assert settings.sinks == ["console"]
    assert overrides_of(settings) == {"sinks": ["console"]}
    assert settings_with_changes(settings, {"sinks": ["json_files"]}).sinks == ["json_files"]


def test_a_change_is_laid_over_the_settings_given() -> None:
    settings = settings_from({"min_score_shown": 60, "sources": {"codeur": {"enabled": False}}})
    changed = settings_with_changes(settings, {"sources": {"codeur": {"max_pages": 3}}})
    assert changed.min_score_shown == 60
    assert changed.sources["codeur"] == {**settings.sources["codeur"], "max_pages": 3}


def test_a_source_s_switch_is_a_boolean() -> None:
    with pytest.raises(ConfigError) as caught:
        settings_from({"sources": {"codeur": {"enabled": "false"}}})
    assert _fields(caught.value) == ["sources.codeur.enabled"]


def test_a_source_the_defaults_lack_is_kept_for_the_run_s_checks() -> None:
    # `settings_from` validates the settings' shape; a source's name and options are checked as a
    # run builds it (`runner.check_source_and_sink_options`).
    settings = settings_from({"sources": {"make_community": {"enabled": True}}})
    assert overrides_of(settings) == {"sources": {"make_community": {"enabled": True}}}
    assert available_sources(settings) == [*DEFAULT_SOURCES, "make_community"]


def test_only_the_sources_switched_on_are_available() -> None:
    settings = settings_from({"sources": {"codeur": {"enabled": False}}})
    assert available_sources(settings) == [name for name in DEFAULT_SOURCES if name != "codeur"]


def test_the_lowest_score_shown_starts_where_offers_are_kept() -> None:
    # An offer scored under 50 is never stored: a lower threshold would show nothing more.
    assert settings_from({"min_score_shown": 80}).min_score_shown == 80
    for refused in (49, 101):
        with pytest.raises(ConfigError) as caught:
            settings_from({"min_score_shown": refused})
        assert _fields(caught.value) == ["min_score_shown"]


def test_offers_move_to_the_archive_after_15_days_at_most() -> None:
    assert settings_from({"archive_after_days": 3}).archive_after_days == 3
    for refused in (0, 16):
        with pytest.raises(ConfigError) as caught:
            settings_from({"archive_after_days": refused})
        assert _fields(caught.value) == ["archive_after_days"]


def test_a_first_run_reads_back_a_week_at_most_well_inside_what_memory_remembers() -> None:
    assert settings_from({"first_run_lookback_days": 7}).first_run_lookback_days == 7
    assert MAX_LOOKBACK_DAYS == 7 and MAX_LOOKBACK_DAYS < SEEN_OFFERS_RETENTION_DAYS
    with pytest.raises(ConfigError) as caught:
        settings_from({"first_run_lookback_days": MAX_LOOKBACK_DAYS + 1})
    assert _fields(caught.value) == ["first_run_lookback_days"]


def test_a_daily_run_time_with_an_offset_is_refused() -> None:
    assert settings_from({"daily_run_time": "18:30"}).daily_run_time == time(18, 30)
    with pytest.raises(ConfigError) as caught:
        settings_from({"daily_run_time": "07:00:00+02:00"})
    [issue] = caught.value.issues
    assert issue.field == "daily_run_time"
    assert "without an offset" in issue.message


def test_an_unknown_setting_is_named_with_its_path_and_its_origin() -> None:
    with pytest.raises(ConfigError) as caught:
        settings_from(
            {"min_score_show": 60, "relevance_prefilter": {"treshold": 4}}, Path("mine.yaml")
        )
    assert set(_fields(caught.value)) == {"min_score_show", "relevance_prefilter.treshold"}
    assert str(caught.value).startswith("mine.yaml: ")


def test_an_empty_settings_file_overrides_nothing(tmp_path: Path) -> None:
    empty = tmp_path / "settings.yaml"
    empty.write_text("", "utf-8")
    assert load_settings(empty) == default_settings()
    listed = tmp_path / "listed.yaml"
    listed.write_text("- sinks\n", "utf-8")
    with pytest.raises(ConfigError, match="expected a mapping"):
        load_settings(listed)
