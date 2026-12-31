"""LinkedIn source: the job search that linkedin.com serves visitors, sent signed in when the
user gives a session.

Two functions, as the site itself is built. `fetch_offers` reads the public results page
(`/jobs/search`), which lists up to 60 offers in one request: a card each, with title, company,
location and date. `fetch_offer_details` reads one offer's guest detail page for its full
description, its criteria and its pay range; the graph calls it only for offers that passed the
relevance filter. LinkedIn's search reads the words of the query and ignores its work-mode filter,
signed in as well as signed out, and its guest search ignores the contract filter too (the signed-in
one is not sent: it is the poster's label, often wrong). So the query carries the profile's terms
as words (`search_query`: "freelance" for a freelance-only profile, "remote" for a full-remote
one), and only the location and the date window (in seconds) narrow it besides; the analysis
filters apply the profile's other preferences.

The signed-in search is the same search as LinkedIn's own web app calls it (its internal API,
Voyager), with the session of an account the user chose (`LINKEDIN_LI_AT` and
`LINKEDIN_JSESSIONID`): the same query, the same number of cards, and cards that state each
offer's work mode, which the guest pages never show. It replaces the guest search whenever a
session is given. Detail pages stay guest pages, so the account only searches. A refused
signed-in search (an expired session, a security check) hands over to the guest search for the
rest of the collection. What was measured of both searches is in `docs/sources.md`.

LinkedIn rate-limits guest traffic: requests are spaced by a random delay and sent one at a
time (the graph also asks for detail pages one at a time), a refusal (HTTP 429, 999 or a
redirect to the sign-in wall) is retried after a pause and, refused a third time, sent through
the operator's proxy when `HTTP_PROXY` is set, as every source's (`sources/http.py`); a search
refused through that loses its keyword and the next one is still asked, as LinkedIn refuses
guest searches at random, keeping what was already read. Signed-in searches are spaced like a
person browsing, in a random order of keywords and places, never retried and never sent through
the proxy.
"""

import logging
import math
import os
import random
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup, Tag
from pydantic import Field

from indijobhunter.domain.cities import locate_cities
from indijobhunter.domain.items import (
    ContractType,
    OfferCandidate,
    RawItem,
    RemotePolicy,
    SourceFacts,
)
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.domain.places import COUNTRY_NAMES, WORLDWIDE, place_code, place_name
from indijobhunter.domain.text import fold_case_and_accents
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
from indijobhunter.sources.http import PoliteHttpClient
from indijobhunter.sources.values import iso_datetime, searched_keywords

logger = logging.getLogger(__name__)

# The public results page lists the first 60 offers of a search in one request (its `start` is
# redirected to 0). The guest API behind its scrolling pages 10 at a time up to 1,000, which the
# source does not read: past the first offers, LinkedIn fills the results with related ones.
SEARCH_PAGE_PATH = "/jobs/search"
MAX_RESULTS_PER_SEARCH = 60
DETAIL_PATH = "/jobs-guest/jobs/api/jobPosting/{job_id}"
# Searching without a country: LinkedIn's location for the whole world.
WORLDWIDE_LOCATION = place_name(WORLDWIDE)
# LinkedIn's search takes its distance in miles.
KM_PER_MILE = 1.609344
_RETRY_WAITS = (15.0, 60.0)
_MIN_WINDOW = timedelta(hours=1)
_MAX_WINDOW = timedelta(days=365)  # `f_TPR` takes any number of seconds; a year was measured
_REFUSAL_STATUSES = (999,)  # LinkedIn's own "go away", besides 429
# English pages keep the criteria labels and the "2 hours ago" dates stable.
_HEADERS = {"Accept-Language": "en-US,en;q=0.9"}
# A guest offer page: /jobs/view/{id} or /jobs/view/{slug}-{id}, on any LinkedIn subdomain.
_OFFER_URL = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?#]*-)?(\d+)", re.IGNORECASE)
_AGO = re.compile(r"(\d+)\s+(minute|hour|day|week|month)s?\s+ago", re.IGNORECASE)
_AGO_UNITS = {
    "minute": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
    "week": timedelta(weeks=1),
    "month": timedelta(days=30),
}
# One end of a detail page's pay range: "€550.00/daily", "$60.00/hr", "€70,000.00/yr".
_PAY_BOUND = re.compile(r"([€$£])\s?([\d,]+(?:\.\d+)?)\s?/\s?([a-z]+)", re.IGNORECASE)
_CRITERIA = {
    "seniority level": "seniority_level",
    "employment type": "employment_type_label",  # set by the poster, often wrong
    "job function": "job_function",
    "industries": "industries",
}


BASE_URL = "https://www.linkedin.com"
# A random pause between two requests, between these bounds: LinkedIn blocks bursts.
MIN_DELAY_SECONDS = 1.5
MAX_DELAY_SECONDS = 3.0
LOOKBACK_MARGIN_HOURS = 2.0  # covers LinkedIn's indexing delay

# The signed-in search: the job cards LinkedIn's web app reads from its internal API (Voyager),
# with the query syntax of its own requests (rest.li: parentheses, colons and commas are the
# structure, values are percent-encoded).
SIGNED_IN_SEARCH_PATH = "/voyager/api/voyagerJobsDashJobCards"
SIGNED_IN_SEARCH_DECORATION = (
    "com.linkedin.voyager.dash.deco.jobs.search.JobSearchCardsCollection-174"
)
# The work modes as a signed-in card names them.
_CARD_WORK_MODES = {
    "On-site": RemotePolicy.ONSITE,
    "Remote": RemotePolicy.FULL_REMOTE,
    "Hybrid": RemotePolicy.HYBRID,
}
# A signed-in card's location line ends with the work mode: "Paris, Île-de-France, France (Hybrid)".
_CARD_LOCATION = re.compile(r"^(?P<location>.*?)\s*\((?P<mode>On-site|Remote|Hybrid)\)\s*$")
_JOB_CARD_URN = re.compile(r"^urn:li:fsd_jobPostingCard:\((?P<job_id>\d+),")
# Signed-in searches are spaced like a person browsing, never in a burst: an account searching
# like a crawler is the kind LinkedIn restricts.
SIGNED_IN_MIN_DELAY_SECONDS = 8.0
SIGNED_IN_MAX_DELAY_SECONDS = 20.0
# The headers LinkedIn's web app sends from a current desktop Chrome. A session used with a
# robot's user agent would stand out at once, so the signed-in search does not send the
# project's honest user agent that every guest request carries.
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)
# The session's two cookies, which the user copies from a browser signed in to the account
# they chose (`docs/sources.md`).
LI_AT_ENV = "LINKEDIN_LI_AT"
JSESSIONID_ENV = "LINKEDIN_JSESSIONID"
# What a cookie value may hold (RFC 6265): visible ASCII but quotes, commas, semicolons and
# backslashes. A value pasted with a space or typographic quotes would make the request fail with
# an error quoting it, so it is refused before it reaches a header.
_COOKIE_VALUE = re.compile(r"^[!#-+\--:<-\[\]-~]+$")


class LinkedInOptions(SourceOptions):
    """LinkedIn options (`sources.linkedin` in `settings.yaml`)."""

    # Offers kept per keyword and location, in LinkedIn's order: one request of either search,
    # which lists up to 60.
    max_results_per_keyword: int = Field(default=30, ge=1, le=MAX_RESULTS_PER_SEARCH)
    max_detail_requests: int = Field(default=200, ge=0, le=1000)  # detail pages read per run


@dataclass(frozen=True)
class SearchPlace:
    """A place a search reads: its name as LinkedIn takes it and, around a city, the distance in
    miles, the city's id and country in the city table, and the place searched instead when
    LinkedIn finds another city (the country)."""

    location: str
    miles: int | None = None
    city_id: int | None = None
    country: str | None = None
    instead: "SearchPlace | None" = None

    def searched_as(self, searched: str) -> bool:
        """Whether LinkedIn searched this place, as its search bar names what it searched: a
        country or a region by its own name; a city by a name the city table reads as the same
        city, in any of its languages and with the country it names ("Bordeaux, Nouvelle-Aquitaine,
        France" or "Greater Bordeaux Metropolitan Area" for Bordeaux; "Cologne, North
        Rhine-Westphalia, Germany" for Köln; not Lille in France for Lille in Belgium)."""
        if self.city_id is None:
            return fold_case_and_accents(searched) == fold_case_and_accents(self.location)
        return any(city.id == self.city_id for city in locate_cities(searched, None, self.country))


@dataclass
class _OfferCard:
    job_id: str
    title: str
    company: str | None
    location: str | None
    published_at: datetime
    remote_policy: RemotePolicy | None = None  # stated by the signed-in search only
    # Found by the signed-in search only: a job the public page lists too counts as public, so
    # what the public search finds is never undercounted.
    found_signed_in: bool = False
    keywords: set[str] = field(default_factory=set)

    def gather(self, copy: "_OfferCard") -> None:
        """Take in a copy of this job: its keywords, and public when either was found public."""
        self.keywords |= copy.keywords
        self.found_signed_in = self.found_signed_in and copy.found_signed_in


@dataclass(frozen=True)
class LinkedInSession:
    """A signed-in LinkedIn session: two cookies of a browser signed in to the account the
    user chose. They are never shown: not in a log, an error or a repr."""

    li_at: str = field(repr=False)
    jsessionid: str = field(repr=False)  # "ajax:<digits>", without the quotes LinkedIn adds

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] = os.environ) -> "LinkedInSession | None":
        """The session in `LINKEDIN_LI_AT` and `LINKEDIN_JSESSIONID`, or None without both or
        when one is no cookie value (a warning names the variable, never its value)."""
        values: dict[str, str] = {}
        for name in (LI_AT_ENV, JSESSIONID_ENV):
            value = environ.get(name, "").strip().strip('"')
            if value and not _COOKIE_VALUE.match(value):
                logger.warning(
                    "linkedin: %s is no cookie value (copied with a space or typographic quotes?), "
                    "LinkedIn is read signed out",
                    name,
                )
                return None
            values[name] = value
        if not values[LI_AT_ENV] or not values[JSESSIONID_ENV]:
            return None
        return cls(values[LI_AT_ENV], values[JSESSIONID_ENV])

    def headers(self) -> dict[str, str]:
        """The headers of a signed-in request from LinkedIn's web app: the session's cookies,
        the anti-forgery token LinkedIn derives from `JSESSIONID`, and a browser's identity."""
        return {
            "User-Agent": _BROWSER_USER_AGENT,
            "Accept": "application/vnd.linkedin.normalized+json+2.1",
            "Accept-Language": "en-US,en;q=0.9",
            "Cookie": f'li_at={self.li_at}; JSESSIONID="{self.jsessionid}"',
            "csrf-token": self.jsessionid,
            "x-li-lang": "en_US",
            "x-restli-protocol-version": "2.0.0",
        }


class LinkedInSource(BaseSource):
    """LinkedIn jobs through its search and its public detail pages, the search signed in when a
    session is given."""

    name = "linkedin"
    supports_keywords = True

    def __init__(
        self,
        options: LinkedInOptions,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        uniform: Callable[[float, float], float] = random.uniform,
        session: LinkedInSession | None = None,
        shuffle: Callable[[list[tuple[str, SearchPlace]]], None] = random.shuffle,
    ) -> None:
        self._options = options
        # A redirect is a refusal: LinkedIn sends refused guests to its sign-in wall. A refusal
        # means LinkedIn rate-limits the machine's address, which a server's meets after a few
        # pages: waited out 15 then 60 seconds, then, refused a third time, the request and the
        # later guest requests go through `HTTP_PROXY` when it is set, as every source's.
        self._http = PoliteHttpClient(
            min_delay_seconds=MIN_DELAY_SECONDS,
            max_delay_seconds=MAX_DELAY_SECONDS,
            retry_waits=_RETRY_WAITS,
            refusal_statuses=_REFUSAL_STATUSES,
            redirect_is_refusal=True,
            headers=_HEADERS,
            client=client,
            sleep=sleep,
            uniform=uniform,
        )
        # Its own client, so that no guest request ever carries the session. A refusal is not
        # retried (no retry waits): an expired session or a security check is no reason to insist.
        # Nor is it sent through the proxy: the session would show up from a second address right
        # after a refusal, the pattern LinkedIn's account protection reads, and an ended session
        # is no address's fault. The guest search takes over instead.
        self._signed_in_http = (
            PoliteHttpClient(
                min_delay_seconds=SIGNED_IN_MIN_DELAY_SECONDS,
                max_delay_seconds=SIGNED_IN_MAX_DELAY_SECONDS,
                retry_waits=(),
                refusal_statuses=_REFUSAL_STATUSES,
                redirect_is_refusal=True,
                proxy_fallback=False,
                headers=session.headers(),
                client=client,
                sleep=sleep,
                uniform=uniform,
            )
            if session is not None
            else None
        )
        self._shuffle = shuffle
        # LinkedIn's id of each place searched, and what its public page says it searched.
        self._geo_ids: dict[str, str | None] = {}
        self._lookups: dict[str, tuple[str | None, str | None]] = {}
        self._clock = clock
        # The graph requests detail pages one at a time, within this budget per collection.
        self._detail_requests_left = options.max_detail_requests
        self._refused = False

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        """Search each keyword in each of the profile's places: signed in when a session is given,
        as a guest otherwise or once the signed-in search fails."""
        self._http.start_collection()
        self._detail_requests_left = self._options.max_detail_requests
        self._refused = False
        started = self._clock()
        keywords = searched_keywords(request.keywords)
        if not keywords:
            logger.info("linkedin: no keywords given, nothing to search")
            return FetchResult(items=[], new_cursor=None)
        wanted = started - request.since
        window = min(max(wanted, _MIN_WINDOW), _MAX_WINDOW) + timedelta(hours=LOOKBACK_MARGIN_HOURS)
        signed_in = self._signed_in_http
        if signed_in is not None:
            signed_in.start_collection()
        cards: dict[str, _OfferCard] = {}
        refused_searches = 0
        try:
            places = [self._place_linkedin_finds(place) for place in search_places(request.scope)]
            searches = [(keyword, place) for keyword in keywords for place in places]
            if signed_in is not None:
                self._shuffle(searches)  # the same order every morning would be a robot's pattern
            for keyword, place in searches:
                # The signed-in search reads a place by its LinkedIn id only; a place without one
                # (unknown to LinkedIn, or a results page that changed) is a guest search.
                geo_id = self._geo_id(place) if signed_in is not None else None
                if signed_in is not None and geo_id is not None:
                    try:
                        self._search_offers_signed_in(
                            signed_in, keyword, geo_id, place, window, request.scope, cards
                        )
                        continue
                    except SourceError as exc:
                        signed_in = None
                        _log_signed_in_failure(exc)
                try:
                    self._search_offers(keyword, place, window, started, request.scope, cards)
                except SourceError as exc:
                    # LinkedIn refuses guest searches at random rather than past a rate: from a
                    # home address three in four, at a search every 3, 10 or 20 seconds alike
                    # (docs/sources.md, "From a home address"). A refused search is one keyword
                    # lost, so the next one is still asked.
                    refused_searches += 1
                    logger.warning(
                        "linkedin: a search refused (%s), the next one goes on", exc.message
                    )
            self._refused = refused_searches == len(searches)
        except SourceError as exc:  # a refused place lookup: keep what was already read
            self._refused = True
            logger.warning("linkedin: search stopped, %s (%d offers kept)", exc.message, len(cards))
        if refused_searches:
            logger.warning("linkedin: %d searches of %d refused", refused_searches, len(searches))
        if self._refused and not cards:
            raise SourceError(SourceErrorKind.NETWORK, "LinkedIn refused the guest search")

        distinct = _one_card_per_job(list(cards.values()))
        # The search window runs up to now: the next collection starts here, unless this one
        # stopped early, so the next run reads the whole window again (the dedup drops what
        # was already seen). The window is capped at a year: older offers are left out, which
        # the run reports as a truncated collection.
        incomplete = self._refused or refused_searches > 0
        return FetchResult(
            items=[self._offer_from_card(card, keywords) for card in distinct],
            new_cursor=None if incomplete else started,
            truncated=incomplete or wanted > _MAX_WINDOW,
        )

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        """Complete `offer` with its guest detail page: description and criteria."""
        if offer.has_full_details:
            return offer
        if self._refused:
            return offer
        if self._detail_requests_left <= 0:
            logger.info("linkedin: detail budget spent, %s keeps its summary", offer.native_id)
            return offer
        self._detail_requests_left -= 1
        try:
            response = self._http.get(f"{BASE_URL}{DETAIL_PATH.format(job_id=offer.native_id)}")
        except SourceError as exc:
            self._refused = True
            logger.warning(
                "linkedin: detail pages refused (%s), the next offers keep summaries", exc.message
            )
            return offer
        if response is None:  # the offer was removed
            return offer
        detail = parse_offer_detail(response.text)
        description = detail.pop("description", None)
        if not description:
            return offer
        pay = detail.pop("pay", None)
        rate_min, rate_max = daily_rate_from_pay(pay)
        update: dict[str, object] = {}
        if rate_min is not None:
            update.update(daily_rate_min=rate_min, daily_rate_max=rate_max)
        elif pay:
            # Another period or currency, or a daily rate filed per year: the text decides.
            detail["pay_label"] = pay
        facts = offer.facts.model_copy(update={**update, "extra": {**offer.facts.extra, **detail}})
        return offer.model_copy(
            update={"text": description, "facts": facts, "has_full_details": True}
        )

    def close(self) -> None:
        self._http.close()
        if self._signed_in_http is not None:
            self._signed_in_http.close()

    def _search_offers(
        self,
        keyword: str,
        place: SearchPlace,
        window: timedelta,
        now: datetime,
        scope: SearchScope,
        cards: dict[str, _OfferCard],
    ) -> None:
        params = {
            "keywords": search_query(keyword, scope),
            "location": place.location,
            "f_TPR": f"r{int(window.total_seconds())}",
        }
        if place.miles is not None:
            params["distance"] = str(place.miles)
        response = self._http.get(f"{BASE_URL}{SEARCH_PAGE_PATH}", params)
        if response is None:
            return
        searched = searched_location(response.text)
        if searched and not place.searched_as(searched):
            # A place LinkedIn does not know is silently replaced (by the United States).
            logger.warning(
                "linkedin: unknown location %r (LinkedIn searched %r), its offers are skipped",
                place.location,
                searched,
            )
            return
        for card in parse_offer_cards(response.text, now)[: self._options.max_results_per_keyword]:
            _keep_card(cards, card, keyword)

    def _search_offers_signed_in(
        self,
        http: PoliteHttpClient,
        keyword: str,
        geo_id: str,
        place: SearchPlace,
        window: timedelta,
        scope: SearchScope,
        cards: dict[str, _OfferCard],
    ) -> None:
        """One signed-in results page, for the same query and as many cards as the guest
        search; raises a `SourceError` when LinkedIn refuses it or answers something else than
        job cards. Its later pages are not read: a run that read them up to 120 cards, in five
        places instead of one, collected more than four times the offers for about as many
        qualified (`docs/sources.md`)."""
        count = self._options.max_results_per_keyword
        query = search_query(keyword, scope)
        url = signed_in_search_url(query, geo_id, window, count, place.miles)
        for card in parse_signed_in_cards(http.get_json(url), self._clock())[:count]:
            _keep_card(cards, card, keyword)

    def _lookup(self, location: str) -> tuple[str | None, str | None]:
        """What LinkedIn's public results page says it searched for a place name, and the place's
        id: one guest request per place and collection, never the account. A refused page is a
        guest refusal, which stops the collection as any other does."""
        if location not in self._lookups:
            response = self._http.get(f"{BASE_URL}{SEARCH_PAGE_PATH}", {"location": location})
            page = response.text if response is not None else ""
            self._lookups[location] = (searched_location(page), resolved_geo_id(page))
        return self._lookups[location]

    def _place_linkedin_finds(self, place: SearchPlace) -> SearchPlace:
        """The home city, when LinkedIn finds it under its name; else its country, as before the
        home area was searched, rather than another city or nothing. A country or a region is
        checked by each search, as it always was."""
        if place.instead is None:
            return place
        searched, _ = self._lookup(place.location)
        if searched is None or place.searched_as(searched):
            return place
        logger.warning(
            "linkedin: LinkedIn searched %r for %r, so %r is searched instead",
            searched,
            place.location,
            place.instead.location,
        )
        return place.instead

    def _geo_id(self, place: SearchPlace) -> str | None:
        """LinkedIn's id of a place, as its public results page resolves the name. None for a
        place LinkedIn does not know (the guest search then logs and skips it) or a page without
        the id (logged here)."""
        location = place.location
        if location not in self._geo_ids:
            searched, geo_id = self._lookup(location)
            if searched and not place.searched_as(searched):
                geo_id = None
            elif geo_id is None:
                logger.warning("linkedin: no id for %r, it is searched as a guest", location)
            self._geo_ids[location] = geo_id
        return self._geo_ids[location]

    def _offer_from_card(self, card: _OfferCard, searched: list[str]) -> RawItem:
        summary = "\n".join(
            f"{label}: {value}"
            for label, value in (("Company", card.company), ("Location", card.location))
            if value
        )
        return RawItem(
            source=self.name,
            native_id=card.job_id,
            url=f"{BASE_URL}/jobs/view/{card.job_id}",
            published_at=card.published_at,
            title=card.title,
            text=summary,
            # The work mode only from the signed-in search: guests are shown none. No contract
            # type: the poster's employment type is often wrong (`employment_type_label`).
            facts=SourceFacts(
                company=card.company,
                locality=card.location,
                country=card_country(card.location),
                remote_policy=card.remote_policy,
            ),
            has_full_details=False,
            keywords=[keyword for keyword in searched if keyword in card.keywords],
            found_signed_in=card.found_signed_in,
        )


def offer_url_key(url: str) -> str | None:
    """The key shared by every URL variant of one LinkedIn offer (see `SourceSpec.url_key`)."""
    match = _OFFER_URL.search(url)
    return f"site:linkedin:{match.group(1)}" if match else None


def _keep_card(cards: dict[str, _OfferCard], card: _OfferCard, keyword: str) -> None:
    """Keep the first card of each job id, which gathers the later ones and the keyword."""
    card.keywords.add(keyword)
    first = cards.setdefault(card.job_id, card)
    if first is not card:
        first.gather(card)


def _one_card_per_job(cards: list[_OfferCard]) -> list[_OfferCard]:
    """One card per (title, company): employers post the same job once per city, each with its
    own id. The first card is kept and gathers its copies."""
    kept: dict[tuple[str, str], _OfferCard] = {}
    for card in cards:
        key = (card.title.casefold(), (card.company or "").casefold())
        first = kept.setdefault(key, card)
        if first is not card:
            first.gather(card)
    return list(kept.values())


def _text_of(node: Tag | None) -> str | None:
    """The text of a page's node, spaces collapsed; None for a missing or empty node."""
    if node is None:
        return None
    return " ".join(node.get_text().split()) or None


def _publication_time(time_tag: Tag | None, now: datetime) -> datetime:
    """Posting time: "2 hours ago" is precise, otherwise the listed day, otherwise now."""
    if time_tag is None:
        return now
    match = _AGO.search(time_tag.get_text())
    if match and match.group(2).lower() in ("minute", "hour"):
        return now - int(match.group(1)) * _AGO_UNITS[match.group(2).lower()]
    listed = time_tag.get("datetime")
    if isinstance(listed, str):
        try:
            return iso_datetime(listed)
        except ValueError:
            pass
    if match:
        return now - int(match.group(1)) * _AGO_UNITS[match.group(2).lower()]
    return now


def search_places(scope: SearchScope) -> list[SearchPlace]:
    """The places of the profile's searches. A profile that refuses full remote searches its home
    city within its radius, in miles rounded up, so the first cards are near home rather than
    across its country (measured in `docs/sources.md`). Otherwise the English name of each of the
    profile's places, a region searched besides its countries (its results are another
    selection, not theirs); the whole world when the profile names none. A profile names 5
    places at most (`MAX_COUNTRIES`)."""
    area = scope.home_area
    if area is not None:
        return [
            SearchPlace(
                location=f"{area.city}, {place_name(area.country)}",
                miles=math.ceil(area.radius_km / KM_PER_MILE),
                city_id=area.city_id,
                country=area.country,
                instead=SearchPlace(place_name(area.country)),
            )
        ]
    if not scope.countries:
        return [SearchPlace(WORLDWIDE_LOCATION)]
    names = dict.fromkeys(place_name(country) for country in scope.countries)
    return [SearchPlace(name) for name in names]


def card_country(location: str | None) -> str | None:
    """The country code of a card's location ("Paris, Île-de-France, France" gives FR), when
    its last part names a country."""
    if not location:
        return None
    code = place_code(location.rsplit(",", 1)[-1])
    return code if code in COUNTRY_NAMES else None


def parse_offer_cards(html: str, now: datetime) -> list[_OfferCard]:
    """Offer cards of a results page, in LinkedIn's order; a card without id or title is skipped."""
    soup = BeautifulSoup(html, "html.parser")
    cards: list[_OfferCard] = []
    for node in soup.select('[data-entity-urn^="urn:li:jobPosting:"]'):
        job_id = str(node["data-entity-urn"]).rsplit(":", 1)[-1]
        title = _text_of(node.select_one(".base-search-card__title"))
        if not job_id.isdigit() or not title:
            continue
        cards.append(
            _OfferCard(
                job_id=job_id,
                title=title,
                company=_text_of(node.select_one(".base-search-card__subtitle")),
                location=_text_of(node.select_one(".job-search-card__location")),
                published_at=_publication_time(node.select_one("time"), now),
            )
        )
    return cards


def searched_location(html: str) -> str | None:
    """The location a results page searched, as LinkedIn shows it in its search bar."""
    field = BeautifulSoup(html, "html.parser").select_one("input#job-search-bar-location")
    value = field.get("value") if field is not None else None
    if not isinstance(value, str):
        return None
    return value.strip() or None


def resolved_geo_id(html: str) -> str | None:
    """LinkedIn's id of the place a public results page searched (its hidden `geoId` field)."""
    field = BeautifulSoup(html, "html.parser").select_one('input[name="geoId"]')
    value = field.get("value") if field is not None else None
    return value.strip() if isinstance(value, str) and value.strip().isdigit() else None


def daily_rate_from_pay(pay: str | None) -> tuple[float | None, float | None]:
    """The daily rate of a detail page's pay range as (min, max) in euros, or (None, None).

    Only a range in euros per day is a rate: some posters file a daily rate per year ("€400.00/yr
    - €500.00/yr"), and a salary or another currency is no daily rate in euros.
    """
    bounds = _PAY_BOUND.findall(pay or "")
    if not bounds or len(bounds) > 2:
        return None, None
    if any(currency != "€" or period.lower() != "daily" for currency, _, period in bounds):
        return None, None
    amounts = [float(amount.replace(",", "")) for _, amount, _ in bounds]
    low, high = PLAUSIBLE_DAILY_RATE
    if any(not low <= amount <= high for amount in amounts):
        return None, None
    return min(amounts), max(amounts)


def parse_offer_detail(html: str) -> dict[str, str]:
    """Description, criteria and pay range of a guest detail page (English labels)."""
    soup = BeautifulSoup(html, "html.parser")
    detail: dict[str, str] = {}
    markup = soup.select_one(".show-more-less-html__markup")
    if markup is not None:
        detail["description"] = html_to_markdown(str(markup))
    for item in soup.select(".description__job-criteria-item"):
        label = _text_of(item.select_one(".description__job-criteria-subheader"))
        value = _text_of(item.select_one(".description__job-criteria-text"))
        key = _CRITERIA.get((label or "").casefold())
        if key and value:
            detail[key] = value
    pay = _text_of(soup.select_one(".compensation__salary"))
    if pay:
        detail["pay"] = pay
    return detail


def _log_signed_in_failure(error: SourceError) -> None:
    """Tell the user why the guest search took over, and what to do about it."""
    if error.kind == SourceErrorKind.UNEXPECTED_FORMAT:
        advice = "LinkedIn changed its answer: the source needs updating"
    else:
        advice = f"if it persists, renew the session in {LI_AT_ENV} and {JSESSIONID_ENV}"
    logger.warning(
        "linkedin: signed-in search failed (%s), the guest search takes over; %s",
        error.message,
        advice,
    )


def search_query(keyword: str, scope: SearchScope) -> str:
    """The query of a keyword, guest or signed in: LinkedIn's search reads the words where it
    ignores its filters (or the filter would read a wrong label), so "freelance" steers it for a
    freelance-only profile and "remote" for a full-remote one (measured in `docs/sources.md`)."""
    words = [keyword]
    if set(scope.contract_types) == {ContractType.FREELANCE}:
        words.append("freelance")
    if set(scope.work_modes) == {RemotePolicy.FULL_REMOTE}:
        words.append("remote")
    return " ".join(words)


def signed_in_search_url(
    query: str, geo_id: str, window: timedelta, count: int, miles: int | None = None
) -> str:
    """The signed-in search's URL, written by hand: the rest.li query keeps its parentheses,
    colons and commas as they are, and encodes the values as a form does (a space is "+": with
    "%20", LinkedIn does not read the keywords and returns unrelated offers). The place is its id
    (`locationUnion`): a place name (`locationFallback`) is ignored for the account's own. Around
    a city, `miles` is the search's distance (`distance` among its filters)."""
    filters = f"timePostedRange:List(r{int(window.total_seconds())})"
    if miles is not None:
        filters = f"distance:List({miles}),{filters}"
    search = (
        f"(origin:JOB_SEARCH_PAGE_QUERY_EXPANSION,keywords:{quote_plus(query, safe='')},"
        f"locationUnion:(geoId:{geo_id}),selectedFilters:({filters}),"
        "spellCorrectionEnabled:true)"
    )
    return (
        f"{BASE_URL}{SIGNED_IN_SEARCH_PATH}?decorationId={SIGNED_IN_SEARCH_DECORATION}"
        f"&count={count}&q=jobSearch&query={search}&start=0"
    )


def parse_signed_in_cards(answer: Any, now: datetime) -> list[_OfferCard]:
    """Offer cards of a signed-in results page, in LinkedIn's order, with the work mode their
    location line states. An answer without a results list is a `SourceError`."""
    data = answer.get("data") if isinstance(answer, dict) else None
    elements = data.get("elements") if isinstance(data, dict) else None
    if not isinstance(elements, list):
        raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, "no job cards in the answer")
    entities = answer.get("included")
    included = {
        entity.get("entityUrn"): entity
        for entity in (entities if isinstance(entities, list) else [])
        if isinstance(entity, dict)
    }
    cards: list[_OfferCard] = []
    for element in elements:
        union = element.get("jobCardUnion") if isinstance(element, dict) else None
        urn = union.get("*jobPostingCard") if isinstance(union, dict) else None
        if not isinstance(urn, str):
            continue
        card, match = included.get(urn), _JOB_CARD_URN.match(urn)
        title = " ".join(str((card or {}).get("jobPostingTitle") or "").split())
        if card is None or match is None or not title:
            continue
        location, remote_policy = _location_and_work_mode(_card_text(card, "secondaryDescription"))
        cards.append(
            _OfferCard(
                job_id=match.group("job_id"),
                title=title,
                company=_card_text(card, "primaryDescription"),
                location=location,
                published_at=_listed_at(card, now),
                remote_policy=remote_policy,
                found_signed_in=True,
            )
        )
    return cards


def _card_text(card: dict[str, Any], key: str) -> str | None:
    """The text of one of a signed-in card's lines (`{"text": ...}`), spaces collapsed."""
    value = card.get(key)
    text = value.get("text") if isinstance(value, dict) else None
    if not isinstance(text, str):
        return None
    return " ".join(text.split()) or None


def _location_and_work_mode(line: str | None) -> tuple[str | None, RemotePolicy | None]:
    """A signed-in card's location line split into the place and the work mode it ends with:
    "Paris, Île-de-France, France (Hybrid)" gives the place and HYBRID."""
    match = _CARD_LOCATION.match(line or "")
    if match is None:
        return line, None
    return match.group("location") or None, _CARD_WORK_MODES[match.group("mode")]


def _listed_at(card: dict[str, Any], now: datetime) -> datetime:
    """The posting time of a signed-in card (its `LISTED_DATE` footer, in milliseconds), or now."""
    items = card.get("footerItems")
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or item.get("type") != "LISTED_DATE":
            continue
        moment = item.get("timeAt")
        if isinstance(moment, int):
            try:
                return datetime.fromtimestamp(moment / 1000, UTC)
            except (OverflowError, OSError, ValueError):  # no plausible time
                return now
    return now


def build_linkedin_source(options: LinkedInOptions) -> LinkedInSource:
    """The source with the user's session when `.env` gives one (read here, never logged)."""
    return LinkedInSource(options, session=LinkedInSession.from_environment())


register_source(
    SourceSpec(
        "linkedin",
        LinkedInOptions,
        build_linkedin_source,
        url_key=offer_url_key,
        display_name="LinkedIn",
        logo=LOGO_FOLDER / "linkedin.svg",
        description=(
            "The largest job board: freelance and permanent offers from every country and trade."
        ),
        options_text={
            "max_results_per_keyword": OptionText(
                label="Offers per keyword and place",
                hint="LinkedIn lists 60 at most for each search.",
            ),
            "max_detail_requests": OptionText(
                label="Offer pages read per run",
                hint=(
                    "Only for the offers the relevance sorting keeps; beyond, an offer is "
                    "judged on its card."
                ),
            ),
        },
    )
)
