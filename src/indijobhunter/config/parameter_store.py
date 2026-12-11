"""The origin of the parameters: where the profile, its search keywords and the settings live.

`ParameterStore` is the interface both entry points read the parameters through, one profile per
store: `FileParameterStore` keeps the YAML files of one CLI profile
(`profiles/<name>.profile.yaml`, the `<name>.keywords.yaml` next to it, and one settings file;
the API on files, in the tests, adds the onboarding's step and the keyword proposal beside them),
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

from indijobhunter.config.base import StrictModel
from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.keywords import (
    KEYWORDS_PROPOSAL_SUFFIX,
    PROFILE_SUFFIX,
    SAVED_BY_API,
    KeywordsProposal,
    keywords_path_for,
    load_search_keywords,
    write_search_keywords,
)
from indijobhunter.config.loader import load_yaml_model
from indijobhunter.config.onboarding import OnboardingStep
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

    def save_profile(self, profile: Profile, onboarding_step: OnboardingStep | None = None) -> None:
        """Save the one profile; a new one starts its onboarding on `onboarding_step`, in the same
        write, while a profile saved again keeps its own step."""
        ...

    def load_search_keywords(self) -> list[str] | None:
        """The profile's keywords, None when none are saved."""
        ...

    def save_search_keywords(self, keywords: list[str]) -> None: ...

    def load_onboarding_step(self) -> OnboardingStep | None:
        """The onboarding's step the user is on, None once it ended."""
        ...

    def save_onboarding_step(self, step: OnboardingStep | None) -> None:
        """Keep the step the user is on; None ends the onboarding."""
        ...

    def load_keywords_proposal(self) -> KeywordsProposal | None:
        """The AI's last keyword proposal, None when none is kept."""
        ...

    def save_keywords_proposal(self, proposal: KeywordsProposal | None) -> None:
        """Keep the AI's last keyword proposal; None forgets it."""
        ...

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


# Where the onboarding stands, in a file next to the profile while it goes (the API on files, in
# the tests); the CLI never writes it.
ONBOARDING_SUFFIX = ".onboarding.yaml"


class OnboardingFile(StrictModel):
    """The onboarding's file: the step the user is on."""

    step: OnboardingStep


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

    def save_profile(self, profile: Profile, onboarding_step: OnboardingStep | None = None) -> None:
        new = not self.has_profile()
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        data = profile.model_dump(mode="json", exclude_unset=True)
        self.profile_path.write_text(_dump_yaml(data), encoding="utf-8")
        if new and onboarding_step is not None:
            self.save_onboarding_step(onboarding_step)

    def load_search_keywords(self) -> list[str] | None:
        self._existing_profile_path()
        path = self.keywords_path
        return load_search_keywords(path) if path.exists() else None

    def save_search_keywords(self, keywords: list[str], *, origin: str = SAVED_BY_API) -> None:
        """Write the profile's keywords file; `origin` completes its header (who wrote it)."""
        self._existing_profile_path()
        write_search_keywords(self.keywords_path, keywords, self.profile_key, origin=origin)

    @property
    def onboarding_path(self) -> Path:
        return self.profile_path.with_name(self.profile_key + ONBOARDING_SUFFIX)

    @property
    def keywords_proposal_path(self) -> Path:
        return self.profile_path.with_name(self.profile_key + KEYWORDS_PROPOSAL_SUFFIX)

    def load_onboarding_step(self) -> OnboardingStep | None:
        self._existing_profile_path()
        path = self.onboarding_path
        return load_yaml_model(path, OnboardingFile).step if path.exists() else None

    def save_onboarding_step(self, step: OnboardingStep | None) -> None:
        self._existing_profile_path()
        if step is None:
            self.onboarding_path.unlink(missing_ok=True)
        else:
            self.onboarding_path.write_text(_dump_yaml({"step": step}), encoding="utf-8")

    def load_keywords_proposal(self) -> KeywordsProposal | None:
        self._existing_profile_path()
        path = self.keywords_proposal_path
        return load_yaml_model(path, KeywordsProposal) if path.exists() else None

    def save_keywords_proposal(self, proposal: KeywordsProposal | None) -> None:
        self._existing_profile_path()
        if proposal is None:
            self.keywords_proposal_path.unlink(missing_ok=True)
        else:
            self.keywords_proposal_path.write_text(
                _dump_yaml(proposal.model_dump(mode="json")), encoding="utf-8"
            )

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
