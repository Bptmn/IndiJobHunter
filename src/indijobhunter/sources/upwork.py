"""Upwork source: the site's anonymous job search, read signed out like a browser's own pages.

Upwork is a marketplace of contract work: a client posts a mission and freelancers apply, so its
offers are freelance gigs, many of them AI and automation work a small studio takes. Signed out,
the site reads its listings from its own GraphQL search (`visitorJobSearchV1`, posted to
`/api/graphql/v1?alias=visitorJobSearch`), and refuses a plain client with Cloudflare's check.
This module therefore carries its own client, which imitates Chrome's TLS and HTTP fingerprint
through `curl_cffi` (`_CurlSite`): the route that passes signed out (measured on 2026-12-19, from a
residential address and from a server's).

A search takes free text (`userQuery`), `sort=recency` and pages of 10 to 50 jobs (`paging`), and
answers each job's full description, its skills, pay, experience level, expected duration and, for
an hourly job, the hours a week its client expects (`SourceFacts.workload`): a listed job needs no
detail page for its text. The description is plain text, not the HTML the job pages carry, with
the site's highlight markers (`H^…^H`) around a word the search matched, which nothing reads and
which the module strips. One search runs per keyword, newest first, up to
`max_pages_per_keyword`, and a page whose jobs are all older than the cursor ends it. The search
also takes the site's filters (job type, experience, workload, duration, hourly rate, budget band,
client hires, contract to hire, category, skills); this source sends none of them, since the
analysis filters on the profile's own terms anyway.

The visitor token the search takes as a bearer, valid 24 hours, is read once a collection from the
address the site's own script asks it from (`TOKEN_URL`), with no page loaded: Cloudflare checks
the site's pages more than that address, which answered where it checked every page. Pay is
in US dollars (the marketplace's only currency) and becomes `SourceFacts` amounts, an hourly job's
bounds or a fixed price as its budget, which the filters compare in euros before any LLM step and
the inbox shows; a weekly retainer, which no field states, goes to `extra["pay_label"]` instead.

The search states nothing of where the client wants its freelancers: the job's own visitor query
(`jobPubDetails`, the one its page sends signed out) does, with the client's other preferred
qualifications. Each job that passed the relevance filter is asked for it, one request with the
same token (`fetch_offer_details`), and the countries and regions it names become
`SourceFacts.remote_regions`, whether the client requires them ("Only freelancers located in the
U.S. may apply") or prefers them: a user living elsewhere would spend Connects on a proposal the
client does not want, so the work-mode filter excludes both (`docs/decisions.md`, "Which sites,
and how they are read"). The same answer says whether the job still takes proposals: a private
job, which the search lists but only the freelancers its client invites can open, and a job whose
every position is filled are `SourceFacts.closed_to_applications`, which the analysis excludes.
"""

import logging
import os
import re
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from curl_cffi import requests as curl_requests
from pydantic import Field

from indijobhunter.domain.items import (
    ContractType,
    MissionDuration,
    OfferCandidate,
    RawItem,
    RemotePolicy,
    SourceFacts,
    Workload,
)
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.domain.places import limit_code
from indijobhunter.sources.base import (
    LOGO_FOLDER,
    BaseSource,
    FetchResult,
    OptionText,
    SearchRequest,
    SourceError,
    SourceOptions,
    SourceSpec,
    raise_if_the_run_is_ending,
    register_source,
    sleep_unless_the_run_ends,
)
from indijobhunter.sources.http import PROXY_ENV, REFUSALS_BEFORE_PROXY
from indijobhunter.sources.values import clean_text, iso_datetime, searched_keywords

logger = logging.getLogger(__name__)

SITE = "https://www.upwork.com"
# The experience levels the site states for a job.
SENIORITIES = {
    "EntryLevel": "Entry level",
    "IntermediateLevel": "Intermediate",
    "ExpertLevel": "Expert",
}
# The expected durations the site labels a job with. A range takes the bucket of its longest
# bound, like every duration: "1 to 3 months" is intermediate, "3 to 6 months" long.
DURATIONS = {
    "Less than 1 month": MissionDuration.SHORT,
    "1 to 3 months": MissionDuration.INTERMEDIATE,
    "3 to 6 months": MissionDuration.LONG,
    "More than 6 months": MissionDuration.LONG,
}
# The hours a week an hourly job's client expects (`hourlyEngagementType`), which its page shows as
# "More than 30 hrs/week" or "Less than 30 hrs/week"; the site's own filter groups `AS_NEEDED`
# with `PART_TIME` under the latter. `NOT_SURE` ("I don't know yet") and a fixed-price job, which
# states none, have no workload (measured on 326 jobs on 2026-12-23, `docs/sources.md`).
WORKLOADS = {
    "FULL_TIME": Workload.FULL_TIME,
    "PART_TIME": Workload.PART_TIME,
    "AS_NEEDED": Workload.PART_TIME,
}
_OFFER_URL = re.compile(r"^https?://(?:www\.)?upwork\.com/.*?~(\d+)(?:[/?#]|$)", re.IGNORECASE)
SEARCH_URL = f"{SITE}/api/graphql/v1"
SEARCH_ALIAS = "visitorJobSearch"
# The visitor token's own address: the search's script posts to it when its token cookie is missing
# and reads `accessToken` and `expiresIn` (86,400 s) from the answer (`visitorGqlTokenUrl` in the
# page's config, read on 2026-12-21). That day Cloudflare checked every page from a server's
# address and almost every one through a rotating proxy, and let this address answer the server's
# 38 times in 38 when the request carried `Origin` or `Referer`, 2 times in 6 without; an hour
# later it checked the server's address there too, and fresh proxy sessions got the token 10 times
# in 12, where they had got the page's none in 42 (`docs/sources.md`, "The visitor token,
# measured").
TOKEN_URL = f"{SITE}/nx/search/api/visitor/gql-token"
# Where the site's own requests come from, as its script sends them: the token and the search.
SITE_HEADERS = {"Origin": SITE, "Referer": f"{SITE}/nx/search/jobs/"}
# The search answers at most 50 jobs a page, 100 pages at most (measured on 2026-11-12).
JOBS_PER_PAGE = 50
# One request every 3 seconds: the search is behind Cloudflare, which a burst of requests trips.
REQUEST_DELAY_SECONDS = 3.0
# HTTP 429 and 5xx are waited out for 15 seconds, then 45 (measured on 2026-11-12).
RETRY_WAITS = (15.0, 45.0)
REQUEST_TIMEOUT_SECONDS = 40.0
# The fingerprint that passes Cloudflare where an honest client's does not. Safari's passed from
# 2026-11-12 and has met Cloudflare's check on every page since 2026-12-18, from both addresses
# measured; Chrome's passes from a residential address and from a server's own (measured on
# 2026-12-19, `docs/sources.md`, "The fingerprint, measured"). The alias follows the latest
# Chrome `curl_cffi` imitates (`docs/decisions.md`, "HTTP_PROXY fallback for Cloudflare-blocked
# sources").
BROWSER = "chrome"
_HIGHLIGHT = re.compile(r"H\^(.*?)\^H", re.DOTALL)
# The fields the source reads, and only those: the answer is billed by its size.
SEARCH_QUERY = """
query VisitorJobSearch($requestVariables: VisitorJobSearchV1Request!) {
  search {
    universalSearchNuxt {
      visitorJobSearchV1(request: $requestVariables) {
        paging { total offset count }
        results {
          title
          description
          ontologySkills { uid parentSkillUid prefLabel freeText }
          jobTile {
            job {
              id
              cipherText
              weeklyRetainerBudget
              hourlyBudgetMin
              hourlyBudgetMax
              contractorTier
              createTime
              publishTime
              hourlyEngagementType
              hourlyEngagementDuration { label }
              fixedPriceAmount { amount }
              fixedPriceEngagementDuration { label }
            }
          }
        }
      }
    }
  }
}
"""

# The job's own visitor query, as its page sends it signed out (`JobPubDetailsQuery`, read in the
# page's script on 2026-12-22), with the same token as the search: of the client's preferred
# qualifications, only the places its page joins into its "Location" line, whether required or
# preferred (`docs/sources.md`, "Where the client wants its freelancers, measured"); and of the
# job's activity, its hires and the positions it opened, which tell a job already filled.
DETAILS_ALIAS = "gql-query-get-visitor-job-details"
DETAILS_QUERY = """
query JobPubDetailsQuery($id: ID!) {
  jobPubDetails(id: $id) {
    opening {
      clientActivity { totalHired numberOfPositionsToHire }
    }
    qualifications {
      countries
      regions
      location { worldRegion }
    }
  }
}"""
# The errors the job's query answers for a job it does not show a visitor, as the page's own code
# lists them (signed in only, private, for a local market, gone): such a job keeps what the search
# gave (`error.job.requires.account` on 18 of 158 recent jobs, `docs/sources.md`), but a private
# one, which only the freelancers its client invites can open ("This job is private"), is closed
# to applications (1 of 37 recent jobs on 2026-12-23).
PRIVATE_JOB_ERROR = "error.job.is.private"
HIDDEN_JOB_ERRORS = frozenset(
    {
        "error.job.is.private",
        "error.job.is.ptc.private",
        "error.job.requires.account",
        "error.job.is.for.local.market",
        "error.job.is.for.local.hiring",
        "404",
        "OPENING_HIDDEN",
    }
)


@dataclass(frozen=True)
class _JobDetails:
    """What the job's own query says: the names of the places its client wants its freelancers
    in, and whether it takes no more proposals (private, or every position filled)."""

    places: list[str]
    closed: bool = False


class UpworkOptions(SourceOptions):
    """Upwork options (`sources.upwork` in `settings.yaml`)."""

    # Pages of 50 jobs read per keyword, newest first.
    max_pages_per_keyword: int = Field(default=4, ge=1, le=20)


class _Answer(Protocol):
    """An answer of the site's client, in the shape `httpx` and `curl_cffi` share, so that the
    conformance kit reads a mocked `httpx` client like the real one."""

    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    @property
    def headers(self) -> Mapping[str, str]: ...

    def json(self) -> Any: ...


class _Site(Protocol):
    """The site's HTTP session, as `curl_cffi` and `httpx` both offer it."""

    def post(
        self, url: str, *, json: Any, headers: Mapping[str, str], timeout: float
    ) -> _Answer: ...

    def close(self) -> None: ...


class _CurlSite:
    """Upwork read through `curl_cffi`, imitating Chrome's TLS and HTTP fingerprint.

    Cloudflare refuses a plain client signed out (HTTP 403, or a check, measured on 2026-11-12); a
    real browser's fingerprint passes, so the site answers this session as it answers a visitor.

    The session reads the site directly, whatever proxy the environment names (libcurl would
    read `HTTPS_PROXY` and `ALL_PROXY` on its own); it is recreated through the proxy only when the
    site refuses it (`switch_to_proxy`).
    """

    def __init__(self) -> None:
        self._session: Any = curl_requests.Session(impersonate=BROWSER, trust_env=False)

    def post(self, url: str, *, json: Any, headers: Mapping[str, str], timeout: float) -> _Answer:
        answer: _Answer = self._session.post(url, json=json, headers=headers, timeout=timeout)
        return answer

    def switch_to_proxy(self, proxy: str) -> None:
        """Replace the current session with a new one routed through `proxy`.

        Called when a request is blocked (Cloudflare's check, HTTP 401 or 403) or refused for
        now a third time in a row (HTTP 429) and a proxy is available, and once more when the
        site refuses the proxy's address too. The old session
        is closed, its connections with it, so a rotating proxy serves the new one from another
        address; the visitor token is fetched again on it.
        """
        self._session.close()
        # `proxy` takes the URL; `proxies` takes a mapping per scheme, and a URL there fails at
        # the first request.
        self._session = curl_requests.Session(impersonate=BROWSER, proxy=proxy, trust_env=False)

    def close(self) -> None:
        self._session.close()


class UpworkSource(BaseSource):
    """Upwork's public job search, through a client that imitates a browser."""

    name = "upwork"
    supports_keywords = True
    reads_details_of_every_offer = True  # places for candidates, private or filled: not searched

    def __init__(
        self,
        options: UpworkOptions,
        site: _Site | None = None,
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._options = options
        self._proxy = os.environ.get(PROXY_ENV) or None
        self._site: _Site = site or _CurlSite()
        self._sleep = sleep
        self._clock = clock
        self._token: str | None = None  # the visitor token, read once per collection
        self._pages_read = 0  # in the current collection
        self._last_request_at: float | None = None  # for the pacing
        self._requests_sent = 0  # in the current collection, for the log of a switch to the proxy
        self._using_proxy = False  # set once the session switches to the proxy
        # Set once a job's details failed: the next jobs keep what the search gave, rather than
        # each waiting out a timeout or the site's refusals, or paying the proxy new sessions.
        self._details_failed = False

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        """Read one search per keyword; keep the jobs published since the cursor. A refusal that
        outlasts the retries keeps the jobs already read and holds the cursor."""
        self._pages_read = 0
        self._last_request_at = None
        self._requests_sent = 0
        fetch_started = self._clock()
        merged: dict[str, RawItem] = {}
        try:
            for keyword in searched_keywords(request.keywords):
                for result in self._search_jobs(keyword, request.since):
                    item = self._offer_from_result(result)
                    if item.published_at <= request.since:
                        continue
                    kept = merged.setdefault(item.native_id, item)
                    if keyword not in kept.keywords:  # found again by another keyword
                        kept.keywords.append(keyword)
        except SourceError as exc:
            # A refusal (Cloudflare's check, HTTP 401, 403, 429 or 5xx after the waits, a network
            # failure) keeps what was read; a changed answer, or a failure before any page was
            # read, fails the source. Pages read with only older jobs count: the searches answered.
            if exc.kind is SourceErrorKind.UNEXPECTED_FORMAT or not self._pages_read:
                raise
            logger.warning(
                "upwork: search stopped, %s (%d pages read, %d jobs kept)",
                exc.message,
                self._pages_read,
                len(merged),
            )
            # The cursor holds: the next run reads the window again, and the dedup drops what
            # this one kept.
            return FetchResult(items=list(merged.values()), new_cursor=None, truncated=True)
        newest = max((item.published_at for item in merged.values()), default=None)
        # The searches run one after another: a job published meanwhile for an earlier search must
        # not fall behind the cursor. Re-reading the overlap is free thanks to the dedup.
        if newest is not None:
            newest = min(newest, fetch_started)
        # The page cap is never reported as truncated: every run reads each search whatever the
        # cursor, so the cap leaves out the jobs past it in the site's order, not a part of the
        # window.
        return FetchResult(items=list(merged.values()), new_cursor=newest)

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        """The offer with the countries and regions its client requires or prefers freelancers
        to live in (`SourceFacts.remote_regions`), read from the job's own query, or marked
        `closed_to_applications` when that query says the job is private or filled.

        Unchanged when the job names no place, when its query hides it from a visitor (but for a
        private job), or when it names a place the code does not know (a continent but the
        Americas and Asia): a limit read in part could exclude a user who lives in the part left
        out, so it sets none. A job whose
        details fail is unchanged too, and so is every job after it in the run, as LinkedIn's
        detail pages are once refused: a site refusing one would refuse the next at the same cost
        in waits and proxy sessions."""
        ciphertext = _ciphertext(offer.url)
        if ciphertext is None or self._details_failed:
            return offer
        try:
            details = self._with_visitor_token(lambda token: self._job_details(ciphertext, token))
        except SourceError as exc:
            self._details_failed = True
            logger.warning(
                "upwork: a job's details failed (%s), the next jobs keep what the search gave",
                exc.message,
            )
            return offer
        if details.closed:
            closed = offer.facts.model_copy(update={"closed_to_applications": True})
            return offer.model_copy(update={"facts": closed})
        names = details.places
        codes = [limit_code(name) for name in names]
        unknown = [name for name, code in zip(names, codes, strict=True) if code is None]
        if unknown:
            logger.info(
                "upwork: %s names places the code does not know (%s): no limit read",
                ciphertext,
                ", ".join(unknown),
            )
            return offer
        places = list(dict.fromkeys(code for code in codes if code))
        if not places:
            return offer
        facts = offer.facts.model_copy(update={"remote_regions": places})
        return offer.model_copy(update={"facts": facts})

    def close(self) -> None:
        self._site.close()

    def _search_jobs(self, keyword: str, since: datetime) -> Iterator[dict[str, Any]]:
        """The results of one search, newest first, page after page, up to the page cap."""
        for page in range(self._options.max_pages_per_keyword):
            results, total = self._search(keyword, page * JOBS_PER_PAGE)
            self._pages_read += 1
            yield from results
            if not results or (page + 1) * JOBS_PER_PAGE >= total:
                return
            if _published_at(results[-1]["jobTile"]["job"]) <= since:
                return  # the page's oldest job is already known: the rest is older

    def _search(self, keyword: str, offset: int) -> tuple[list[dict[str, Any]], int]:
        """One page of the site's search, and the total number of jobs it found."""
        return self._with_visitor_token(lambda token: self._search_page(keyword, offset, token))

    def _with_visitor_token[Answer](self, send: Callable[[str], Answer]) -> Answer:
        """What `send` reads with the visitor token as its bearer (a page of the search, a job's
        details).

        The visitor token is fetched by one request, and `send`, which sends others, may find it
        refused, as a request sent with another session's token may be. A refused request fetches
        a fresh token and retries once, on the session in use: the same one, or the proxy session
        the refusal opened (`_request`). The refusal that moves the session from the machine's
        address to the proxy, once a run as the session stays there, is not counted, so a request
        refused at that address still gets its retry through the proxy, then its fresh proxy
        session's: three attempts at most. A refusal of the token's own request propagates.
        """
        retries_left = 1
        while True:
            token = self._visitor_token()  # a refused token request propagates at once
            was_on_the_proxy = self._using_proxy
            try:
                return send(token)
            except SourceError as exc:
                if exc.kind is not SourceErrorKind.ACCESS_DENIED:
                    raise
                if was_on_the_proxy or not self._using_proxy:  # not the move to the proxy
                    if not retries_left:
                        raise
                    retries_left -= 1
                logger.info(
                    "upwork: the request was refused (%s), fetching a fresh visitor token",
                    exc.message,
                )
                self._token = None

    def _search_page(
        self, keyword: str, offset: int, token: str
    ) -> tuple[list[dict[str, Any]], int]:
        """One page of the search, with the visitor `token` as its bearer."""
        variables = {
            "requestVariables": {
                "userQuery": keyword,
                "sort": "recency",
                "highlight": False,  # markers inside the description, which nothing reads
                "paging": {"offset": offset, "count": JOBS_PER_PAGE},
            }
        }
        answer = self._request(
            f"{SEARCH_URL}?alias={SEARCH_ALIAS}",
            json={"query": SEARCH_QUERY, "variables": variables},
            headers={
                **SITE_HEADERS,
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            token_bound=True,
        )
        payload = _json_object(answer)
        if errors := payload.get("errors"):
            raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, f"search refused: {errors}")
        try:
            search = payload["data"]["search"]["universalSearchNuxt"]["visitorJobSearchV1"]
            return list(search["results"]), int(search["paging"]["total"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable search results: {exc!r}"
            ) from exc

    def _job_details(self, ciphertext: str, token: str) -> _JobDetails:
        """What the job's own query answers of it (`_read_job_details`)."""
        answer = self._request(
            f"{SEARCH_URL}?alias={DETAILS_ALIAS}",
            json={"query": DETAILS_QUERY, "variables": {"id": ciphertext}},
            headers={
                **SITE_HEADERS,
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            token_bound=True,
        )
        try:
            return _read_job_details(_json_object(answer))
        except SourceError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable job details: {exc!r}"
            ) from exc

    def _visitor_token(self) -> str:
        """The token the search takes as a bearer, valid 24 hours, asked from its own address
        with an empty `POST`, as the site's script does when its token cookie is missing."""
        if self._token is None:
            answer = self._request(
                TOKEN_URL, headers={**SITE_HEADERS, "Accept": "application/json"}
            )
            token = _json_object(answer).get("accessToken")
            if not isinstance(token, str) or not token:
                raise SourceError(
                    SourceErrorKind.UNEXPECTED_FORMAT, f"{TOKEN_URL} answered no visitor token"
                )
            self._token = token
        return self._token

    def _request(
        self,
        url: str,
        *,
        json: Any = None,
        headers: Mapping[str, str] | None = None,
        token_bound: bool = False,
    ) -> _Answer:
        """One `POST`, paced, retried while the site says "not now", sent again through the
        proxy when the site refuses the address (at once for a block, at the third HTTP 429 in a
        row for a refusal for now, as every source's: `sources/http.py`), and turned into a
        `SourceError` when it refuses. A `token_bound` request (the search, whose bearer is the
        token of the session that fetched it) is not sent again on a new session, which would
        refuse that token: it fails, and the search's own retry fetches a token on the new
        session."""
        waits = iter(RETRY_WAITS)
        fresh_session_tried = False  # for this request, once it goes through the proxy
        refusals = 0  # the HTTP 429 this request met in a row on the machine's address
        while True:
            # Each request, a retry or a resend through the proxy too, goes only while the run
            # goes on, as the shared client's: a request of the pace's length or more leaves
            # `_pace` no wait in which to see a stop.
            raise_if_the_run_is_ending()
            self._pace()
            answer = self._send(url, json=json, headers=headers)
            status = answer.status_code
            blocked = bool(answer.headers.get("cf-mitigated")) or status in {401, 403}
            if not self._using_proxy:
                # In a row: another answer between two refusals (a 5xx) starts the count again.
                refusals = refusals + 1 if status == 429 else 0
            # Cloudflare's check or an access refusal at once, a refusal for now at its third
            # time in a row: the address may be what the site dislikes. Sent again through the
            # proxy, and once more through a fresh proxy session when the site refuses the
            # proxy's address too (new connections, which a rotating proxy serves from another
            # address), as the shared client does (`sources/http.py`). The token is dropped at
            # each new session and fetched again by the search's retry or the next search, as a
            # search sent with another session's token may be refused; so the search, bound to its
            # token, waits out a refusal for now through the proxy rather than paying a new session
            # and a token request for each, which the token request itself does not. The proxy URL
            # is never logged.
            if self._using_proxy:
                refused_for_now = status == 429 and not token_bound
            else:
                refused_for_now = refusals >= REFUSALS_BEFORE_PROXY
            if blocked or refused_for_now:
                if answer.headers.get("cf-mitigated"):
                    reason = f"Cloudflare checked {url}"
                elif blocked or self._using_proxy:
                    reason = f"HTTP {status} from {url}"
                else:
                    reason = f"HTTP {status} from {url}, {refusals} times in a row"
                if (
                    self._proxy
                    and not fresh_session_tried
                    and hasattr(self._site, "switch_to_proxy")
                ):
                    fresh_session_tried = self._using_proxy
                    logger.info(
                        "upwork: %s at request %d of the collection, retrying through %s",
                        reason,
                        self._requests_sent,
                        "a new proxy session" if self._using_proxy else "the proxy",
                    )
                    self._site.switch_to_proxy(self._proxy)
                    self._token = None
                    self._using_proxy = True
                    if token_bound:
                        raise SourceError(SourceErrorKind.ACCESS_DENIED, reason)
                    continue
                if blocked:
                    raise SourceError(SourceErrorKind.ACCESS_DENIED, reason)
            if status == 429 or status >= 500:
                wait = next(waits, None)
                if wait is None:
                    # A refusal waited out is a failure of the site, not of this client's
                    # access, as the shared client reads it (`sources/http.py`).
                    raise SourceError(
                        SourceErrorKind.NETWORK, f"HTTP {status} from {url} after retries"
                    )
                self._sleep(wait)
                continue
            if status != 200:
                raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, f"HTTP {status} from {url}")
            return answer

    def _send(
        self,
        url: str,
        *,
        json: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> _Answer:
        self._requests_sent += 1
        try:
            return self._site.post(
                url,
                json=json,
                headers=headers or {},
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except SourceError:
            raise
        except Exception as exc:  # a transport failure, whatever the client in use
            if self._using_proxy:
                # curl repeats a proxy address it cannot use, credentials included: only the kind
                # of failure is told, as the shared client does (sources/http.py).
                code = getattr(exc, "code", None)
                kind = f"{type(exc).__name__}, curl code {code}" if code else type(exc).__name__
                failure = f"the request through the proxy failed ({kind})"
                raise SourceError(SourceErrorKind.NETWORK, f"{url}: {failure}") from exc
            raise SourceError(SourceErrorKind.NETWORK, f"{url}: {exc}") from exc

    def _pace(self) -> None:
        """Space the requests of a collection: the site's search is behind Cloudflare."""
        if self._last_request_at is not None:
            remaining = REQUEST_DELAY_SECONDS - (time.monotonic() - self._last_request_at)
            if remaining > 0:
                self._sleep(remaining)
        self._last_request_at = time.monotonic()

    def _offer_from_result(self, result: Any) -> RawItem:
        try:
            return self._map_result(result)
        except SourceError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable job: {exc!r}"
            ) from exc

    def _map_result(self, result: dict[str, Any]) -> RawItem:
        job = result["jobTile"]["job"]
        ciphertext = job["cipherText"]
        if not isinstance(ciphertext, str) or not ciphertext.startswith("~"):
            raise ValueError(f"unexpected job address {ciphertext!r}")
        extra: dict[str, Any] = {}
        hourly_min, hourly_max = _hourly_bounds(job)
        # One pay per job, read in this order: an hourly range, a fixed price, a weekly retainer.
        paid_hourly = hourly_min is not None or hourly_max is not None
        fixed_price = None if paid_hourly else _fixed_price(job)
        if not paid_hourly and fixed_price is None:
            weekly = _amount(job.get("weeklyRetainerBudget"))
            if weekly is not None:
                # No field states a retainer: the extraction reads it from this label.
                extra["pay_label"] = f"${weekly:,.0f} / week"
        duration = _duration_label(job)
        seniority = SENIORITIES.get(str(job.get("contractorTier")))
        if seniority:
            extra["seniority"] = seniority
        return RawItem(
            source=self.name,
            native_id=str(job["id"]),
            url=f"{SITE}/jobs/{ciphertext}",
            published_at=_published_at(job),
            title=clean_text(result.get("title")),
            text=_without_highlights(result.get("description") or ""),
            facts=SourceFacts(
                # Every job on Upwork is a contract with a client, done remotely; a country the
                # text limits candidates to is still read by the extraction.
                contract_types=[ContractType.FREELANCE],
                remote_policy=RemotePolicy.FULL_REMOTE,
                # The marketplace's only currency, a rate the text writes without one included.
                currency="USD",
                hourly_rate_min=hourly_min,
                hourly_rate_max=hourly_max,
                budget_min=fixed_price,
                budget_max=fixed_price,
                skills=_skills(result.get("ontologySkills") or []),
                duration=DURATIONS.get(duration) if duration else None,
                duration_text=duration,
                workload=WORKLOADS.get(str(job.get("hourlyEngagementType"))),
                extra=extra,
            ),
        )


def _published_at(job: dict[str, Any]) -> datetime:
    """When the site published the job; its creation date when it states no publication."""
    stamp = job.get("publishTime") or job.get("createTime")
    if not isinstance(stamp, str):
        raise ValueError("no publication date")
    try:
        return iso_datetime(stamp)
    except ValueError as exc:
        raise ValueError(f"unreadable date {stamp!r}") from exc


def _hourly_bounds(job: dict[str, Any]) -> tuple[float | None, float | None]:
    """An hourly job's lowest and highest rate, each None when the client leaves it unset."""
    return _amount(job.get("hourlyBudgetMin")), _amount(job.get("hourlyBudgetMax"))


def _fixed_price(job: dict[str, Any]) -> float | None:
    """A fixed-price job's amount, or None when the client states none."""
    fixed = job.get("fixedPriceAmount")
    return _amount(fixed.get("amount")) if isinstance(fixed, dict) else None


def _duration_label(job: dict[str, Any]) -> str | None:
    """The engagement's expected duration, as the site labels it ("1 to 3 months")."""
    for field in ("hourlyEngagementDuration", "fixedPriceEngagementDuration"):
        duration = job.get(field) or {}
        label = clean_text(duration.get("label")) if isinstance(duration, dict) else None
        if label:
            return label
    return None


def _skills(entries: list[Any]) -> list[str]:
    """The job's skills as the site lists them: a parent skill gives way to its listed child."""
    parents = {
        entry.get("parentSkillUid")
        for entry in entries
        if isinstance(entry, dict) and entry.get("parentSkillUid")
    }
    labels = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        label = clean_text(entry.get("prefLabel")) or clean_text(entry.get("freeText"))
        if not label or entry.get("uid") in parents:
            continue
        labels.append(label)
    return list(dict.fromkeys(labels))


def _without_highlights(text: str) -> str:
    """The description without the site's highlight markers (`H^word^H`), which nothing reads."""
    return _HIGHLIGHT.sub(r"\1", text).strip()


def _amount(value: Any) -> float | None:
    """`value` as an amount of money, or None when the site states none.

    The site sends a fixed price's amount as a decimal string (`"500.0"`) and an hourly rate as a
    number; a boolean is neither. An amount of zero is one the client left unset: as a fact, it
    would exclude the offer for a pay of nothing.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        amount = float(value)
    elif isinstance(value, str):
        try:
            amount = float(value)
        except ValueError:
            return None
    else:
        return None
    return amount if amount > 0 else None


def _json_object(answer: _Answer) -> dict[str, Any]:
    try:
        payload = answer.json()
    except ValueError as exc:
        raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable answer: {exc!r}") from exc
    if not isinstance(payload, dict):
        raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, "the answer is not a JSON object")
    return payload


def _ciphertext(url: str | None) -> str | None:
    """The job's ciphertext ("~02…"), the id its query takes, from the address this module gave
    the offer (`{SITE}/jobs/{ciphertext}`)."""
    prefix = f"{SITE}/jobs/"
    if not url or not url.startswith(prefix):
        return None
    ciphertext = url[len(prefix) :]
    return ciphertext if ciphertext.startswith("~") and "/" not in ciphertext else None


def _read_job_details(payload: dict[str, Any]) -> _JobDetails:
    """A job's details answer: the names of the places its client wants its freelancers in, as
    its query answers them, without repeats (countries, "United States"; regions, "Europe"; and
    the region it places the client's choice in), and whether it is private or filled. A job its
    query hides from a visitor names no place. Raises `KeyError`, `TypeError` or `ValueError` on
    another shape."""
    if errors := payload.get("errors"):
        codes = {str((error.get("extensions") or {}).get("code")) for error in errors}
        if codes <= HIDDEN_JOB_ERRORS:
            return _JobDetails(places=[], closed=PRIVATE_JOB_ERROR in codes)
        raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, f"job details refused: {errors}")
    job = payload["data"]["jobPubDetails"]
    # A job that opened no position (0, as one of 31 recent jobs answered) says nothing of it.
    activity = (job.get("opening") or {}).get("clientActivity") or {}
    hired, positions = activity.get("totalHired"), activity.get("numberOfPositionsToHire")
    if not all(value is None or type(value) is int for value in (hired, positions)):
        raise ValueError(f"unexpected hires {hired!r} of {positions!r}")
    filled = bool(positions and hired is not None and hired >= positions)
    qualifications = job["qualifications"] or {}
    region = (qualifications.get("location") or {}).get("worldRegion")
    names = [
        *(qualifications.get("countries") or []),
        *(qualifications.get("regions") or []),
        *([region] if region else []),
    ]
    if not all(isinstance(name, str) for name in names):
        raise ValueError(f"unexpected places {names!r}")
    places = list(dict.fromkeys(name.strip() for name in names if name.strip()))
    return _JobDetails(places=places, closed=filled)


def offer_url_key(url: str) -> str | None:
    """The key shared by every address of one Upwork job (see `SourceSpec.url_key`).

    The site addresses a job by its ciphertext in short (`/jobs/~0221...`) and by a slug with it
    (`/freelance-jobs/apply/Some-Title_~0221.../`), so the key is the ciphertext's digits.
    """
    match = _OFFER_URL.match(url)
    return f"site:upwork:{match.group(1)}" if match else None


register_source(
    SourceSpec(
        "upwork",
        UpworkOptions,
        UpworkSource,
        url_key=offer_url_key,
        display_name="Upwork",
        logo=LOGO_FOLDER / "upwork.png",
        description="The worldwide marketplace of freelance gigs, many in AI, automation and data.",
        remote_only=True,
        options_text={
            "max_pages_per_keyword": OptionText(
                label="Pages per keyword",
                hint="50 missions a page, the newest first: 4 pages cover about two days.",
            ),
        },
    )
)
