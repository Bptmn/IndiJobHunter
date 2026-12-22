"""Source contract and registry: a source is deterministic code, never an LLM and never memory.

A source is a standalone module with two functions. `fetch_offers` receives the same
`SearchRequest` as every other source (the profile's keywords and preferences) and returns the
offers of its result pages, whose `facts` use the project's vocabulary. `fetch_offer_details`
completes one offer from its detail page; the graph calls it only for an offer that passed the
relevance filter and lacks details, or of a source that reads more of every offer
(`reads_details_of_every_offer`), so no request is spent on offers that are already seen or
off-topic. A source whose results are already complete (an API returning full descriptions)
keeps the default, which returns the offer unchanged. A source that holds an HTTP client releases
it in `close`, which the assembly calls once the run ends. Everything specific to a site (its
parameters, its values, its URL shapes) stays in its module.
"""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.profile import Profile
from indijobhunter.domain.cities import city_by_id
from indijobhunter.domain.items import ContractType, OfferCandidate, RawItem, RemotePolicy
from indijobhunter.domain.output import SourceErrorKind

_SETTINGS_PATH = "settings"
# Sent by every source: an honest client name with a link to the project.
USER_AGENT = "IndiJobHunter/0.1 (+https://github.com/Bptmn/IndiJobHunter)"


class SourceError(Exception):
    """A source could not be read; `kind` is reported in the `source_failed` event."""

    def __init__(self, kind: SourceErrorKind, message: str) -> None:
        self.kind = kind
        self.message = message
        super().__init__(f"{kind.value}: {message}")


class CollectionStopped(BaseException):
    """A source's reading ended at once, as its run is stopping or pausing: raised before a
    request and during a wait, so a stop never waits for a collection minutes long. A
    `BaseException`, as `KeyboardInterrupt` is, so that no source's `except Exception` reads past
    it; the run's node turns it into the run's stop or pause."""


# Whether the run a source reads for is stopping or pausing: the graph sets it around each call to
# a source (`reading_until_the_run_ends`), the shared HTTP client and the sources' waits read it.
# A source called outside a run (a test, the benchmark) reads to its end.
_RUN_IS_ENDING: ContextVar[Callable[[], bool]] = ContextVar("run_is_ending", default=lambda: False)
# How long a wait sleeps between two looks at the run: a stop then waits a second at most.
WAIT_STEP_SECONDS = 1.0


@contextmanager
def reading_until_the_run_ends(run_is_ending: Callable[[], bool]) -> Iterator[None]:
    """Within it, a source ends its reading as soon as `run_is_ending()` is true."""
    token = _RUN_IS_ENDING.set(run_is_ending)
    try:
        yield
    finally:
        _RUN_IS_ENDING.reset(token)


def raise_if_the_run_is_ending() -> None:
    """Raise `CollectionStopped` when the run this source reads for is stopping or pausing."""
    if _RUN_IS_ENDING.get()():
        raise CollectionStopped()


def sleep_unless_the_run_ends(seconds: float) -> None:
    """`time.sleep`, in steps of a second at most, ending the reading as soon as its run is
    stopping or pausing: the pace between two requests (up to 20 seconds) and the waits after a
    refusal (up to a minute) never hold a stop. The default `sleep` of every source."""
    raise_if_the_run_is_ending()
    remaining = seconds
    while remaining > 0:
        step = min(remaining, WAIT_STEP_SECONDS)
        time.sleep(step)
        remaining -= step
        raise_if_the_run_is_ending()


@dataclass
class FetchResult:
    """What one collection returns: the items, each with the keywords that found it, and the new
    cursor."""

    items: list[RawItem]
    new_cursor: datetime | None
    truncated: bool = False  # True when the source stopped before reaching `since`


@dataclass(frozen=True)
class SearchArea:
    """Where a profile that refuses full remote works: its home city, by its id, name and
    country's code in the city table (`domain/cities.py`), and how far around it, in km."""

    city_id: int
    city: str
    country: str
    radius_km: int


@dataclass(frozen=True)
class SearchScope:
    """The profile's preferences for a search. The analysis filters apply all of it anyway, so
    a source sends only what its search honours without losing offers they would keep, or what a
    search that keeps its first results narrows to them (docs/sources.md, "The contract")."""

    contract_types: tuple[ContractType, ...] = (ContractType.FREELANCE,)
    # Codes of the places searched (`domain/places.py`): the profile's countries, or its home city's
    # country alone when it refuses full remote (`WorkModePolicy.countries_searched`).
    countries: tuple[str, ...] = ()
    work_modes: tuple[RemotePolicy, ...] = ()  # the modes the profile accepts; empty for any
    # The home area of a profile that refuses full remote, whose every offer elsewhere the filter
    # excludes: a source that keeps only a search's first results searches there (LinkedIn). None
    # while full remote is accepted.
    home_area: SearchArea | None = None

    @classmethod
    def from_profile(cls, profile: Profile) -> "SearchScope":
        policy = profile.work_mode
        area = policy.home_area if not policy.accepts_remote else None
        home = city_by_id(area.city_id) if area is not None else None
        return cls(
            contract_types=tuple(profile.contract_types),
            countries=tuple(policy.countries_searched()),
            work_modes=tuple(policy.accepted),
            home_area=(
                SearchArea(home.id, home.name, home.country, area.radius_km)
                if home is not None and area is not None
                else None
            ),
        )


@dataclass(frozen=True)
class SearchRequest:
    """What every source receives for one collection: the same keywords and preferences."""

    since: datetime  # tz-aware: return the items published after it
    keywords: tuple[str, ...] = ()  # used by sources with `supports_keywords`, ignored by others
    scope: SearchScope = field(default_factory=SearchScope)


class Source(Protocol):
    """What a source module provides to the graph (see `BaseSource` for the defaults)."""

    name: str
    supports_keywords: bool  # True when `fetch_offers` narrows its search with the keywords
    # True when `fetch_offer_details` reads facts its listing lacks for every offer, its text
    # listed in full included (Upwork's places for candidates, which only the job's own query
    # states): the graph then asks it for each offer that passed the relevance filter.
    reads_details_of_every_offer: bool

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        """Return the offers published after `request.since` plus the cursor to resume from."""
        ...

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        """Return `offer` completed from its detail page (`has_full_details` set to True).

        Called by the graph only for an offer of this source that passed the relevance filter,
        one offer at a time: one with `has_full_details` False, or any of a source that
        `reads_details_of_every_offer`, whose offer listed in full keeps its text and gains
        facts. When the details cannot be read (page gone, budget spent, site refusing), return
        the offer unchanged or raise a `SourceError`: the offer then carries on as listed.
        """
        ...

    def close(self) -> None:
        """Release what the source holds open (its HTTP clients). The assembly calls it on the
        sources it built once their run ends, whatever the outcome; nothing is fetched after."""
        ...


class BaseSource:
    """Shared defaults for sources: no keyword search, offers complete as listed, nothing held
    open."""

    name: str
    supports_keywords: bool = False
    reads_details_of_every_offer: bool = False

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        """Default: offers are complete as listed (see `Source.fetch_offer_details`)."""
        return offer

    def close(self) -> None:
        """Default: nothing to release (see `Source.close`)."""


class SourceOptions(BaseModel, extra="forbid"):
    """A source's options: its switch, and numbers that size what it reads, each with both bounds
    (`number_options`), as a click in the interface may set them."""

    enabled: bool = True


@dataclass(frozen=True)
class NumberOption:
    """One option of a source as a person sets it: a number between its bounds."""

    name: str
    default: float
    minimum: float
    maximum: float


def number_options(options_model: type[SourceOptions]) -> list[NumberOption]:
    """Every option of a source but its switch; each must be a number with a `ge` and an `le`
    bound, read from its JSON schema (`tests/test_source_conformance.py` checks every source's)."""
    options = []
    for name, rules in options_model.model_json_schema()["properties"].items():
        if name == "enabled":
            continue
        bounded = "minimum" in rules and "maximum" in rules
        if rules.get("type") not in ("integer", "number") or not bounded:
            raise TypeError(f"{options_model.__name__}.{name}: a number with both bounds")
        options.append(NumberOption(name, rules["default"], rules["minimum"], rules["maximum"]))
    return options


@dataclass(frozen=True)
class OptionText:
    """How the interface names one option of a source: a short label and a hint that says what it
    changes for the user."""

    label: str
    hint: str


# Where the source modules keep their logos (package data, served to the interface by the API).
LOGO_FOLDER = Path(__file__).with_name("logos")


@dataclass
class SourceSpec:
    """How a source module registers itself: name, options, constructor, URL key, and how the
    interface shows it, so that adding a source changes neither the core nor the interface."""

    name: str
    options_model: type[SourceOptions]
    factory: Callable[[Any], Source]  # validated options -> source, without touching the network
    # The key shared by every URL variant of one offer of this site (tracking parameters, slugs),
    # or None for a URL that is not one of its offers. Feeds the exact deduplication.
    url_key: Callable[[str], str | None] | None = None
    # The site's name as people write it ("Free-Work", "Codeur.com"); the interface shows it.
    display_name: str = ""
    # The site's own icon, square, SVG or PNG, in `LOGO_FOLDER`; and a variant for the dark theme
    # when the icon is too dark to read on it.
    logo: Path | None = None
    logo_on_dark: Path | None = None
    # What the site offers, in a short sentence for the user choosing their sources
    # (`tests/test_source_conformance.py` checks it is there).
    description: str = ""
    # The label and hint of each option but `enabled`, for the Sources page.
    options_text: dict[str, OptionText] = field(default_factory=dict)
    # True for a site of remote work only: a run whose profile refuses full remote leaves it out
    # (`runner.py`), as each of its offers would be excluded, and the Sources page says so.
    remote_only: bool = False


SOURCE_REGISTRY: dict[str, SourceSpec] = {}


def register_source(spec: SourceSpec) -> None:
    SOURCE_REGISTRY[spec.name] = spec


def option_defaults(registry: dict[str, SourceSpec] = SOURCE_REGISTRY) -> dict[str, dict[str, Any]]:
    """Each source's options as its module defaults them, its switch left out: the settings store
    of a source only what differs from these (`config.settings.overrides_of`)."""
    return {
        name: {option.name: option.default for option in number_options(spec.options_model)}
        for name, spec in registry.items()
    }


def build_sources(
    config: dict[str, dict[str, Any]],
    *,
    only: list[str] | None = None,
    registry: dict[str, SourceSpec] = SOURCE_REGISTRY,
) -> list[Source]:
    """Validate every configured source and instantiate the enabled ones.

    All problems are raised together in a single ConfigError. Factories must not touch the network.
    """
    issues: list[ConfigIssue] = []
    built: list[Source] = []
    for name, raw_options in config.items():
        spec = registry.get(name)
        if spec is None:
            known = ", ".join(sorted(registry)) or "none"
            issues.append(
                ConfigIssue(field=f"sources.{name}", message=f"unknown source (known: {known})")
            )
            continue
        try:
            options = spec.options_model.model_validate(raw_options or {})
        except ValidationError as exc:
            issues.extend(
                ConfigIssue(
                    field=".".join(["sources", name, *(str(p) for p in error["loc"])]),
                    message=error["msg"].removeprefix("Value error, "),
                )
                for error in exc.errors(include_url=False)
            )
            continue
        if options.enabled and (only is None or name in only):
            built.append(spec.factory(options))
    if issues:
        for source in built:  # never handed to anyone: released here
            source.close()
        raise ConfigError(Path(_SETTINGS_PATH), issues)
    return built
