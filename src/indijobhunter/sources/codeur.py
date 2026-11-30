"""Codeur.com source: the public RSS feed of new client projects, then each project's page.

Codeur.com lists projects that clients post for freelancers, mostly small and fixed-price
(websites, automation, AI, mobile apps). Visitors get neither the category filter nor a search, so
`fetch_offers` reads the RSS feed of every project (`/projects.rss`, 35 a page, `?page=N`), which
gives the title, the publication date, the budget, the categories and the start of the description.
It keeps every project, whatever the profile's keywords: its clients, small French businesses,
describe their needs in their own words ("agent IA", "chatbot"), which keywords written for job
boards ("LLM", "AI agents") rarely match (`docs/sources.md`). The run's title filter and relevance
step choose among them, a few dozen a day at most. `fetch_offer_details` reads the project page:
the full description, the profiles wanted and the competition (quotes received, average quote).
Projects hidden from visitors ("Projet confidentiel") are skipped.

The feed gives every project a budget bracket ("Moins de 500 €", "500 € à 1 000 €", ...), even when
the client set a daily rate: only the project page shows "200 à 500 €/jour". The bracket becomes
`budget_min`/`budget_max`, and the page's budget, once read, replaces it.

The feed is ordered by listing, newest first, but a project the client relists keeps its first
publication date, so a page can hold an older project: collection stops at the first page whose
newest project is not after the cursor.
"""

import html
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup, Tag
from pydantic import Field

from indijobhunter.domain.items import ContractType, OfferCandidate, RawItem, SourceFacts
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.amounts import euros
from indijobhunter.sources.base import (
    LOGO_FOLDER,
    BaseSource,
    FetchResult,
    OptionText,
    SearchRequest,
    SourceError,
    SourceOptions,
    SourceSpec,
    register_source,
    sleep_unless_the_run_ends,
)
from indijobhunter.sources.html import html_to_markdown, html_to_text
from indijobhunter.sources.http import PoliteHttpClient

logger = logging.getLogger(__name__)

FEED_PATH = "/projects.rss"
_OFFER_URL = re.compile(r"codeur\.com/projects/(\d+)", re.IGNORECASE)
_SUMMARY = re.compile(r"Budget\s*:\s*(?P<budget>.*?)\s*-\s*Catégories\s*:\s*(?P<categories>.*)")
_DAILY_RATE = re.compile(r"(\d[\d\s ]*)\s*(?:€\s*)?à\s*(\d[\d\s ]*)\s*€\s*/\s*jour")
_AMOUNT = r"(\d[\d\s ]*)\s*€"
# The site's budget brackets: "Moins de 500 €", "500 € à 1 000 €", "10 000 € et plus".
_BUDGET_UNDER = re.compile(rf"Moins de\s*{_AMOUNT}", re.IGNORECASE)
_BUDGET_RANGE = re.compile(rf"{_AMOUNT}\s*à\s*{_AMOUNT}")
_BUDGET_OVER = re.compile(rf"{_AMOUNT}\s*et plus", re.IGNORECASE)
_HIDDEN_PROJECT = "a choisi de masquer son projet"
_QUOTES = re.compile(r"(\d+)\s+offres?\b")
_AVERAGE_QUOTE = re.compile(r"Montant moyen des devis proposés\s*:\s*(.+)")
_ESTIMATED_DELAY = re.compile(r"Estimation du délai\s*:\s*(.+)")


BASE_URL = "https://www.codeur.com"
REQUEST_DELAY_SECONDS = 1.0


class CodeurOptions(SourceOptions):
    """Codeur.com options (`sources.codeur` in `settings.yaml`)."""

    max_pages: int = Field(default=15, ge=1, le=30)  # 35 projects a page: about three weeks


class CodeurSource(BaseSource):
    """Codeur.com client projects through the public RSS feed and project pages."""

    name = "codeur"

    def __init__(
        self,
        options: CodeurOptions,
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
        """Read the feed down to the cursor and keep every project published after it."""
        self._http.start_collection()
        started = self._clock()
        items: dict[str, RawItem] = {}
        newest: datetime | None = None
        truncated = False
        for page in range(1, self._options.max_pages + 1):
            projects = self._fetch_feed_page(page)
            if not projects:
                break
            for project in projects:
                if project.published_at <= request.since or project.native_id in items:
                    continue
                # Every new project moves the cursor; an old one never does.
                newest = max(newest or project.published_at, project.published_at)
                items[project.native_id] = project
            if max(p.published_at for p in projects) <= request.since:
                break
            if page == self._options.max_pages:
                truncated = True
                logger.warning("codeur: stopped at max_pages=%d before reaching the cursor", page)
        return FetchResult(
            items=list(items.values()),
            new_cursor=min(newest, started) if newest else None,
            truncated=truncated,
        )

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        """Complete `offer` with its project page: description, profiles wanted, competition.
        The page's address comes from the feed: only one on the site itself is read, so a feed
        that names another host never sends the run's requests elsewhere."""
        url = offer.url or ""
        if offer.has_full_details or not url:
            return offer
        if not url.startswith(f"{BASE_URL}/"):
            # Logged: a change of the feed's links would otherwise leave every project with its
            # summary alone, and the run without its real budget, with no word of why.
            logger.warning("codeur: %s is not on %s, its project page is not read", url, BASE_URL)
            return offer
        response = self._http.get(url)
        if response is None:  # the project was removed
            return offer
        detail = parse_project_page(response.text)
        description = detail.pop("description", None)
        if not description:
            return offer
        # The page shows the budget as the client set it: the feed turns a daily rate into a
        # bracket, so the page's budget replaces the feed's.
        update: dict[str, Any] = {"extra": {**offer.facts.extra, **detail}}
        if detail.get("budget"):
            update |= _budget_fields(detail["budget"])
        facts = offer.facts.model_copy(update=update)
        return offer.model_copy(
            update={"text": description, "facts": facts, "has_full_details": True}
        )

    def close(self) -> None:
        self._http.close()

    def _fetch_feed_page(self, page: int) -> list[RawItem]:
        params = {"page": page} if page > 1 else None
        response = self._http.get(f"{BASE_URL}{FEED_PATH}", params)
        if response is None:
            raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, "the project feed is missing")
        try:
            channel = ET.fromstring(response.text).find("channel")
        except ET.ParseError as exc:
            raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, "the feed is not XML") from exc
        if channel is None:
            raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, "the feed has no channel")
        projects = []
        for entry in channel.findall("item"):
            try:
                project = self._project_from_feed_entry(entry)
            except (ValueError, TypeError) as exc:
                raise SourceError(
                    SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable feed entry: {exc!r}"
                ) from exc
            if project is not None:
                projects.append(project)
        return projects

    def _project_from_feed_entry(self, entry: ET.Element) -> RawItem | None:
        """The project of one feed entry, or None for a project hidden from visitors."""
        description = entry.findtext("description") or ""
        if _HIDDEN_PROJECT in description:
            return None
        paragraphs = [html_to_text(str(p)) for p in BeautifulSoup(description, "html.parser")("p")]
        summary = _SUMMARY.match(paragraphs[0]) if paragraphs else None
        budget = summary.group("budget").strip() if summary else None
        categories = (
            [c.strip() for c in summary.group("categories").split(",") if c.strip()]
            if summary
            else []
        )
        # The feed's paragraphs: the budget line, the excerpt, then the "Voir ce projet" link; with
        # only two, the second is that link, not an excerpt.
        excerpt = paragraphs[1] if len(paragraphs) > 2 else ""
        lines = [
            f"Budget: {budget}" if budget else "",
            f"Categories: {', '.join(categories)}" if categories else "",
            excerpt,
        ]
        return RawItem(
            source=self.name,
            native_id=(entry.findtext("guid") or "").strip(),
            url=(entry.findtext("link") or "").strip() or None,
            published_at=parsedate_to_datetime(entry.findtext("pubDate") or ""),
            # The feed escapes titles twice ("&amp;amp;"): one unescape gives the real title.
            title=html.unescape(entry.findtext("title") or "").strip(),
            text="\n".join(line for line in lines if line),
            facts=_feed_entry_facts(budget, categories),
            has_full_details=False,  # the feed holds only the start of the description
        )


def _feed_entry_facts(budget: str | None, categories: list[str]) -> SourceFacts:
    """Codeur projects are freelance work in French, with a budget bracket or a daily rate."""
    facts = SourceFacts(contract_types=[ContractType.FREELANCE], skills=categories, language="fr")
    if budget is None:
        return facts
    return facts.model_copy(update={**_budget_fields(budget), "extra": {"budget": budget}})


def _budget_fields(budget: str) -> dict[str, float | None]:
    """The common-format fields of a budget: a daily rate ("200 à 500 €/jour") or a bracket."""
    if rate := _DAILY_RATE.search(budget):
        low, high = (euros(value) for value in rate.groups())
        return {
            "daily_rate_min": low,
            "daily_rate_max": high,
            "budget_min": None,
            "budget_max": None,
        }
    bounds: tuple[float | None, float | None] = (None, None)
    if under := _BUDGET_UNDER.search(budget):
        bounds = (None, euros(under.group(1)))
    elif bracket := _BUDGET_RANGE.search(budget):
        bounds = (euros(bracket.group(1)), euros(bracket.group(2)))
    elif over := _BUDGET_OVER.search(budget):
        bounds = (euros(over.group(1)), None)
    return {"budget_min": bounds[0], "budget_max": bounds[1]}


def parse_project_page(page_html: str) -> dict[str, Any]:
    """The description and details of a project page; keys absent from the page are omitted."""
    soup = BeautifulSoup(page_html, "html.parser")
    detail: dict[str, Any] = {}
    content = soup.select_one(".project-description .content")
    if content is not None:
        detail["description"] = html_to_markdown(str(content))
    # The title's block also holds the status ("Ouvert", "Fermé") and the number of quotes.
    header = soup.find("h1")
    block = header.parent if isinstance(header, Tag) else None
    header_text = block.get_text(" ", strip=True) if block is not None else ""
    for status in ("Ouvert", "Fermé"):
        if status in header_text:
            detail["status"] = "open" if status == "Ouvert" else "closed"
            break
    if quotes := _QUOTES.search(header_text):
        detail["quotes_received"] = int(quotes.group(1))
    for label, key in (("Profils recherchés", "wanted_profiles"), ("Budget indicatif", "budget")):
        value = _labelled_value(soup, label)
        if value:
            detail[key] = value
    page_text = soup.get_text("\n").replace("\xa0", " ")
    if average := _AVERAGE_QUOTE.search(page_text):
        detail["average_quote"] = average.group(1).strip()
    if delay := _ESTIMATED_DELAY.search(page_text):
        detail["estimated_delay"] = delay.group(1).strip()
    return detail


def _labelled_value(soup: BeautifulSoup, label: str) -> str | None:
    """The bold value following `label :` in the project's details block."""
    node = soup.find(string=lambda text: bool(text) and label in text)
    value = node.parent.find(class_="font-semibold") if node and node.parent else None
    if value is None:
        return None
    return " ".join(value.get_text(" ", strip=True).split()).replace(" ,", ",")


def offer_url_key(url: str) -> str | None:
    """The key shared by every URL variant of one Codeur project (see `SourceSpec.url_key`)."""
    match = _OFFER_URL.search(url)
    return f"site:codeur:{match.group(1)}" if match else None


register_source(
    SourceSpec(
        "codeur",
        CodeurOptions,
        CodeurSource,
        url_key=offer_url_key,
        display_name="Codeur.com",
        logo=LOGO_FOLDER / "codeur.png",
        description={
            "en": (
                "Small projects posted by French clients for freelancers: websites, automation, "
                "AI, mobile apps."
            ),
            "fr": (
                "Des petits projets publiés par des clients français pour les freelances : sites "
                "web, automatisation, IA, applis mobiles."
            ),
        },
        options_text={
            "max_pages": OptionText(
                label={"en": "Pages of the feed", "fr": "Pages du fil"},
                hint={
                    "en": "35 projects a page: 15 pages cover about three weeks.",
                    "fr": "35 projets par page : 15 pages couvrent environ trois semaines.",
                },
            ),
        },
    )
)
