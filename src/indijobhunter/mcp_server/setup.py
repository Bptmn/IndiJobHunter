"""The MCP server's parameters: where they live on the user's machine, the questions the setup
asks, and the sources' caps of its runs.

Everything is in one folder of the user's (`INDIJOBHUNTER_HOME`, `~/.indijobhunter` by default):
the profile, its keywords and the settings as the CLI's YAML files, read and written through
`FileParameterStore`, the memory of the offers seen (`memory.sqlite`) and the last search's result
(`last-search.json`). Nothing else is kept, and nothing leaves the machine but the sources'
requests.

The setup is the onboarding of the app, imposed by the server: a search does not start until
every question is answered (`setup_problems`). The conversation's model asks the user and fills
the fields; the server checks them with the same models and rules as the app.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from indijobhunter.config.errors import ConfigError
from indijobhunter.config.keywords import MAX_KEYWORDS
from indijobhunter.config.parameter_store import FileParameterStore, ProfileNotFoundError
from indijobhunter.config.profile import Profile
from indijobhunter.runner import check_profile_for_a_run, check_source_and_sink_options
from indijobhunter.sources import SOURCE_REGISTRY

HOME_ENV = "INDIJOBHUNTER_HOME"
# The profile's name in the folder: its memory is under it.
PROFILE_KEY = "mcp"

# What each source reads in one of the server's runs: the first page of each search, which a
# day's offers rarely fill, so a broad keyword cannot bring hundreds of offers for the user's
# model to judge (docs/mcp-server.md, "Volume"). An option a source has not is left to its default.
SOURCE_CAPS: dict[str, dict[str, int]] = {
    "free_work": {"max_pages": 1},
    "collective": {"max_pages_per_keyword": 1},
    "himalayas": {"max_pages_per_search": 1},
    "welcome_to_the_jungle": {"max_pages_per_keyword": 1},
    "codeur": {"max_pages": 1},
    "upwork": {"max_pages_per_keyword": 1},
    "linkedin": {"max_results_per_keyword": 10, "max_detail_requests": 30},
}
# The sources a setup proposes on: those that read public pages or APIs and whose terms allow
# it. LinkedIn's terms forbid automated collection and Upwork reads through a browser's
# fingerprint (docs/sources.md): the user switches them on knowingly.
SOURCES_OFF_BY_DEFAULT = ("linkedin", "upwork")


@dataclass(frozen=True)
class Home:
    """The server's folder and the files in it."""

    folder: Path

    @classmethod
    def from_environment(cls) -> "Home":
        configured = os.environ.get(HOME_ENV)
        return cls(Path(configured).expanduser() if configured else Path.home() / ".indijobhunter")

    def ensure(self) -> None:
        """Create the folder, readable by its owner only: it holds the user's profile."""
        self.folder.mkdir(parents=True, exist_ok=True)
        self.folder.chmod(0o700)

    @property
    def profile_path(self) -> Path:
        return self.folder / f"{PROFILE_KEY}.profile.yaml"

    @property
    def settings_path(self) -> Path:
        return self.folder / "settings.yaml"

    @property
    def memory_path(self) -> Path:
        return self.folder / "memory.sqlite"

    @property
    def last_search_path(self) -> Path:
        return self.folder / "last-search.json"

    @property
    def lock_path(self) -> Path:
        return self.folder / "search.lock"

    def parameter_store(self) -> FileParameterStore:
        return FileParameterStore(self.profile_path, self.settings_path)


@dataclass(frozen=True)
class SetupQuestion:
    """One question the setup asks the user, and the fields its answer fills."""

    topic: str
    fields: str
    question: str


# In the order the conversation asks them, as the app's onboarding does.
SETUP_QUESTIONS = (
    SetupQuestion(
        "identity",
        "identity (name, title, summary, skills, experiences, languages)",
        "Ask the user to paste their LinkedIn profile (its text, or the content of its PDF "
        "export: More, Save to PDF) or their CV, and fill the identity from it: never invent "
        "what it does not say. If they give a LinkedIn address only, do not fetch it (LinkedIn's "
        "robots.txt forbids automated reading): ask for its text. Languages are two-letter "
        "codes (fr, en).",
    ),
    SetupQuestion(
        "looking_for",
        "looking_for",
        "Ask what missions they look for, in their own words: the work, the domain, the role. "
        "Every offer is judged against it.",
    ),
    SetupQuestion(
        "avoid",
        "avoid, title_exclusions",
        "Ask what missions they do not want (avoid), and the words that rule an offer out from "
        "its title alone (title_exclusions, such as a trade or a level they never take).",
    ),
    SetupQuestion(
        "work_mode",
        "work_mode.accepted, work_mode.countries, work_mode.residence_country, work_mode.home_area",
        "Ask which work modes they accept (full_remote, hybrid, onsite), the countries or "
        "regions to search (five at most: codes such as FR, or 'Europe'), the country they live "
        "in, and for hybrid or onsite work the city they would go from and how far "
        "(indijobhunter_find_city gives the city's id).",
    ),
    SetupQuestion(
        "conditions",
        "contract_types, durations, min_daily_rate, min_project_budget",
        "Ask which contracts they take (freelance, permanent, fixed_term, internship, "
        "apprenticeship), which mission lengths (short: under 2 months, intermediate, long: 6 "
        "months or more), and their lowest daily rate and project budget, if any, in their "
        "currency.",
    ),
    SetupQuestion(
        "keywords",
        "keywords",
        f"Propose up to {MAX_KEYWORDS} search keywords from the profile, as job titles or "
        "skills people write in offers, and let the user change them: the sources search with "
        "them.",
    ),
    SetupQuestion(
        "sources",
        "sources",
        "Ask which sites to search. LinkedIn and Upwork stay off unless the user switches them "
        "on: LinkedIn's terms forbid automated collection, and Upwork is read through a "
        "browser's fingerprint.",
    ),
)


def sources_offered() -> dict[str, dict[str, Any]]:
    """Each source the server can read, with its site's name, what it offers, and whether a setup
    proposes it on."""
    return {
        name: {
            "site": spec.display_name or name,
            "description": spec.description,
            "on_by_default": name not in SOURCES_OFF_BY_DEFAULT,
        }
        for name, spec in sorted(SOURCE_REGISTRY.items())
    }


def setup_problems(home: Home) -> dict[str, list[str]]:
    """What the setup still lacks, by question topic, each with the field's problem; empty once a
    search can start."""
    store = home.parameter_store()
    problems: dict[str, list[str]] = {}
    try:
        profile = store.load_profile()
    except ProfileNotFoundError:
        return {question.topic: ["not answered yet"] for question in SETUP_QUESTIONS}
    except ConfigError as error:
        return {"identity": [f"{issue.field}: {issue.message}" for issue in error.issues]}
    try:
        check_profile_for_a_run(profile)
    except ConfigError as error:
        for issue in error.issues:
            topic = "looking_for" if issue.field == "looking_for" else "work_mode"
            problems.setdefault(topic, []).append(f"{issue.field}: {issue.message}")
    if not store.load_search_keywords():
        problems["keywords"] = ["no keyword saved yet"]
    if not home.settings_path.exists():
        problems["sources"] = ["no choice of sites saved yet"]
    return problems


def save_profile(home: Home, profile: Profile) -> None:
    """Save the profile the setup filled, replacing the one saved before."""
    home.ensure()
    home.parameter_store().save_profile(profile)
    home.profile_path.chmod(0o600)


def save_search(home: Home, keywords: list[str], sources: list[str]) -> None:
    """Save the keywords and the sites to search, with the server's caps on each site; a
    `ConfigError` (unknown site, too many keywords...) keeps nothing."""
    home.ensure()
    store = home.parameter_store()
    unknown = sorted(set(sources) - set(SOURCE_REGISTRY))
    if unknown or not sources:
        raise ValueError(
            f"choose at least one site among {sorted(SOURCE_REGISTRY)}"
            + (f" (unknown: {', '.join(unknown)})" if unknown else "")
        )
    changes = {
        "sources": {
            name: {"enabled": name in sources, **SOURCE_CAPS.get(name, {})}
            for name in SOURCE_REGISTRY
        },
        # The server keeps its results itself and writes nothing on the terminal, whose output
        # is the protocol's.
        "sinks": [],
    }
    # The settings start from the code's defaults: a settings file holds only what differs.
    first = not home.settings_path.exists()
    if first:
        home.settings_path.write_text("{}\n", encoding="utf-8")
    try:
        store.change_settings(
            changes,
            check=lambda settings: check_source_and_sink_options(home.settings_path, settings),
        )
    except Exception:
        if first:  # a refused first choice leaves no choice saved
            home.settings_path.unlink()
        raise
    store.save_search_keywords(keywords, origin="saved by the MCP server")
    for path in (home.settings_path, store.keywords_path):
        path.chmod(0o600)
