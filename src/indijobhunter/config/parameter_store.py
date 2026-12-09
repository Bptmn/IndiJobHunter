"""The origin of the parameters: where the profile, its search keywords and the settings live.

`ParameterStore` is the interface both entry points read the parameters through, one profile per
store: `FileParameterStore` keeps the YAML files of one CLI profile
(`profiles/<name>.profile.yaml`, the `<name>.keywords.yaml` next to it, and one settings file),
and `PostgresParameterStore` the parameters in the database, for the API (one user, one profile).
Either keeps of the settings only what differs from the defaults of the code
(`config/settings.py`).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.keywords import (
    PROFILE_SUFFIX,
    SAVED_BY_API,
    keywords_path_for,
    load_search_keywords,
    write_search_keywords,
)
from indijobhunter.config.profile import Profile, load_profile
from indijobhunter.config.settings import (
    Settings,
    load_settings,
    overrides_of,
    settings_with_changes,
)
from indijobhunter.domain.triage import TriageDecision
from indijobhunter.sources.base import option_defaults

_PROFILE_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]*")


@dataclass(frozen=True)
class RunParameters:
    """What a run is for, already loaded: the profile, its search keywords and the settings that
    apply.

    `profile_key` names the profile: the profile file's name for the CLI (`me` for
    `profiles/me.profile.yaml`), `profile` in the database. The run's memory, its output
    folder and its trace are under it. `search_keywords` is None when the profile has no keywords
    saved. The `*_source` paths name where each part came from, so a configuration error found
    later points at it. `recent_triage` is the user's recent decisions in their inbox, which a
    run sums up for its score: the database's only, as the files have no inbox.
    """

    profile_key: str
    profile: Profile
    settings: Settings
    search_keywords: list[str] | None
    settings_source: Path = Path("settings")
    keywords_source: Path = Path("keywords")
    recent_triage: list[TriageDecision] = field(default_factory=list)


def profile_name_of(profile_path: Path) -> str:
    """The name of a profile file in its folder: `profiles/me.profile.yaml` is profile `me`.

    A missing file, or one not named `<name>.profile.yaml`, the name in lowercase letters, digits
    and dashes, is a `ConfigError` on that file.
    """
    if not profile_path.is_file():
        issue = ConfigIssue(field="<file>", message=f"file not found: {profile_path}")
        raise ConfigError(profile_path, [issue])
    name = profile_path.name.removesuffix(PROFILE_SUFFIX)
    if profile_path.name.endswith(PROFILE_SUFFIX) and _PROFILE_NAME_RE.fullmatch(name):
        return name
    message = (
        f"a profile file is named <name>{PROFILE_SUFFIX}, "
        "the name in lowercase letters, digits and dashes"
    )
    raise ConfigError(profile_path, [ConfigIssue(field="<file>", message=message)])


class ProfileNotFoundError(LookupError):
    """No profile is saved yet."""

    def __init__(self) -> None:
        super().__init__("no profile yet")


class ParameterStore(Protocol):
    """Reads and writes the run parameters of one profile; loading raises `ConfigError` on invalid
    content, and `ProfileNotFoundError` when the profile is not saved yet."""

    def has_profile(self) -> bool: ...

    def load_profile(self) -> Profile: ...

    def save_profile(self, profile: Profile) -> None: ...

    def load_search_keywords(self) -> list[str] | None:
        """The profile's keywords, None when none are saved."""
        ...

    def save_search_keywords(self, keywords: list[str]) -> None: ...

    def load_settings(self) -> Settings:
        """The settings that apply: the defaults of the code with what the user changed."""
        ...

    def change_settings(
        self, changes: dict[str, Any], check: Callable[[Settings], None] | None = None
    ) -> Settings:
        """Lay `changes` over the settings in force (`settings_with_changes`), have `check` accept
        the result, keep only what differs from the defaults and answer the settings that now
        apply; a problem raises `ConfigError` and keeps nothing, as does whatever `check` raises."""
        ...

    def load_run_parameters(self) -> RunParameters:
        """Everything a run of the profile needs."""
        ...


def _dump_yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


class FileParameterStore:
    """The YAML files of one profile: its profile file, the keywords file next to it and one
    settings file.

    Several profiles live side by side in a folder, one file each; each is its own store, and its
    file's name is its key, so they never share memory. Saving rewrites the whole file from the
    validated model: comments in it are not kept.
    """

    def __init__(self, profile_path: Path, settings_path: Path) -> None:
        self.profile_path = profile_path
        self.settings_path = settings_path
        self.keywords_path = keywords_path_for(profile_path)

    @classmethod
    def of_profile_file(cls, profile_path: Path, settings_path: Path) -> "FileParameterStore":
        """The store of the files a command is given, once its profile file is checked: it exists
        and is named `<name>.profile.yaml` (`profile_name_of`)."""
        profile_name_of(profile_path)
        return cls(profile_path, settings_path)

    @property
    def profile_key(self) -> str:
        """The profile file's name: `me` for `profiles/me.profile.yaml`."""
        return self.profile_path.name.removesuffix(PROFILE_SUFFIX)

    def _existing_profile_path(self) -> Path:
        if not self.profile_path.is_file():
            raise ProfileNotFoundError
        return self.profile_path

    def has_profile(self) -> bool:
        return self.profile_path.is_file()

    def load_profile(self) -> Profile:
        return load_profile(self._existing_profile_path())

    def save_profile(self, profile: Profile) -> None:
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        data = profile.model_dump(mode="json", exclude_unset=True)
        self.profile_path.write_text(_dump_yaml(data), encoding="utf-8")

    def load_search_keywords(self) -> list[str] | None:
        self._existing_profile_path()
        path = self.keywords_path
        return load_search_keywords(path) if path.exists() else None

    def save_search_keywords(self, keywords: list[str], *, origin: str = SAVED_BY_API) -> None:
        """Write the profile's keywords file; `origin` completes its header (who wrote it)."""
        self._existing_profile_path()
        write_search_keywords(self.keywords_path, keywords, self.profile_key, origin=origin)

    def load_settings(self) -> Settings:
        return load_settings(self.settings_path)

    def change_settings(
        self, changes: dict[str, Any], check: Callable[[Settings], None] | None = None
    ) -> Settings:
        settings = settings_with_changes(self.load_settings(), changes, self.settings_path)
        if check is not None:
            check(settings)
        overrides = overrides_of(settings, option_defaults())
        self.settings_path.write_text(_dump_yaml(overrides), encoding="utf-8")
        return settings

    def load_run_parameters(self) -> RunParameters:
        """The profile, the keywords file next to it (if any) and the settings file."""
        return RunParameters(
            profile_key=self.profile_key,
            profile=self.load_profile(),
            settings=self.load_settings(),
            search_keywords=self.load_search_keywords(),
            settings_source=self.settings_path,
            keywords_source=self.keywords_path,
        )
