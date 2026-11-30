from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fakes import keyword_hits

from indijobhunter.domain.items import ContractType, OfferCandidate
from indijobhunter.sources import SOURCE_REGISTRY
from indijobhunter.sources.base import SearchRequest, SourceError
from indijobhunter.sources.codeur import (
    CodeurOptions,
    CodeurSource,
    offer_url_key,
    parse_project_page,
)

FIXTURES = Path(__file__).parent / "fixtures"
FEED = (FIXTURES / "codeur_feed.rss").read_text()
PROJECT_PAGE = (FIXTURES / "codeur_project.html").read_text()
EMPTY_FEED = FEED.split("<item>")[0] + "</channel></rss>"
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


def _site(pages: dict[int, str], requests: list[httpx.Request] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        if request.url.path.endswith(".rss"):
            page = int(request.url.params.get("page", "1"))
            return httpx.Response(200, text=pages.get(page, EMPTY_FEED))
        return httpx.Response(200, text=PROJECT_PAGE)

    return handler


def make_source(handler, **options) -> CodeurSource:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return CodeurSource(CodeurOptions(**options), client=client, sleep=lambda _: None)


def _search(*keywords: str, since: datetime = LONG_AGO) -> SearchRequest:
    return SearchRequest(since=since, keywords=keywords)


def test_every_visible_project_is_kept_whatever_the_keywords() -> None:
    result = make_source(_site({1: FEED})).fetch_offers(_search("n8n", "LLM"))
    assert [item.native_id for item in result.items] == ["900003", "900001", "899999"]
    assert keyword_hits(result) == {}  # no keyword is credited for a project
    # The run neither sends it keywords nor counts what each keyword found there.
    assert CodeurSource.supports_keywords is False


def test_a_project_hidden_from_visitors_is_skipped() -> None:
    result = make_source(_site({1: FEED})).fetch_offers(_search())
    assert "900002" not in [item.native_id for item in result.items]


def test_feed_entries_become_summaries_in_the_common_format() -> None:
    project, rated, _ = make_source(_site({1: FEED})).fetch_offers(_search()).items
    assert project.title == "Agent IA & automatisation n8n pour une PME"  # unescaped twice
    assert (
        project.url
        == "https://www.codeur.com/projects/900003-agent-ia-automatisation-n8n-pour-une-pme"
    )
    assert project.published_at == datetime(2026, 10, 21, 15, 30, tzinfo=UTC)
    assert project.has_full_details is False
    assert "Budget: 1 000 € à 10 000 €" in project.text
    assert "relier notre CRM" in project.text
    assert project.facts.contract_types == [ContractType.FREELANCE]
    assert project.facts.skills == ["API", "No code", "ChatGPT"]
    assert project.facts.language == "fr"
    assert project.facts.extra == {"budget": "1 000 € à 10 000 €"}
    assert (project.facts.budget_min, project.facts.budget_max) == (1000.0, 10000.0)
    # A budget per day is a daily rate.
    assert (rated.facts.daily_rate_min, rated.facts.daily_rate_max) == (300.0, 450.0)


def test_collection_stops_at_the_first_page_not_newer_than_the_cursor() -> None:
    requests: list[httpx.Request] = []
    older_page = FEED.split("<item>")[0] + "<item>" + FEED.split("<item>")[-1]  # 20 October only
    since = datetime(2026, 10, 21, 7, 0, tzinfo=UTC)
    source = make_source(_site({1: FEED, 2: older_page}, requests))
    result = source.fetch_offers(_search(since=since))
    assert [item.native_id for item in result.items] == ["900003", "900001"]
    assert len(requests) == 2  # page 1 still had newer projects, page 2 had none
    assert result.new_cursor == datetime(2026, 10, 21, 15, 30, tzinfo=UTC)
    assert result.truncated is False


def test_reaching_max_pages_before_the_cursor_is_a_truncation() -> None:
    result = make_source(_site({1: FEED, 2: FEED}), max_pages=2).fetch_offers(_search())
    assert result.truncated is True


def test_a_feed_that_is_not_xml_is_a_source_error() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>maintenance")

    with pytest.raises(SourceError):
        make_source(broken).fetch_offers(_search())


def test_the_project_page_completes_the_offer() -> None:
    source = make_source(_site({1: FEED}))
    offer = OfferCandidate.from_raw_item(source.fetch_offers(_search()).items[0])
    completed = source.fetch_offer_details(offer)
    assert completed.has_full_details is True
    assert completed.text.startswith("Nous sommes une PME de services")
    assert "un agent IA qui qualifie les demandes entrantes" in completed.text
    assert completed.facts.extra == {
        "budget": "1 000 € à 10 000 €",
        "status": "open",
        "quotes_received": 12,
        "wanted_profiles": "Développeur IA freelance, Développeur no code freelance",
        "average_quote": "2 400 €",
        "estimated_delay": "15 jours",
    }


def test_a_removed_project_keeps_its_summary() -> None:
    def gone(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(200, text=FEED)
            if request.url.path.endswith(".rss")
            else (httpx.Response(404))
        )

    source = make_source(gone)
    offer = OfferCandidate.from_raw_item(source.fetch_offers(_search()).items[0])
    assert source.fetch_offer_details(offer) == offer


def test_a_project_page_elsewhere_than_on_the_site_is_never_read() -> None:
    requests: list[httpx.Request] = []

    def site(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=FEED)

    source = make_source(site)
    offer = OfferCandidate.from_raw_item(source.fetch_offers(_search()).items[0])
    read = len(requests)
    for elsewhere in (
        "http://db:5432/",
        "https://www.codeur.com.example/projects/1",
        "http://www.codeur.com/projects/1",
    ):
        assert (
            source.fetch_offer_details(offer.model_copy(update={"url": elsewhere})).url == elsewhere
        )
    assert len(requests) == read


def test_a_project_page_left_unread_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    source = make_source(_site({1: FEED}))
    offer = OfferCandidate.from_raw_item(source.fetch_offers(_search()).items[0])
    source.fetch_offer_details(offer.model_copy(update={"url": "https://codeur.com/projects/1"}))
    assert "https://codeur.com/projects/1 is not on https://www.codeur.com" in caplog.text


def test_a_page_without_description_gives_no_description() -> None:
    assert "description" not in parse_project_page("<html><h1>Projet</h1></html>")


def test_url_key_and_registration() -> None:
    assert offer_url_key("https://www.codeur.com/projects/900003-agent-ia?utm=x") == (
        "site:codeur:900003"
    )
    assert offer_url_key("https://www.codeur.com/projects") is None
    assert SOURCE_REGISTRY["codeur"].options_model is CodeurOptions


@pytest.mark.parametrize(
    ("label", "bounds"),
    [
        ("Moins de 500 €", (None, 500.0)),
        ("500 € à 1 000 €", (500.0, 1000.0)),
        ("10 000 € et plus", (10000.0, None)),
        ("Demande de devis", (None, None)),
    ],
)
def test_budget_brackets_become_budget_bounds(label: str, bounds: tuple) -> None:
    feed = FEED.replace("Budget : 1 000 € à 10 000 €", f"Budget : {label}")
    project = make_source(_site({1: feed})).fetch_offers(_search()).items[0]
    assert (project.facts.budget_min, project.facts.budget_max) == bounds
    assert project.facts.daily_rate_min is None


def test_a_daily_rate_on_the_project_page_replaces_the_feed_bracket() -> None:
    page = PROJECT_PAGE.replace(
        "1&nbsp;000 € à 10&nbsp;000 €</span></span>", "200 à 500 €/jour</span></span>"
    )

    def site(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".rss"):
            return httpx.Response(200, text=FEED)
        return httpx.Response(200, text=page)

    source = make_source(site)
    offer = OfferCandidate.from_raw_item(source.fetch_offers(_search()).items[0])
    assert offer.facts.budget_max == 10000.0  # the feed's bracket
    completed = source.fetch_offer_details(offer)
    facts = completed.facts
    assert (facts.daily_rate_min, facts.daily_rate_max) == (200.0, 500.0)
    assert (facts.budget_min, facts.budget_max) == (None, None)
    assert facts.extra["budget"] == "200 à 500 €/jour"


def test_a_feed_with_nothing_new_leaves_the_cursor_where_it_was() -> None:
    later = datetime(2030, 1, 1, tzinfo=UTC)
    result = make_source(_site({1: FEED, 2: EMPTY_FEED})).fetch_offers(_search(since=later))
    assert result.items == []
    assert result.new_cursor is None
