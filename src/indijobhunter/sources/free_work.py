"""Free-Work source: the public job-postings API (`/api/job_postings`), newest first, down to the
cursor.

The API has no `OR`, so `fetch_offers` sends one query per keyword (`searchKeywords`, with
`order=date` so the results stay newest first) and merges them by posting id; without keywords
it reads the whole feed. The profile's contract types go in the `contracts` filter. A posting
comes complete, so there is no detail page: its description, the profile wanted and the company
as Markdown sections, and as key facts its work mode (`remoteMode`), contracts, daily rate,
location, skills, language (`locale`) and duration (a figure and its unit: day, month or year).
Where to apply comes with it: on Free-Work itself (`applicationType` "turnover", which needs an
account of the site), or on the address it links (`applicationType` "url", `applicationUrl`), and
the questions of the site's application form (`applicationForm.questions`), for the draft to
answer.
"""

import logging
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import Field

from indijobhunter.domain.items import (
    DAYS_PER_MONTH,
    MAX_APPLICATION_CHOICE_CHARS,
    MAX_APPLICATION_CHOICES,
    MAX_APPLICATION_QUESTION_CHARS,
    MAX_APPLICATION_QUESTIONS,
    ApplicationQuestion,
    ContractType,
    MissionDuration,
    RawItem,
    RemotePolicy,
    SourceFacts,
    duration_of,
)
from indijobhunter.domain.output import SourceErrorKind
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

# Free-Work `contracts` values (checked against the live API: unknown values are silently ignored).
CONTRACTS = {
    ContractType.FREELANCE: "contractor",
    ContractType.PERMANENT: "permanent",
    ContractType.FIXED_TERM: "fixed-term",
    ContractType.INTERNSHIP: "internship",
    ContractType.APPRENTICESHIP: "apprenticeship",
}
_CONTRACT_TYPES = {value: contract for contract, value in CONTRACTS.items()}
# Free-Work `remoteMode` values.
_REMOTE_MODES = {
    "full": RemotePolicy.FULL_REMOTE,
    "partial": RemotePolicy.HYBRID,
    "none": RemotePolicy.ONSITE,
}
# An offer's slug is the last path segment after `job-mission/`: some links nest the job name
# (`job-mission/{job}/{slug}`) and others do not.
_OFFER_URL = re.compile(r"free-work\.com/.*/job-mission/(?:[^/?#]+/)*([^/?#]+)", re.IGNORECASE)


BASE_URL = "https://www.free-work.com"
ITEMS_PER_PAGE = 100  # the API's largest page
REQUEST_DELAY_SECONDS = 1.0


class FreeWorkOptions(SourceOptions):
    """Free-Work options (`sources.free_work` in `settings.yaml`)."""

    max_pages: int = Field(default=30, ge=1, le=100)  # per query: one per keyword


class FreeWorkSource(BaseSource):
    """Free-Work job board through its public JSON API."""

    name = "free_work"
    supports_keywords = True

    def __init__(
        self,
        options: FreeWorkOptions,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._options = options
        self._contract_filter: list[str] = []
        self._http = PoliteHttpClient(
            min_delay_seconds=REQUEST_DELAY_SECONDS,
            max_delay_seconds=REQUEST_DELAY_SECONDS,
            client=client,
            sleep=sleep,
        )
        self._clock = clock
        self._pages_read = 0  # in the current collection
        self._stopped_at_page_cap = False  # a query of the current collection did

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        """Read the offers published since the cursor, one query per keyword (or the full feed).
        A refusal that outlasts the retries keeps the offers already read and holds the cursor."""
        self._http.start_collection()  # the delay counts per collection, not per lifetime
        self._pages_read = 0
        self._stopped_at_page_cap = False
        self._contract_filter = _contract_filter_values(request.scope)
        since = request.since
        fetch_started = self._clock()
        queries: list[str | None] = [*searched_keywords(request.keywords)]
        if not queries:
            logger.info("free_work: no keywords given, reading the full feed")
            queries = [None]
        # No OR operator in the API: one dated query per keyword, merged by offer id.
        merged: dict[str, RawItem] = {}
        newest: datetime | None = None
        try:
            for keyword in queries:
                for item in self._offers_down_to_cursor(since, keyword):
                    kept = merged.setdefault(item.native_id, item)
                    if keyword is not None and keyword not in kept.keywords:
                        kept.keywords.append(keyword)  # a page may list an offer twice
                    newest = max(newest or item.published_at, item.published_at)
        except SourceError as exc:
            # A refusal (HTTP 429 or 5xx after the waits, 401, 403) or a network failure keeps
            # what was read; a changed answer, or a failure before any page was read, fails the
            # source.
            if exc.kind is SourceErrorKind.UNEXPECTED_FORMAT or not self._pages_read:
                raise
            logger.warning(
                "free_work: search stopped, %s (%d pages read, %d offers kept)",
                exc.message,
                self._pages_read,
                len(merged),
            )
            # The cursor holds: the next run reads the window again, and the deduplication drops
            # what this one kept.
            return FetchResult(items=list(merged.values()), new_cursor=None, truncated=True)
        # Never past the fetch start: the queries run one after another over several seconds, so
        # an offer published meanwhile for an earlier keyword must not fall behind the cursor (nor
        # must a date ahead of our clock). Re-reading the overlap is free thanks to the dedup.
        if newest is not None:
            newest = min(newest, fetch_started)
        return FetchResult(
            items=list(merged.values()),
            new_cursor=newest,
            truncated=self._stopped_at_page_cap,
        )

    def close(self) -> None:
        self._http.close()

    def _offers_down_to_cursor(self, since: datetime, keyword: str | None) -> Iterator[RawItem]:
        """The offers of one query (the whole feed, or one keyword) published after the cursor,
        newest first, page after page, so a refusal keeps the pages before it. Stopping at the
        page cap before the cursor leaves older offers unread: the collection is truncated."""
        label = f" for keyword {keyword!r}" if keyword is not None else ""
        kept = 0
        for page in range(1, self._options.max_pages + 1):
            payload = self._fetch_results_page(page, keyword)
            members = payload.get("hydra:member") if isinstance(payload, dict) else None
            if not isinstance(members, list):
                raise SourceError(
                    SourceErrorKind.UNEXPECTED_FORMAT, "response has no 'hydra:member' list"
                )
            self._pages_read += 1
            for member in members:
                item = self._offer_from_posting(member)
                if item.published_at <= since:
                    return
                kept += 1
                yield item
            if not _has_next_page(payload):
                return
            if page == self._options.max_pages:
                self._stopped_at_page_cap = True
                logger.warning(
                    "free_work: stopped at max_pages=%d before reaching the cursor%s "
                    "(%d items kept); older offers were not read",
                    page,
                    label,
                    kept,
                )
                return

    def _fetch_results_page(self, page: int, keyword: str | None) -> Any:
        params: QueryPairs = [("contracts", c) for c in self._contract_filter]
        if keyword is not None:
            # `order=date` keeps keyword results newest-first, which the cursor stop relies on.
            params += [("searchKeywords", keyword), ("order", "date")]
        params += [("itemsPerPage", ITEMS_PER_PAGE), ("page", page)]
        return self._http.get_json(f"{BASE_URL}/api/job_postings", params)

    def _offer_from_posting(self, member: Any) -> RawItem:
        try:
            return self._map_posting(member)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable job posting: {exc!r}"
            ) from exc

    def _map_posting(self, member: dict[str, Any]) -> RawItem:
        slug = member["slug"]
        job = member.get("job")
        if job and job.get("nameForUserSlug"):
            url = f"{BASE_URL}/fr/tech-it/job-mission/{job['nameForUserSlug']}/{slug}"
        else:
            url = f"{BASE_URL}/fr/tech-it/job-mission/{slug}"

        sections = [html_to_markdown(member.get("description"))]
        for heading, key in (("Profile", "candidateProfile"), ("Company", "companyDescription")):
            body = html_to_markdown(member.get(key))
            if body:
                sections.append(f"## {heading}\n\n{body}")
        location = member.get("location") or {}
        company = member.get("company") or {}
        locale = member.get("locale")
        return RawItem(
            source=self.name,
            native_id=str(member["id"]),
            url=url,
            published_at=iso_datetime(member["publishedAt"]),
            title=member.get("title"),
            text="\n\n".join(section for section in sections if section),
            facts=SourceFacts(
                company=clean_text(company.get("name")),
                locality=clean_text(location.get("locality") or location.get("shortLabel")),
                country=clean_text(location.get("country")),
                remote_policy=_REMOTE_MODES.get(str(member.get("remoteMode"))),
                contract_types=[
                    _CONTRACT_TYPES[value]
                    for value in member.get("contracts") or []
                    if value in _CONTRACT_TYPES
                ],
                daily_rate_min=json_number(member.get("minDailySalary")),
                daily_rate_max=json_number(member.get("maxDailySalary")),
                skills=[s["name"] for s in member.get("skills") or [] if s.get("name")],
                language=locale.replace("-", "_").split("_")[0].lower() if locale else None,
                duration=_duration(member.get("durationValue"), member.get("durationPeriod")),
                extra={
                    key: value
                    for key, value in (
                        ("duration_value", member.get("durationValue")),
                        ("duration_period", member.get("durationPeriod")),
                        ("starts_at", member.get("startsAt")),
                    )
                    if value is not None
                },
                apply_url=clean_text(member.get("applicationUrl"))
                if member.get("applicationType") == "url"
                else None,
                application_questions=_application_questions(member.get("applicationForm")),
            ),
        )


def _application_questions(form: Any) -> list[ApplicationQuestion]:
    """The questions of a posting's application form, in the site's order, with the labels of
    the choices it offers to pick one of (`single_choice`); empty when it has no form. A
    `multiple_choice` question keeps no choices, so it is answered in words, which name those that
    apply: the draft's answer to a question with choices is one of them."""
    if not isinstance(form, dict):
        return []
    entries = [q for q in form.get("questions") or [] if isinstance(q, dict)]
    entries.sort(key=lambda q: json_number(q.get("position")) or 0.0)
    questions: list[ApplicationQuestion] = []
    for entry in entries:
        text = clean_text(entry.get("title"))
        if not text:
            continue
        offered = entry.get("choices") if entry.get("type") != "multiple_choice" else None
        choices = sorted(
            (c for c in offered or [] if isinstance(c, dict)),
            key=lambda c: json_number(c.get("position")) or 0.0,
        )
        labels = [label for c in choices if (label := clean_text(c.get("label")))]
        questions.append(
            ApplicationQuestion(
                text=text[:MAX_APPLICATION_QUESTION_CHARS],
                choices=[label[:MAX_APPLICATION_CHOICE_CHARS] for label in labels][
                    :MAX_APPLICATION_CHOICES
                ],
            )
        )
    return questions[:MAX_APPLICATION_QUESTIONS]


# The units of a posting's duration, in months; the site's values measured on 2026-11-17 over
# 600 freelance postings: month (435), year (157), day (2), none (6).
_MONTHS_PER_PERIOD = {"day": 1 / DAYS_PER_MONTH, "month": 1.0, "year": 12.0}


def _duration(value: object, period: object) -> MissionDuration | None:
    """The bucket of a posting's duration (6, "month"); None when the site gives none."""
    number = json_number(value)
    months_per_period = _MONTHS_PER_PERIOD.get(str(period))
    if number is None or number <= 0 or months_per_period is None:
        return None
    return duration_of(number * months_per_period)


def offer_url_key(url: str) -> str | None:
    """The key shared by every URL variant of one Free-Work offer (see `SourceSpec.url_key`)."""
    match = _OFFER_URL.search(url)
    return f"site:freework:{match.group(1)}" if match else None


def _contract_filter_values(scope: SearchScope) -> list[str]:
    """The profile's contract types as the API's `contracts` filter."""
    return [CONTRACTS[contract] for contract in scope.contract_types]


def _has_next_page(payload: dict[str, Any]) -> bool:
    view = payload.get("hydra:view")
    return isinstance(view, dict) and bool(view.get("hydra:next"))


register_source(
    SourceSpec(
        "free_work",
        FreeWorkOptions,
        FreeWorkSource,
        url_key=offer_url_key,
        display_name="Free-Work",
        logo=LOGO_FOLDER / "free_work.svg",
        description=(
            "The large French board of IT freelance missions, with their daily rate, work mode"
            " and duration."
        ),
        options_text={
            "max_pages": OptionText(
                label="Pages per keyword",
                hint="100 missions a page; more pages reach further back on a first run.",
            ),
        },
    )
)
