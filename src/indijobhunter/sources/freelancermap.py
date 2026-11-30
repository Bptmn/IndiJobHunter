"""freelancermap source: the IT project board of the German-speaking market, from its search page.

freelancermap (freelancermap.com in English, the same projects as freelancermap.de) lists IT
contract projects, mostly in Germany, posted by agencies and companies. Its search page
(`/projects`) is rendered on the server with its results embedded as JSON (the `ProjectSearch`
component), full descriptions included, and echoes the filters it understood, which is how each
parameter was checked: `query` (all its words required), `created` (published within that many
days, any number), `remoteInPercent[]` (`100` fully remote, `1` hybrid, `0` on site),
`projectContractTypes[]` (`contracting`, `permanent_position`, `employee_leasing`),
`continents[]` (`1` Europe), `excludeDachProjects` (the English site hides German, Austrian and
Swiss projects unless it is `0`) and `sort` (`1`, newest first).

Signed out, a search shows its first 22 projects only (`pagenr` brings the first page back): a
search whose count goes past them, with the oldest shown still after the cursor, is reported as
truncated, its newest projects kept. A daily run's window, a day or two, stays under that limit.
The work-mode filter sends only the modes the profile accepts: `0` also holds the projects that
state no remote share, and adding it would pass the limit every day for a broad keyword, so a
profile that refuses on site misses the projects whose mode is only in their text. A project
names its poster, a person: the name is never read.
"""

import json
import logging
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from indijobhunter.domain.items import (
    ContractType,
    RawItem,
    RemotePolicy,
    SourceFacts,
    duration_of,
)
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.domain.places import EUROPEAN_COUNTRIES, countries_in
from indijobhunter.sources.base import (
    LOGO_FOLDER,
    BaseSource,
    FetchResult,
    SearchRequest,
    SearchScope,
    SourceError,
    SourceOptions,
    SourceSpec,
    register_source,
    sleep_unless_the_run_ends,
)
from indijobhunter.sources.html import html_to_markdown
from indijobhunter.sources.http import PoliteHttpClient, QueryPairs
from indijobhunter.sources.values import clean_text, iso_datetime, searched_keywords

logger = logging.getLogger(__name__)

BASE_URL = "https://www.freelancermap.com"
SEARCH_PATH = "/projects"
REQUEST_DELAY_SECONDS = 2.0
EUROPE_CONTINENT = "1"
SECONDS_PER_DAY = 86_400
_COMPONENT = re.compile(r'data-component-name="ProjectSearch"[^>]*>(.*?)</script>', re.DOTALL)
# The board's work-mode filter values; a project states its remote share in percent.
_REMOTE_FILTER = {
    RemotePolicy.FULL_REMOTE: "100",
    RemotePolicy.HYBRID: "1",
    RemotePolicy.ONSITE: "0",
}
CONTRACTS = {
    ContractType.FREELANCE: "contracting",
    ContractType.PERMANENT: "permanent_position",
}
_CONTRACT_TYPES = {value: contract for contract, value in CONTRACTS.items()}
_OFFER_URL = re.compile(r"freelancermap\.(?:com|de)/(?:project|projekt)/([^/?#]+)", re.IGNORECASE)


class FreelancermapOptions(SourceOptions):
    """freelancermap options (`sources.freelancermap` in `settings.yaml`): none but `enabled`."""


class FreelancermapSource(BaseSource):
    """freelancermap's IT projects through its server-rendered search page."""

    name = "freelancermap"
    supports_keywords = True

    def __init__(
        self,
        options: FreelancermapOptions,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._options = options
        self._http = PoliteHttpClient(
            min_delay_seconds=REQUEST_DELAY_SECONDS,
            max_delay_seconds=REQUEST_DELAY_SECONDS,
            client=client,
            sleep=sleep,
        )
        self._clock = clock

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        """Read one search per keyword over the days since the cursor, newest first."""
        self._http.start_collection()
        fetch_started = self._clock()
        # A day more than the window, whether the site counts whole days or periods of 24 hours:
        # what is older than the cursor is dropped below.
        days = math.ceil((fetch_started - request.since).total_seconds() / SECONDS_PER_DAY) + 1
        filters = [("created", str(max(days, 2))), *_scope_filters(request.scope)]
        merged: dict[str, RawItem] = {}
        truncated = False
        for keyword in searched_keywords(request.keywords):
            projects, count = self._search_projects(keyword, filters)
            shown = [self._offer_from_project(project) for project in projects]
            # Newest first: the window was not all shown when the oldest project shown is still
            # after the cursor.
            oldest_shown = shown[-1].published_at if shown else None
            if count > len(shown) and oldest_shown is not None and oldest_shown > request.since:
                truncated = True
                logger.warning(
                    "freelancermap: %d projects for %r over %d days, the newest %d shown signed "
                    "out; the older ones were not read",
                    count,
                    keyword,
                    days,
                    len(shown),
                )
            for item in shown:
                if item.published_at <= request.since:
                    continue
                kept = merged.setdefault(item.native_id, item)
                if keyword not in kept.keywords:
                    kept.keywords.append(keyword)
        newest = max((item.published_at for item in merged.values()), default=None)
        # The searches run one after another: a project published meanwhile for an earlier
        # keyword must not fall behind the cursor. Re-reading the overlap is free (dedup).
        if newest is not None:
            newest = min(newest, fetch_started)
        return FetchResult(items=list(merged.values()), new_cursor=newest, truncated=truncated)

    def close(self) -> None:
        self._http.close()

    def _search_projects(self, keyword: str, filters: QueryPairs) -> tuple[list[Any], int]:
        """The projects a search shows, and how many it found."""
        params: QueryPairs = [("query", keyword), *filters, ("excludeDachProjects", "0")]
        response = self._http.get(f"{BASE_URL}{SEARCH_PATH}", [*params, ("sort", "1")])
        if response is None:
            raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, "the search page is missing")
        match = _COMPONENT.search(response.text)
        try:
            if match is None:
                raise ValueError("no ProjectSearch component in the page")
            result = json.loads(match.group(1))["initialState"]["result"]
            return list(result["projects"]), int(result["count"])
        except (ValueError, KeyError, TypeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable search results: {exc!r}"
            ) from exc

    def _offer_from_project(self, project: Any) -> RawItem:
        try:
            return self._map_project(project)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable project: {exc!r}"
            ) from exc

    def _map_project(self, project: dict[str, Any]) -> RawItem:
        terms = project.get("projectContractType") or {}
        country = project.get("country") or {}
        extra: dict[str, Any] = {}
        months = project.get("duration")  # whole months; a JSON `true` is an int to Python
        if isinstance(months, bool) or not isinstance(months, int) or months <= 0:
            months = None
        if months is not None:
            extra["duration_months"] = months
        if start := clean_text(project.get("beginningText")):
            extra["start"] = start
        contract = _CONTRACT_TYPES.get(str(terms.get("type")))
        if terms.get("type") and contract is None:
            # Employee leasing: the person is hired by the agency, a label the text overrides.
            extra["employment_type_label"] = str(terms["type"]).replace("_", " ")
        skills = [
            name
            for skill in project.get("skills") or []
            if isinstance(skill, dict) and (name := clean_text(skill.get("en")))
        ]
        return RawItem(
            source=self.name,
            native_id=str(project["id"]),
            url=f"{BASE_URL}{project['links']['project']}",
            published_at=iso_datetime(project["created"]),
            title=project.get("title"),
            text=html_to_markdown(project.get("description")),
            facts=SourceFacts(
                company=clean_text(project.get("company")),
                locality=clean_text(project.get("city")),
                country=clean_text(country.get("nameEn")),
                remote_policy=_remote_policy(terms.get("remoteInPercent")),
                contract_types=[contract] if contract else [],
                skills=skills,
                duration=duration_of(months) if months is not None else None,
                extra=extra,
            ),
        )


def offer_url_key(url: str) -> str | None:
    """The key shared by every address of one freelancermap project (`SourceSpec.url_key`)."""
    match = _OFFER_URL.search(url)
    return f"site:freelancermap:{match.group(1).lower()}" if match else None


def _scope_filters(scope: SearchScope) -> QueryPairs:
    """The profile's work modes when it refuses one, its contract types and, when its countries
    are all European, Europe."""
    refuses_a_mode = not set(_REMOTE_FILTER) <= set(scope.work_modes)
    filters: QueryPairs = [
        ("remoteInPercent[]", _REMOTE_FILTER[mode])
        for mode in scope.work_modes
        if refuses_a_mode and mode in _REMOTE_FILTER
    ]
    filters += [
        ("projectContractTypes[]", CONTRACTS[contract])
        for contract in scope.contract_types
        if contract in CONTRACTS
    ]
    countries = {c for code in scope.countries for c in countries_in(code)}
    if countries and countries <= EUROPEAN_COUNTRIES:
        filters.append(("continents[]", EUROPE_CONTINENT))
    return filters


def _remote_policy(percent: Any) -> RemotePolicy | None:
    """The remote share as a work mode: all of it fully remote, a part hybrid. None is no mode:
    many projects that state their mode only in their text say 0 % (a UK agency's "Remote -
    Outside IR35" contract among them), so 0 % is not read as on site."""
    if not isinstance(percent, int) or isinstance(percent, bool) or percent <= 0:
        return None
    return RemotePolicy.FULL_REMOTE if percent >= 100 else RemotePolicy.HYBRID


register_source(
    SourceSpec(
        "freelancermap",
        FreelancermapOptions,
        FreelancermapSource,
        url_key=offer_url_key,
        display_name="freelancermap",
        logo=LOGO_FOLDER / "freelancermap.png",
        description={
            "en": (
                "IT contract projects of the German-speaking market, some fully remote and in "
                "English."
            ),
            "fr": (
                "Des projets IT en freelance du marché germanophone, certains en full remote et en"
                " anglais."
            ),
        },
    )
)
