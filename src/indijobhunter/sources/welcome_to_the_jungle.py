"""Welcome to the Jungle source: the public API behind its job preview, read without an account.

Welcome to the Jungle shows visitors the jobs matching a job title (`/fr/get-started/jobs-preview`)
from its public API, `GET /api/v3/public/jobs` on `api.welcometothejungle.com`, which answers
without a session. Its parameters come from the site's JavaScript, each checked: `job_title`
(required) searches by meaning rather than by word and keeps the jobs above a relevance cut-off
("Comptable" finds no freelance job, "AI agents" finds estate agents too); `contract_type[]`
filters the contract (`freelance`); `page` pages the results 10 at a time, ranked by relevance,
with no date order nor date filter, so each search is read to its last page, up to
`max_pages_per_keyword`. The endpoint ignores its remote filter.

A listed job states its contract, its remote policy (`fulltime` is fully remote), its office,
its publication time and, when set, its pay (per day, in euros, a daily rate). Its text comes from
the detail endpoint, `GET /api/v3/organizations/<company slug>/jobs/<job slug>`, read only for
the offers that passed the relevance filter: the item's `native_id` is that path. The detail also
gives `apply_url` for a job applied to on another site (the employer's careers site or its own
ATS), null for one applied to on Welcome to the Jungle. Collective.work
copies its jobs at `/jobs/<reference>`; this source gives `/fr/jobs/<reference>`, and both
addresses share one key, so the deduplication merges the copies with the job read here.
"""

import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import Field

from indijobhunter.domain.items import (
    ContractType,
    MissionDuration,
    OfferCandidate,
    RawItem,
    RemotePolicy,
    SourceFacts,
    duration_of,
)
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.amounts import PLAUSIBLE_DAILY_RATE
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
from indijobhunter.sources.values import clean_text, iso_datetime, json_number, searched_keywords

logger = logging.getLogger(__name__)

API_URL = "https://api.welcometothejungle.com"
SEARCH_PATH = "/api/v3/public/jobs"
DETAIL_PATH = "/api/v3/organizations/{company}/jobs/{job}"
# The site's own address of a job: it redirects to the job's page on the site.
JOB_URL = "https://www.welcometothejungle.com/fr/jobs/{reference}"
REQUEST_DELAY_SECONDS = 1.0

# The API's `contract_type` values (the site's form lists them; `full_time` is shown as "CDI").
CONTRACTS = {
    ContractType.FREELANCE: "freelance",
    ContractType.PERMANENT: "full_time",
    ContractType.FIXED_TERM: "temporary",
    ContractType.INTERNSHIP: "internship",
    ContractType.APPRENTICESHIP: "apprenticeship",
}
_CONTRACT_TYPES = {value: contract for contract, value in CONTRACTS.items()}
# The API's `remote` values, as the site labels them: "fulltime" is fully remote, "partial" a few
# days at home, "punctual" occasional remote work, "no" none; "unknown" states nothing.
_REMOTE_POLICIES = {
    "fulltime": RemotePolicy.FULL_REMOTE,
    "partial": RemotePolicy.HYBRID,
    "punctual": RemotePolicy.HYBRID,
    "no": RemotePolicy.ONSITE,
}
_OFFER_URL = re.compile(
    r"welcometothejungle\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?jobs/"
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.IGNORECASE,
)


class WelcomeToTheJungleOptions(SourceOptions):
    """Welcome to the Jungle options (`sources.welcome_to_the_jungle` in `settings.yaml`)."""

    # Pages of 10 jobs read per keyword, by relevance: a broad title can match hundreds.
    max_pages_per_keyword: int = Field(default=10, ge=1, le=50)


class WelcomeToTheJungleSource(BaseSource):
    """Welcome to the Jungle jobs through the public API of its job preview."""

    name = "welcome_to_the_jungle"
    supports_keywords = True

    def __init__(
        self,
        options: WelcomeToTheJungleOptions,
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
        """Read every page of one search per keyword; keep the jobs published since the cursor."""
        self._http.start_collection()
        fetch_started = self._clock()
        contract_filter = _contract_filter(request.scope)
        merged: dict[str, RawItem] = {}
        for keyword in searched_keywords(request.keywords):
            for job in self._search_jobs(keyword, contract_filter):
                item = self._offer_from_job(job)
                if item.published_at <= request.since:
                    continue
                kept = merged.setdefault(item.native_id, item)
                if keyword not in kept.keywords:  # a search may list a job twice
                    kept.keywords.append(keyword)
        newest = max((item.published_at for item in merged.values()), default=None)
        # The searches run one after another: a job published meanwhile for an earlier keyword
        # must not fall behind the cursor. Re-reading the overlap is free thanks to the dedup.
        if newest is not None:
            newest = min(newest, fetch_started)
        # Never truncated: every run reads each search by relevance whatever the cursor, so the
        # page cap leaves out the least relevant jobs, never a part of the window.
        return FetchResult(items=list(merged.values()), new_cursor=newest)

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        """Complete `offer` with its detail: description, profile wanted, company, skills, and
        where one applies."""
        if offer.has_full_details:
            return offer
        company, _, job_slug = offer.native_id.partition("/")
        response = self._http.get(f"{API_URL}{DETAIL_PATH.format(company=company, job=job_slug)}")
        if response is None:  # the job was removed
            return offer
        try:
            job = response.json()["job"]
            return _offer_completed_from_detail(offer, job)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable job detail: {exc!r}"
            ) from exc

    def close(self) -> None:
        self._http.close()

    def _search_jobs(self, keyword: str, contract_filter: QueryPairs) -> list[Any]:
        """The jobs of one search, page after page, up to the page cap."""
        jobs: list[Any] = []
        page = 1
        while True:
            params: QueryPairs = [("job_title", keyword), *contract_filter, ("page", page)]
            payload = self._http.get_json(f"{API_URL}{SEARCH_PATH}", params)
            try:
                jobs.extend(payload["data"])
                page_count = int(payload["metadata"]["page_count"])
            except (KeyError, TypeError, ValueError) as exc:
                raise SourceError(
                    SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable search results: {exc!r}"
                ) from exc
            if page >= page_count:
                return jobs
            if page >= self._options.max_pages_per_keyword:
                logger.info(
                    "welcome_to_the_jungle: read %d of %d pages for keyword %r, the most relevant",
                    page,
                    page_count,
                    keyword,
                )
                return jobs
            page += 1

    def _offer_from_job(self, job: Any) -> RawItem:
        try:
            return self._map_job(job)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable job: {exc!r}"
            ) from exc

    def _map_job(self, job: dict[str, Any]) -> RawItem:
        organization = job["organization"]
        offices = [o for o in job.get("offices") or [job.get("office")] if isinstance(o, dict)]
        cities = list(dict.fromkeys(c for o in offices if (c := clean_text(o.get("city")))))
        countries = {c for o in offices if (c := clean_text(o.get("country_code")))}
        # A job with offices in several countries states no country: the text decides.
        country = countries.pop() if len(countries) == 1 else None
        company = clean_text(organization.get("name"))
        locality = ", ".join(cities) or None
        # Company and place only, as on LinkedIn's cards: the company's own tagline would be
        # the text the language filter judges before the detail is read.
        summary = "\n".join(
            f"{label}: {value}"
            for label, value in (
                ("Company", company),
                ("Location", ", ".join(part for part in (locality, country) if part)),
            )
            if value
        )
        daily_rate_min, daily_rate_max, pay_label = _daily_rate_or_pay_label(job)
        extra: dict[str, Any] = {}
        if pay_label:
            extra["pay_label"] = pay_label  # another period or currency: the text decides
        experience = _experience_years_label(job.get("experience_min"), job.get("experience_max"))
        if experience:
            extra["experience_years"] = experience
        return RawItem(
            source=self.name,
            native_id=f"{organization['slug']}/{job['slug']}",
            url=JOB_URL.format(reference=job["reference"]),
            published_at=iso_datetime(job["published_at"]),
            title=job.get("name"),
            text=summary,
            facts=SourceFacts(
                company=company,
                locality=locality,
                country=country,
                remote_policy=_REMOTE_POLICIES.get(str(job.get("remote"))),
                contract_types=_contract_types(job.get("contract_type")),
                daily_rate_min=daily_rate_min,
                daily_rate_max=daily_rate_max,
                extra=extra,
            ),
            has_full_details=False,
        )


def _offer_completed_from_detail(offer: OfferCandidate, job: dict[str, Any]) -> OfferCandidate:
    """The offer with the detail's text and the facts only the detail states."""
    sections = [html_to_markdown(job.get("description"))]
    missions = [m for m in job.get("key_missions") or [] if isinstance(m, str) and m.strip()]
    if missions:
        sections.append("## Key missions\n\n" + "\n".join(f"- {m.strip()}" for m in missions))
    for heading, key in (
        ("Profile", "looking_for_candidate_description"),
        ("Company", "company_description"),
    ):
        body = html_to_markdown(job.get(key))
        if body:
            sections.append(f"## {heading}\n\n{body}")
    text = "\n\n".join(section for section in sections if section)
    if not text:
        return offer
    # `tools` are the technologies ("LangChain", "Git"); the site's `skills` are soft skills
    # named in five languages ("Communication"), left out.
    tools = [
        entry["name"].strip()
        for entry in job.get("tools") or []
        if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].strip()
    ]
    extra = {
        **offer.facts.extra,
        **{
            key: value
            for key, value in (
                ("contract_duration_min", job.get("contract_duration_min")),
                ("contract_duration_max", job.get("contract_duration_max")),
                ("start_date", job.get("start_date")),
            )
            if value is not None
        },
    }
    language = job.get("language")
    # Validated, unlike a copy, so the address's own check applies (`SourceFacts.apply_url`).
    facts = SourceFacts.model_validate(
        offer.facts.model_dump()
        | {
            "skills": list(dict.fromkeys(tools)),
            "language": language.split("-")[0].lower() if isinstance(language, str) else None,
            "duration": _contract_duration(
                job.get("contract_duration_min"), job.get("contract_duration_max")
            ),
            "extra": extra,
            # A job applied to on another site (the employer's own), which the job's page links;
            # null for one applied to on Welcome to the Jungle.
            "apply_url": clean_text(job.get("apply_url")),
        }
    )
    return offer.model_copy(update={"text": text, "facts": facts, "has_full_details": True})


def _contract_duration(shortest: object, longest: object) -> MissionDuration | None:
    """The bucket of the contract's duration, in months, from its longest bound, like every range,
    else its shortest; None when the job states neither."""
    for months in (json_number(longest), json_number(shortest)):
        if months is not None and months > 0:
            return duration_of(months)
    return None


def offer_url_key(url: str) -> str | None:
    """The key shared by every address of one Welcome to the Jungle job (`SourceSpec.url_key`)."""
    match = _OFFER_URL.search(url)
    return f"site:wttj:{match.group(1).lower()}" if match else None


def _contract_filter(scope: SearchScope) -> QueryPairs:
    """The profile's contract types as the API's `contract_type[]` filter."""
    return [("contract_type[]", CONTRACTS[contract]) for contract in scope.contract_types]


def _contract_types(value: Any) -> list[ContractType]:
    contract = _CONTRACT_TYPES.get(str(value))
    return [contract] if contract else []


def _daily_rate_or_pay_label(job: dict[str, Any]) -> tuple[float | None, float | None, str | None]:
    """A daily rate in euros as bounds; any other pay (per year, another currency) as a label."""
    low, high = json_number(job.get("salary_min")), json_number(job.get("salary_max"))
    if low is None and high is None:
        return None, None, None
    period, currency = job.get("salary_period"), job.get("salary_currency")
    lowest, highest = PLAUSIBLE_DAILY_RATE
    plausible = all(lowest <= amount <= highest for amount in (low, high) if amount is not None)
    if period == "daily" and currency == "EUR" and plausible:
        return low, high, None
    amounts = " - ".join(f"{amount:g}" for amount in (low, high) if amount is not None)
    return None, None, f"{amounts} {currency or ''} {period or ''}".strip()


def _experience_years_label(low: Any, high: Any) -> str | None:
    """The experience asked, in years ("3 - 4"), when the job states it."""
    bounds = [f"{value:g}" for value in (json_number(low), json_number(high)) if value is not None]
    return " - ".join(dict.fromkeys(bounds)) or None


register_source(
    SourceSpec(
        "welcome_to_the_jungle",
        WelcomeToTheJungleOptions,
        WelcomeToTheJungleSource,
        url_key=offer_url_key,
        display_name="Welcome to the Jungle",
        logo=LOGO_FOLDER / "welcome_to_the_jungle.svg",
        description=(
            "A French job board, mostly permanent jobs, with freelance offers from companies "
            "and studios."
        ),
        options_text={
            "max_pages_per_keyword": OptionText(
                label="Pages per keyword",
                hint="10 jobs a page, the closest to the keyword first.",
            ),
        },
    )
)
