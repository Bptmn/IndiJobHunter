import copy
import shutil
from datetime import time
from pathlib import Path

import pytest
import yaml

from indijobhunter.config import settings as settings_module
from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.parameter_store import (
    FileParameterStore,
    ProfileNotFoundError,
    profile_name_of,
)
from indijobhunter.config.profile import load_profile
from indijobhunter.config.settings import Settings, load_settings

ROOT = Path(__file__).parent.parent
EXAMPLE_PROFILE = ROOT / "profiles" / "example.profile.yaml"
SETTINGS = ROOT / "settings.example.yaml"


@pytest.fixture
def store(tmp_path: Path) -> FileParameterStore:
    shutil.copy(EXAMPLE_PROFILE, tmp_path / "me.profile.yaml")
    shutil.copy(SETTINGS, tmp_path / "settings.yaml")
    return FileParameterStore(tmp_path / "me.profile.yaml", tmp_path / "settings.yaml")


def test_the_profile_key_is_the_profile_file_s_name(store: FileParameterStore) -> None:
    assert store.profile_key == "me"
    assert store.load_run_parameters().profile_key == "me"


def test_two_profile_files_side_by_side_are_two_profiles(
    store: FileParameterStore, tmp_path: Path
) -> None:
    other = FileParameterStore(tmp_path / "other.profile.yaml", store.settings_path)
    assert not other.has_profile()
    with pytest.raises(ProfileNotFoundError):
        other.load_profile()
    profile = load_profile(EXAMPLE_PROFILE)
    other.save_profile(profile)
    other.save_search_keywords(["RAG"])
    assert other.has_profile() and other.load_profile() == profile
    assert other.profile_key != store.profile_key  # their memories never mix
    assert store.load_search_keywords() is None  # each has its own keywords file


def test_saved_profile_reads_back(store: FileParameterStore) -> None:
    profile = load_profile(EXAMPLE_PROFILE)
    store.profile_path.unlink()
    store.save_profile(profile)
    assert store.load_profile() == profile
    assert "Mots" not in store.profile_path.read_text("utf-8")


def test_saved_keywords_are_a_keywords_file(store: FileParameterStore, tmp_path: Path) -> None:
    assert store.load_search_keywords() is None
    store.save_search_keywords(["RAG", "LangGraph"])
    text = (tmp_path / "me.keywords.yaml").read_text("utf-8")
    assert "from the API" in text
    assert store.load_search_keywords() == ["RAG", "LangGraph"]
    nobody = FileParameterStore(tmp_path / "nobody.profile.yaml", store.settings_path)
    with pytest.raises(ProfileNotFoundError):
        nobody.save_search_keywords(["RAG"])


CODEUR_OFF = {"sources": {"codeur": {"enabled": False}}}


def test_the_settings_file_keeps_only_what_differs_from_the_defaults(
    store: FileParameterStore,
) -> None:
    assert store.load_settings() == load_settings(SETTINGS)
    changed = store.change_settings({**CODEUR_OFF, "daily_run_time": "06:30"})
    assert changed.daily_run_time == time(6, 30)
    data = yaml.safe_load(store.settings_path.read_text("utf-8"))
    # The example's memory and outputs are the defaults: nothing of them to keep.
    assert data == {"sources": {"codeur": {"enabled": False}}, "daily_run_time": "06:30:00"}
    assert store.load_settings() == changed


def test_run_parameters_carry_the_settings_saved(store: FileParameterStore) -> None:
    store.change_settings({**CODEUR_OFF, "min_score_shown": 60})
    settings = store.load_run_parameters().settings
    assert settings.sources["codeur"]["enabled"] is False
    assert settings.min_score_shown == 60


def test_a_default_changed_in_the_code_reaches_a_settings_file_that_kept_it(
    store: FileParameterStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.change_settings({"min_score_shown": 60})
    defaults = copy.deepcopy(settings_module._defaults_data())
    defaults["sources"]["codeur"]["max_pages"] = 5
    monkeypatch.setattr(settings_module, "_defaults_data", lambda: defaults)
    settings = store.load_settings()
    assert settings.sources["codeur"]["max_pages"] == 5
    assert settings.min_score_shown == 60


def test_a_change_its_check_refuses_keeps_nothing(store: FileParameterStore) -> None:
    before = store.settings_path.read_text("utf-8")

    def refuse(settings: Settings) -> None:
        raise ConfigError(store.settings_path, [ConfigIssue(field="sources", message="no")])

    with pytest.raises(ConfigError):
        store.change_settings({"min_score_shown": 60}, check=refuse)
    with pytest.raises(ConfigError):
        store.change_settings({"min_score_shown": 20})  # under the lowest score kept
    assert store.settings_path.read_text("utf-8") == before


def test_run_parameters_carry_where_each_part_comes_from(store: FileParameterStore) -> None:
    parameters = store.load_run_parameters()
    assert parameters.search_keywords is None
    assert parameters.settings_source == store.settings_path
    assert parameters.keywords_source == store.settings_path.parent / "me.keywords.yaml"


def test_an_invalid_keywords_file_is_reported_with_the_parameters(tmp_path: Path) -> None:
    profile = tmp_path / "me.profile.yaml"
    shutil.copy(EXAMPLE_PROFILE, profile)
    (tmp_path / "me.keywords.yaml").write_text("keywords: []\n", "utf-8")
    with pytest.raises(ConfigError, match=r"me\.keywords\.yaml"):
        FileParameterStore(profile, SETTINGS).load_run_parameters()


def test_the_cli_s_profile_file_is_checked_before_it_names_the_store(
    store: FileParameterStore, tmp_path: Path
) -> None:
    files = FileParameterStore.of_profile_file(store.profile_path, store.settings_path)
    assert (files.profile_path, files.settings_path) == (store.profile_path, store.settings_path)
    assert files.load_run_parameters() == store.load_run_parameters()
    with pytest.raises(ConfigError, match="file not found"):
        FileParameterStore.of_profile_file(tmp_path / "nobody.profile.yaml", store.settings_path)


def test_a_profile_file_must_exist_and_be_named_after_its_profile(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        profile_name_of(tmp_path / "me.profile.yaml")
    for misnamed in ("me.yaml", "Me.profile.yaml"):
        shutil.copy(EXAMPLE_PROFILE, tmp_path / misnamed)
        with pytest.raises(ConfigError, match=r"<name>\.profile\.yaml"):
            profile_name_of(tmp_path / misnamed)
