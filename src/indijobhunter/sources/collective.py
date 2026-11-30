"""Collective.work source: a French job board that also gathers offers from other sites.

Collective.work lists missions posted on it directly (by freelance platforms such as LeHibou,
FreelanceRepublik, LittleBig Connection or Cherry Pick, by ESNs and by companies, often with
their daily rate) and offers it collects elsewhere (Free-Work, LinkedIn, Indeed, Welcome to the
Jungle, company career pages). Its search page calls the site's own API, `POST
https://api.collective.work/graphql` (`PublicPages_SearchJobs`), with the search as JSON
variables, and the source sends the same: `query` (the full text, description included, which the
site widens to related words: "GenAi" also matches "IA" and "intelligence artificielle"),
`contractTypes`, `locationsV3` (place ids), `sort` and `from` (30 offers a page, 1,500 a search at
most). The API answers a request only with the site's own `Origin` and `Referer`, and a page of 30
offers with their descriptions weighs about 110 kB, where the server-rendered page weighed 760.

A search is ranked by relevance within one of the site's time windows (the last 3 days, 7 days or
month), the smallest that covers the cursor less a day, since offers collected elsewhere are dated
by day: a daily run reads the last 3 days, and every page of it is read, up to
`max_pages_per_keyword`. The work-mode filter (`workPreferences`, the page's "Uniquement à
distance") is not sent: the site applies it to the modes it guesses for the offers it collects.

An offer posted on Collective states its work modes (`workPreferences`, one or several of
`REMOTE`, `HYBRID`, `ON_SITE`, shown as "Mode de travail : Télétravail, Hybride"), several of
them read as hybrid, and often its daily rate as free text (`budgetBrief`: "500", "750€ / jour",
"400-450", "< 400€ selon profil"), which the source reads as numbers.
An offer collected from another site keeps that site's address, so the deduplication recognises
it when that site is also a source. For those offers, Collective's own remote and contract
fields are guesses (every offer taken from Free-Work says "on site"), so they are not read.
Collected offers are dated by day only, at midnight: the window starts a day before the cursor,
and the deduplication drops what was already seen.
"""

import logging
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import Field

from indijobhunter.domain.items import ContractType, RawItem, RemotePolicy, SourceFacts
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.amounts import PLAUSIBLE_DAILY_RATE, euros
from indijobhunter.sources.base import (
    LOGO_FOLDER,
    BaseSource,
    FetchResult,
    OptionText,
    SearchRequest,
    SearchScope,
    SourceError,
    SourceOptions,
    SourceSpec,
    register_source,
    sleep_unless_the_run_ends,
)
from indijobhunter.sources.html import html_to_markdown
from indijobhunter.sources.http import PoliteHttpClient
from indijobhunter.sources.values import iso_datetime, searched_keywords

logger = logging.getLogger(__name__)

BASE_URL = "https://www.collective.work"  # its offer pages, and the origin its API asks for
API_URL = "https://api.collective.work/graphql"
# Without the site's own origin, the API answers HTTP 429 at once ("Rate limit exceeded").
_HEADERS = {"Origin": BASE_URL, "Referer": f"{BASE_URL}/"}
SEARCH_QUERY = """
query PublicPages_SearchJobs($data: PublicPages_SearchJobsInputType!) {
  results: PublicPages_SearchJobs(data: $data) {
    projects {
      id slug name description budgetBrief workPreferences expirationDate
      isPermanentContract contractTypes projectTypes language scrappedUrl publishedAt
      company { name }
      location { fullNameFrench }
    }
    pagination { total }
  }
}
"""
# Every field of the input the site's page sends, its filters off: the source sets its own.
_SEARCH_INPUT: dict[str, Any] = {
    "dailyRates": {"from": 0, "to": None},
    "salaryEur": {"frequency": "Yearly", "from": 0, "to": None},
    "companySize": {"from": 0, "to": None},
    "industries": [],
    "fundingStages": [],
    "startup": False,
    "investors": [],
    "exclusive": False,
    "locations": [],
    "locationsV3": [],
    "skills": [],
    "workPreferences": [],
    "hasDailyRate": False,
    "companies": [],
    "fromTopRecruiter": False,
    "contractType": "All",
    "contractTypes": [],
    "offerLanguages": [],
    "recruiterOrganizationId": None,
    "externalJobs": True,
    "isDefaultSearch": False,
}
_RESULTS_PER_PAGE = 30
_MAX_RESULTS = 1500  # past it the site answers its last page again
LOOKBACK_MARGIN_HOURS = 24.0  # offers collected elsewhere are dated by day only
# The site's time windows, each with how far back it reaches for sure (measured on 2026-11-26:
# 3.3 days, 7.3 days, and 27.9 days for the month). Its 24 hours never covers a cursor less a day.
_TIME_WINDOWS = (
    (timedelta(days=3), "RelevanceLast3Days"),
    (timedelta(days=7), "RelevanceLast7Days"),
    (timedelta(days=27), "RelevanceLastMonth"),
)
# Place ids of the location filter, read from the site's location picker (country code -> id).
LOCATIONS = {"FR": "cmkms5jqn0030hc5mlb9npa4a"}
_REMOTE_POLICIES = {
    "REMOTE": RemotePolicy.FULL_REMOTE,
    "HYBRID": RemotePolicy.HYBRID,
    "ON_SITE": RemotePolicy.ONSITE,
}
_OFFER_URL = re.compile(r"collective\.work/jobs?/(?:[a-z]{2}/)?([a-z0-9-]+)", re.IGNORECASE)
_AMOUNT = re.compile(r"\d[\d\s.]*")
_UPPER_BOUND = re.compile(r"<|\bmax|jusqu", re.IGNORECASE)
_LOWER_BOUND = re.compile(r">|\+|\bmin|partir|\bdès|\bfrom", re.IGNORECASE)
# A label in another unit or currency is not a daily rate in euros: left to the extraction.
_NOT_A_DAILY_RATE = re.compile(
    r"/\s*h\b|heure|hour|mois|month|\ban\b|année|year|£|\$|chf|usd|gbp", re.IGNORECASE
)
_HIDDEN_COMPANY = "confidentiel"
REQUEST_DELAY_SECONDS = 1.5


class CollectiveOptions(SourceOptions):
    """Collective.work options (`sources.collective` in `settings.yaml`)."""

    # Pages read per keyword, the most relevant first (30 offers a page, 50 pages at most).
    max_pages_per_keyword: int = Field(default=25, ge=1, le=_MAX_RESULTS // _RESULTS_PER_PAGE)


class CollectiveSource(BaseSource):
    """Collective.work missions through the site's own search API."""

    name = "collective"
    supports_keywords = True

    def __init__(
        self,
        options: CollectiveOptions,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._options = options
        self._http = PoliteHttpClient(
            min_delay_seconds=REQUEST_DELAY_SECONDS,
            max_delay_seconds=REQUEST_DELAY_SECONDS,
            headers=_HEADERS,
            client=client,
            sleep=sleep,
        )
        self._clock = clock
        self._pages_read = 0  # in the current collection

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        """Search each keyword in the smallest time window of the site that covers the cursor
        less a day. A refusal that outlasts the retries keeps the offers already read and holds
        the cursor."""
        self._http.start_collection()
        self._pages_read = 0
        started = self._clock()
        since = request.since - timedelta(hours=LOOKBACK_MARGIN_HOURS)
        sort, covers_cursor = _time_window(started - since)
        if not covers_cursor:
            logger.warning(
                "collective: the cursor is older than the site's longest window (a month); "
                "older offers were not read"
            )
        filters = _search_filters(request.scope)
        freelance_only = set(request.scope.contract_types) == {ContractType.FREELANCE}
        items: dict[str, RawItem] = {}
        newest: datetime | None = None
        try:
            for keyword in searched_keywords(request.keywords):
                for item in self._search_offers(keyword, sort, filters, freelance_only):
                    if item.published_at <= since:
                        continue
                    kept = items.setdefault(item.native_id, item)
                    if keyword not in kept.keywords:  # a search may list an offer twice
                        kept.keywords.append(keyword)
                    newest = max(newest or item.published_at, item.published_at)
        except SourceError as exc:
            # A refusal (HTTP 429 or 5xx after the waits, 401, 403) or a network failure keeps
            # what was read, as a long collection (some 80 pages) may meet one late; a changed
            # answer, or a failure before any page was read, fails the source.
            if exc.kind is SourceErrorKind.UNEXPECTED_FORMAT or not self._pages_read:
                raise
            logger.warning(
                "collective: search stopped, %s (%d pages read, %d offers kept)",
                exc.message,
                self._pages_read,
                len(items),
            )
            # Unlike the page cap, a refusal leaves part of the window unread: the cursor holds,
            # so the next run reads it again, and the deduplication drops what this one kept.
            return FetchResult(items=list(items.values()), new_cursor=None, truncated=True)
        if not request.keywords:
            logger.info("collective: no keywords given, nothing to search")
        # Never truncated: a search is read by relevance within a window that ends now, so what a
        # cap leaves out is the least relevant, which reading the window again (what a truncated
        # collection makes the next run do) would leave out too, and the site serves nothing older
        # than its month.
        return FetchResult(
            items=list(items.values()), new_cursor=min(newest, started) if newest else None
        )

    def close(self) -> None:
        self._http.close()

    def _search_offers(
        self, keyword: str, sort: str, filters: dict[str, Any], freelance_only: bool
    ) -> Iterator[RawItem]:
        """Every page of one keyword's search, to its total or the page cap, the most relevant
        first, page after page, so a refusal keeps the pages before it.

        With `freelance_only`, an offer the site does not mark `FREELANCE` is dropped: its
        "Freelance / Contract" filter also returns fixed-term jobs ("CONTRACT"), and collected
        offers in any contract.
        """
        pages = self._options.max_pages_per_keyword
        for page in range(pages):
            start = page * _RESULTS_PER_PAGE
            variables = {**filters, "query": keyword, "sort": sort, "from": start}
            projects, total = self._fetch_results_page(variables)
            self._pages_read += 1
            yield from (
                item
                for item, contracts in projects
                if not freelance_only or "FREELANCE" in contracts
            )
            if len(projects) < _RESULTS_PER_PAGE or start + len(projects) >= total:
                if total >= _MAX_RESULTS:
                    logger.info(
                        "collective: keyword %r has more results than the site serves (%d), "
                        "the most relevant read",
                        keyword,
                        _MAX_RESULTS,
                    )
                return
        logger.info(
            "collective: read %d pages of %d results for keyword %r, the most relevant",
            pages,
            total,
            keyword,
        )

    def _fetch_results_page(
        self, variables: dict[str, Any]
    ) -> tuple[list[tuple[RawItem, list[str]]], int]:
        """One page of results, each offer with the contract types the site gives it, and the
        search's total (at most 1,500)."""
        payload = self._http.post_json(
            API_URL,
            {"query": SEARCH_QUERY, "variables": {"data": {**_SEARCH_INPUT, **variables}}},
        )
        try:
            if payload.get("errors"):
                messages = [error.get("message") for error in payload["errors"]]
                raise ValueError(f"the API refused the search: {messages}")
            results = payload["data"]["results"]
            total = int(results["pagination"]["total"])
            projects = [
                (self._offer_from_project(project), list(project.get("contractTypes") or []))
                for project in results["projects"]
            ]
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable search results: {exc!r}"
            ) from exc
        return projects, total

    def _offer_from_project(self, project: Any) -> RawItem:
        """One offer of a results page; a value of the wrong shape is the site's changed answer."""
        try:
            return self._map_project(project)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable offer: {exc!r}"
            ) from exc

    def _map_project(self, project: dict[str, Any]) -> RawItem:
        collected_from = project.get("scrappedUrl")
        company = (project.get("company") or {}).get("name")
        location = (project.get("location") or {}).get("fullNameFrench")
        brief = None if collected_from else project.get("budgetBrief")
        rate_min, rate_max = daily_rate_bounds(brief)
        extra: dict[str, Any] = {}
        if brief and rate_min is None and rate_max is None:
            # Unread, the label is left to the extraction, which the offer text overrides.
            extra["daily_rate_label"] = brief
        if project.get("expirationDate"):
            extra["expires_at"] = project["expirationDate"]
        facts = SourceFacts(
            company=None if (company or "").casefold() == _HIDDEN_COMPANY else company,
            locality=location,
            skills=[t.replace("_", " ").lower() for t in project.get("projectTypes") or []],
            language=project.get("language"),
            extra=extra,
        )
        if not collected_from:  # Collective's own fields describe its own offers only
            facts = facts.model_copy(
                update={
                    "remote_policy": _remote_policy(project.get("workPreferences") or []),
                    "contract_types": _contract_types(project),
                    "daily_rate_min": rate_min,
                    "daily_rate_max": rate_max,
                }
            )
        return RawItem(
            source=self.name,
            native_id=project["id"],
            url=collected_from or f"{BASE_URL}/jobs/fr/{project['slug']}",
            published_at=iso_datetime(project["publishedAt"]),
            title=project["name"],
            text=html_to_markdown(project.get("description")),
            facts=facts,
        )


def _time_window(age: timedelta) -> tuple[str, bool]:
    """The site's smallest time window that reaches `age` back, and whether one does (past a
    month, the month's window, older offers unread)."""
    for span, sort in _TIME_WINDOWS:
        if age <= span:
            return sort, True
    return _TIME_WINDOWS[-1][1], False


def _search_filters(scope: SearchScope) -> dict[str, Any]:
    """The profile's preferences as Collective filters: freelance only, and its countries when the
    site knows each of them (a country it does not know would lose its offers). No work mode: the
    site would apply its guesses for the offers it collects, which lose missions the profile can
    take."""
    filters: dict[str, Any] = {}
    if set(scope.contract_types) == {ContractType.FREELANCE}:
        filters["contractTypes"] = ["FREELANCE_CONTRACT"]
    if scope.countries and all(country in LOCATIONS for country in scope.countries):
        filters["locationsV3"] = [LOCATIONS[country] for country in scope.countries]
    return filters


def _remote_policy(work_preferences: list[str]) -> RemotePolicy | None:
    """The offer's work mode: the one it allows, or hybrid when it allows several.

    Several modes ("Télétravail, Hybride", "Hybride, Sur site") never confirm full remote, even
    with remote among them, so they read as hybrid: only an offer stating no mode is left to the
    text.
    """
    modes = {_REMOTE_POLICIES[mode] for mode in work_preferences if mode in _REMOTE_POLICIES}
    if len(modes) == 1:
        return modes.pop()
    return RemotePolicy.HYBRID if modes else None


def daily_rate_bounds(budget_brief: str | None) -> tuple[float | None, float | None]:
    """The daily rate of a `budgetBrief` label as (min, max), or (None, None) when unclear.

    The site's rate field is a daily rate in euros: one amount is both bounds, unless it is an
    upper bound ("< 400€", "max 504 €") or a lower one ("à partir de 450", "500+"); two amounts
    are a range. Since a read rate can exclude the offer, anything else reads as unclear: an
    hourly, monthly or yearly figure, another currency, an implausible daily rate, three amounts.
    """
    if not budget_brief or _NOT_A_DAILY_RATE.search(budget_brief):
        return None, None
    amounts = [euros(m.group()) for m in _AMOUNT.finditer(budget_brief)]
    low, high = PLAUSIBLE_DAILY_RATE
    if not amounts or len(amounts) > 2 or any(not low <= a <= high for a in amounts):
        return None, None
    if len(amounts) == 2:
        return min(amounts), max(amounts)
    if _UPPER_BOUND.search(budget_brief):
        return None, amounts[0]
    if _LOWER_BOUND.search(budget_brief):
        return amounts[0], None
    return amounts[0], amounts[0]


def _contract_types(project: dict[str, Any]) -> list[ContractType]:
    if project.get("isPermanentContract"):
        return [ContractType.PERMANENT]
    # "CONTRACT" covers freelance and fixed-term work alike: the extraction reads the text.
    return [ContractType.FREELANCE] if "FREELANCE" in (project.get("contractTypes") or []) else []


def offer_url_key(url: str) -> str | None:
    """The key shared by every address of one Collective offer (see `SourceSpec.url_key`)."""
    match = _OFFER_URL.search(url)
    return f"site:collective:{match.group(1)}" if match else None


register_source(
    SourceSpec(
        "collective",
        CollectiveOptions,
        CollectiveSource,
        url_key=offer_url_key,
        display_name="Collective.work",
        logo=LOGO_FOLDER / "collective.svg",
        logo_on_dark=LOGO_FOLDER / "collective-on-dark.svg",
        description={
            "en": (
                "A French board of freelance missions, often with their daily rate, posted by "
                "platforms, consultancies and companies."
            ),
            "fr": (
                "Un site français de missions freelance, souvent avec leur TJM, publiées par des "
                "plateformes, des ESN et des entreprises."
            ),
        },
        options_text={
            "max_pages_per_keyword": OptionText(
                label={"en": "Pages per keyword", "fr": "Pages par mot-clé"},
                hint={
                    "en": "30 offers a page, the most relevant first; 50 pages at most.",
                    "fr": "30 offres par page, les plus pertinentes d'abord ; 50 pages au plus.",
                },
            ),
        },
    )
)
