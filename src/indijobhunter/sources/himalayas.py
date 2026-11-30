"""Himalayas source: a remote job board's free public search API, documented for integrations.

Himalayas lists remote jobs only, from companies worldwide, many of them contract roles open to
Europe. Its search API (`GET https://himalayas.app/jobs/api/search`, documented, no key needed
within its rate limit) takes `q` (free text), `country` (an ISO code or a country name: the
jobs open to candidates based there, worldwide ones included; a region such as Europe is
refused), `employment_type` (`Contractor`, `Full Time`, `Part Time`, `Temporary`, `Intern`...,
several joined by commas: a repeated parameter keeps only the last), `sort=recent` and `page`
(20 jobs a page). `sort=recent` is only roughly in date order, so each search is read to its
last page, up to `max_pages_per_search`.

A job carries its full description (sanitised HTML), its employment type, the countries its
candidates must be based in (empty for anywhere), its seniority and its pay with a period
(hourly, weekly, fortnightly, monthly or annual: never a day rate, so the pay stays a label).
`pubDate` is when the job was last updated, the date the cursor reads. Every job is remote.
"""

import logging
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import Field

from indijobhunter.domain.items import ContractType, RawItem, RemotePolicy, SourceFacts
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.domain.places import (
    EUROPEAN_COUNTRIES,
    WORLDWIDE,
    countries_in,
    place_codes,
    place_name,
)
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
from indijobhunter.sources.http import PoliteHttpClient, QueryPairs
from indijobhunter.sources.values import clean_text, json_number, searched_keywords

logger = logging.getLogger(__name__)

SEARCH_URL = "https://himalayas.app/jobs/api/search"
JOBS_PER_PAGE = 20
# Without a key the API answers about 30 requests a minute that its cache does not serve, then
# HTTP 429 with `Retry-After: 20` (measured on 2026-11-11; its documentation says 60): one request
# every 3 seconds stays under it, and a refusal is waited out for 20 seconds, then a minute.
REQUEST_DELAY_SECONDS = 3.0
RETRY_WAITS = (20.0, 60.0)

# The API's `employment_type` values.
CONTRACTS = {
    ContractType.FREELANCE: "Contractor",
    ContractType.PERMANENT: "Full Time",
    ContractType.FIXED_TERM: "Temporary",
    ContractType.INTERNSHIP: "Intern",
}
_CONTRACT_TYPES = {value: contract for contract, value in CONTRACTS.items()}
# A list of candidate countries longer than this is summed up rather than listed.
MAX_COUNTRIES_LISTED = 12
# The places the site's Europe holds beyond the project's European countries (measured).
SITE_EUROPE_EXTRAS = frozenset({"AX", "BY", "FO", "GG", "GI", "IM", "JE", "RU", "SJ"})
_OFFER_URL = re.compile(r"himalayas\.app/companies/([^/?#]+)/jobs/([^/?#]+)", re.IGNORECASE)


class HimalayasOptions(SourceOptions):
    """Himalayas options (`sources.himalayas` in `settings.yaml`)."""

    # Pages of 20 jobs read per search (one per keyword and country).
    max_pages_per_search: int = Field(default=5, ge=1, le=25)


class HimalayasSource(BaseSource):
    """Himalayas remote jobs through its public search API."""

    name = "himalayas"
    supports_keywords = True

    def __init__(
        self,
        options: HimalayasOptions,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._options = options
        self._http = PoliteHttpClient(
            min_delay_seconds=REQUEST_DELAY_SECONDS,
            max_delay_seconds=REQUEST_DELAY_SECONDS,
            retry_waits=RETRY_WAITS,
            client=client,
            sleep=sleep,
        )
        self._clock = clock
        self._pages_read = 0  # in the current collection

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        """Read one search per keyword and country; keep the jobs updated since the cursor. A
        refusal that outlasts the retries keeps the jobs already read and holds the cursor."""
        self._http.start_collection()
        self._pages_read = 0
        fetch_started = self._clock()
        filters = _contract_filter(request.scope)
        merged: dict[str, RawItem] = {}
        # No country in the profile: one search over every country.
        countries: list[str | None] = [*_search_countries(request.scope)] or [None]
        try:
            for keyword in searched_keywords(request.keywords):
                for country in countries:
                    for job in self._search_jobs(keyword, country, filters):
                        item = self._offer_from_job(job)
                        if item.published_at <= request.since:
                            continue
                        kept = merged.setdefault(item.native_id, item)
                        if keyword not in kept.keywords:  # found again in another country
                            kept.keywords.append(keyword)
        except SourceError as exc:
            # A refusal (HTTP 429, 401, 403, or 5xx after the waits) or a network failure keeps
            # what was read; a changed answer, or a failure before any page was read, fails the
            # source. Pages read with only older jobs count: the searches did answer.
            if exc.kind is SourceErrorKind.UNEXPECTED_FORMAT or not self._pages_read:
                raise
            logger.warning(
                "himalayas: search stopped, %s (%d pages read, %d jobs kept)",
                exc.message,
                self._pages_read,
                len(merged),
            )
            # The cursor holds: the next run reads the whole window again, and the dedup drops
            # what this one kept.
            return FetchResult(items=list(merged.values()), new_cursor=None, truncated=True)
        newest = max((item.published_at for item in merged.values()), default=None)
        # The searches run one after another: a job updated meanwhile for an earlier search must
        # not fall behind the cursor. Re-reading the overlap is free thanks to the dedup.
        if newest is not None:
            newest = min(newest, fetch_started)
        # The page cap is never reported as truncated: every run reads each search whatever the
        # cursor, so the cap leaves out the jobs past it in the site's order, not a part of the
        # window.
        return FetchResult(items=list(merged.values()), new_cursor=newest)

    def close(self) -> None:
        self._http.close()

    def _search_jobs(self, keyword: str, country: str | None, filters: QueryPairs) -> Iterator[Any]:
        """The jobs of one search, page after page, up to the page cap."""
        base: QueryPairs = [("q", keyword), *filters, ("sort", "recent")]
        if country:
            base.append(("country", country))
        for page in range(1, self._options.max_pages_per_search + 1):
            payload = self._http.get_json(SEARCH_URL, [*base, ("page", page)])
            try:
                listed = list(payload["jobs"])
                total = int(payload["totalCount"])
            except (KeyError, TypeError, ValueError) as exc:
                raise SourceError(
                    SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable search results: {exc!r}"
                ) from exc
            self._pages_read += 1
            yield from listed
            if not listed or page * JOBS_PER_PAGE >= total:
                return
        logger.info(
            "himalayas: read %d pages of %r in %s, the first in the site's order",
            self._options.max_pages_per_search,
            keyword,
            country or "every country",
        )

    def _offer_from_job(self, job: Any) -> RawItem:
        try:
            return self._map_job(job)
        # An absurd timestamp fails as OverflowError or OSError, depending on the platform.
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable job: {exc!r}"
            ) from exc

    def _map_job(self, job: dict[str, Any]) -> RawItem:
        url = job["guid"]
        match = _OFFER_URL.search(url)
        if match is None:
            raise ValueError(f"unexpected job address {url!r}")
        extra: dict[str, Any] = {}
        pay = _pay_label(job)
        if pay:
            extra["pay_label"] = pay  # never a day rate: the text decides
        candidates = _candidate_countries(job.get("locationRestrictions") or [])
        extra["candidates_based_in"] = candidates
        seniority = ", ".join(s for s in job.get("seniority") or [] if isinstance(s, str))
        if seniority:
            extra["seniority"] = seniority
        contract = _CONTRACT_TYPES.get(str(job.get("employmentType")))
        return RawItem(
            source=self.name,
            native_id=f"{match.group(1)}/{match.group(2)}",
            url=url,
            published_at=datetime.fromtimestamp(int(job["pubDate"]), UTC),
            title=job.get("title"),
            text=html_to_markdown(job.get("description")) or str(job.get("excerpt") or ""),
            facts=SourceFacts(
                company=clean_text(job.get("companyName")),
                remote_policy=RemotePolicy.FULL_REMOTE,  # Himalayas lists remote jobs only
                contract_types=[contract] if contract else [],
                extra=extra,
            ),
        )


def offer_url_key(url: str) -> str | None:
    """The key shared by every address of one Himalayas job (see `SourceSpec.url_key`)."""
    match = _OFFER_URL.search(url)
    return f"site:himalayas:{match.group(1).lower()}/{match.group(2).lower()}" if match else None


def _search_countries(scope: SearchScope) -> list[str]:
    """The profile's countries as the API's `country` values, none for every country. The API
    refuses regions: the world means every country, and Europe is left out, since a job open to
    it is open to each of its countries (a profile with Europe alone searches every country)."""
    if WORLDWIDE in scope.countries:
        return []
    return [code for code in scope.countries if code in countries_in(WORLDWIDE)]


def _contract_filter(scope: SearchScope) -> QueryPairs:
    """The profile's contract types as one comma-separated `employment_type` value."""
    values = [CONTRACTS[c] for c in scope.contract_types if c in CONTRACTS]
    return [("employment_type", ",".join(values))] if values else []


def _candidate_countries(names: list[Any]) -> str:
    """Where candidates must be based, short enough to read: anywhere, Europe (with any other
    countries), the names, or how many countries.

    The site's Europe is 52 places: nearly all of Europe's countries (the Vatican written its own
    way), plus Belarus, Russia and small territories (Jersey, the Faroe Islands), read as Europe."""
    if not names:
        return "anywhere"
    codes = set(place_codes([n for n in names if isinstance(n, str)]))
    if len(codes & EUROPEAN_COUNTRIES) >= len(EUROPEAN_COUNTRIES) - 2:
        others = sorted(codes - EUROPEAN_COUNTRIES - SITE_EUROPE_EXTRAS)
        if not others:
            return "Europe"
        if len(others) <= MAX_COUNTRIES_LISTED:
            return ", ".join(["Europe", *(place_name(code) for code in others)])
    if len(names) > MAX_COUNTRIES_LISTED:
        return f"{len(names)} countries"
    return ", ".join(str(n) for n in names)


def _pay_label(job: dict[str, Any]) -> str | None:
    """The pay as the site states it ("7500 EUR monthly"), or None when it states none."""
    amounts = [
        f"{value:g}"
        for value in (json_number(job.get("minSalary")), json_number(job.get("maxSalary")))
        if value is not None
    ]
    if not amounts:
        return None
    parts = [" - ".join(dict.fromkeys(amounts)), job.get("currency"), job.get("salaryPeriod")]
    return " ".join(str(part) for part in parts if part)


register_source(
    SourceSpec(
        "himalayas",
        HimalayasOptions,
        HimalayasSource,
        url_key=offer_url_key,
        display_name="Himalayas",
        logo=LOGO_FOLDER / "himalayas.png",
        description={
            "en": (
                "Remote jobs only, from companies worldwide, many of them contracts open to Europe."
            ),
            "fr": (
                "Uniquement des postes en télétravail, d'entreprises du monde entier, dont "
                "beaucoup de contrats ouverts à l'Europe."
            ),
        },
        remote_only=True,
        options_text={
            "max_pages_per_search": OptionText(
                label={"en": "Pages per search", "fr": "Pages par recherche"},
                hint={
                    "en": "20 jobs a page, one search per keyword and country.",
                    "fr": "20 offres par page, une recherche par mot-clé et par pays.",
                },
            ),
        },
    )
)
