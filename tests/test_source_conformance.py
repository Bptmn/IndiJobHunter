"""Conformance kit: what every registered source must do, whatever its site.

Every source has two functions: `fetch_offers` (its result pages) and `fetch_offer_details` (one
offer's detail page, a no-op for sources whose offers are complete as listed, but for a source
that reads more of every offer). Adding a source
means adding its module and one `Case` below (how to build it against a mocked site, and the
`SourceFacts` fields it fills there); the tests then check it like every other source. A
registered source without a case fails `test_every_registered_source_has_a_case`.
"""

import contextlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from curl_cffi import requests as curl_requests
from svg_bounds import drawing_inside_view_box

from indijobhunter.config.settings import default_settings
from indijobhunter.domain.items import OfferCandidate, RawItem, SourceFacts
from indijobhunter.sources import SOURCE_REGISTRY, FetchResult, SearchRequest, Source, SourceError
from indijobhunter.sources.base import number_options
from indijobhunter.sources.codeur import CodeurOptions, CodeurSource
from indijobhunter.sources.collective import CollectiveOptions, CollectiveSource
from indijobhunter.sources.free_work import FreeWorkOptions, FreeWorkSource
from indijobhunter.sources.freelancermap import FreelancermapOptions, FreelancermapSource
from indijobhunter.sources.himalayas import HimalayasOptions, HimalayasSource
from indijobhunter.sources.linkedin import (
    JSESSIONID_ENV,
    LI_AT_ENV,
    SEARCH_PAGE_PATH,
    LinkedInOptions,
    LinkedInSource,
)
from indijobhunter.sources.upwork import DETAILS_ALIAS, TOKEN_URL, UpworkOptions, UpworkSource
from indijobhunter.sources.welcome_to_the_jungle import (
    WelcomeToTheJungleOptions,
    WelcomeToTheJungleSource,
)

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
REQUEST = SearchRequest(
    since=datetime(2000, 1, 1, tzinfo=UTC),
    keywords=("IA", "LLM"),
)
Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class Case:
    build: Callable[[Handler], Source]  # the source, reading a mocked site, never sleeping
    site: Handler  # a working mocked site
    # The `SourceFacts` fields the source fills from that site, its listing and detail pages
    # together, `extra`'s keys as "extra.<key>": a rework of the source that stops filling one
    # fails `test_the_source_fills_the_facts_its_case_declares` until its case says why.
    facts: frozenset[str]


def _client(handler: Handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _free_work_site(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads((FIXTURES / "free_work_page.json").read_text()))


def _linkedin_site(request: httpx.Request) -> httpx.Response:
    page = (
        "linkedin_search.html" if request.url.path == SEARCH_PAGE_PATH else "linkedin_detail.html"
    )
    return httpx.Response(200, text=(FIXTURES / page).read_text())


def _codeur_site(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith(".rss"):
        feed = (FIXTURES / "codeur_feed.rss").read_text()
        if "page" in request.url.params:  # one page of projects, then an empty feed
            feed = feed.split("<item>")[0] + "</channel></rss>"
        return httpx.Response(200, text=feed)
    return httpx.Response(200, text=(FIXTURES / "codeur_project.html").read_text())


def _collective_site(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads((FIXTURES / "collective_search.json").read_text()))


def _freelancermap_site(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text=(FIXTURES / "freelancermap_search.html").read_text())


def _himalayas_site(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads((FIXTURES / "himalayas_search.json").read_text()))


def _upwork_site(request: httpx.Request) -> httpx.Response:
    if str(request.url) == TOKEN_URL:  # the address that answers the visitor token
        return httpx.Response(200, json={"accessToken": "synthetic-token", "expiresIn": 86400})
    answer = (
        "upwork_job_details.json"  # a job's own query, its client's places for candidates
        if request.url.params.get("alias") == DETAILS_ALIAS
        else "upwork_search.json"
    )
    return httpx.Response(200, json=json.loads((FIXTURES / answer).read_text()))


def _welcome_to_the_jungle_site(request: httpx.Request) -> httpx.Response:
    page = (
        "welcome_to_the_jungle_search.json"
        if request.url.path.endswith("/public/jobs")
        else "welcome_to_the_jungle_job.json"
    )
    return httpx.Response(200, json=json.loads((FIXTURES / page).read_text()))


CASES: dict[str, Case] = {
    "free_work": Case(
        build=lambda handler: FreeWorkSource(
            FreeWorkOptions(), client=_client(handler), sleep=lambda _: None
        ),
        site=_free_work_site,
        facts=frozenset(
            {
                "application_questions",
                "apply_url",
                "company",
                "contract_types",
                "country",
                "daily_rate_max",
                "daily_rate_min",
                "duration",
                "language",
                "locality",
                "remote_policy",
                "skills",
                "extra.duration_period",
                "extra.duration_value",
                "extra.starts_at",
            }
        ),
    ),
    "linkedin": Case(
        build=lambda handler: LinkedInSource(
            LinkedInOptions(), client=_client(handler), sleep=lambda _: None
        ),
        site=_linkedin_site,
        facts=frozenset(
            {
                "company",
                "country",
                "daily_rate_max",
                "daily_rate_min",
                "locality",
                "extra.employment_type_label",
                "extra.industries",
                "extra.job_function",
                "extra.seniority_level",
            }
        ),
    ),
    "codeur": Case(
        build=lambda handler: CodeurSource(
            CodeurOptions(), client=_client(handler), sleep=lambda _: None
        ),
        site=_codeur_site,
        facts=frozenset(
            {
                "budget_max",
                "budget_min",
                "contract_types",
                "daily_rate_max",
                "daily_rate_min",
                "language",
                "skills",
                "extra.average_quote",
                "extra.budget",
                "extra.estimated_delay",
                "extra.quotes_received",
                "extra.status",
                "extra.wanted_profiles",
            }
        ),
    ),
    "collective": Case(
        build=lambda handler: CollectiveSource(
            CollectiveOptions(), client=_client(handler), sleep=lambda _: None
        ),
        site=_collective_site,
        facts=frozenset(
            {
                "company",
                "contract_types",
                "daily_rate_max",
                "daily_rate_min",
                "language",
                "locality",
                "remote_policy",
                "skills",
                "extra.expires_at",
            }
        ),
    ),
    "freelancermap": Case(
        build=lambda handler: FreelancermapSource(
            FreelancermapOptions(), client=_client(handler), sleep=lambda _: None
        ),
        site=_freelancermap_site,
        facts=frozenset(
            {
                "company",
                "contract_types",
                "country",
                "duration",
                "locality",
                "remote_policy",
                "skills",
                "extra.duration_months",
                "extra.employment_type_label",
                "extra.start",
            }
        ),
    ),
    "himalayas": Case(
        build=lambda handler: HimalayasSource(
            HimalayasOptions(), client=_client(handler), sleep=lambda _: None
        ),
        site=_himalayas_site,
        facts=frozenset(
            {
                "company",
                "contract_types",
                "remote_policy",
                "extra.candidates_based_in",
                "extra.pay_label",
                "extra.seniority",
            }
        ),
    ),
    "welcome_to_the_jungle": Case(
        build=lambda handler: WelcomeToTheJungleSource(
            WelcomeToTheJungleOptions(), client=_client(handler), sleep=lambda _: None
        ),
        site=_welcome_to_the_jungle_site,
        facts=frozenset(
            {
                "apply_url",
                "company",
                "contract_types",
                "country",
                "daily_rate_max",
                "daily_rate_min",
                "duration",
                "language",
                "locality",
                "remote_policy",
                "skills",
                "extra.contract_duration_min",
                "extra.experience_years",
                "extra.pay_label",
                "extra.start_date",
            }
        ),
    ),
    "upwork": Case(
        # The site's own client (curl_cffi) takes the mocked httpx client here: both answer a
        # request the same way.
        build=lambda handler: UpworkSource(
            UpworkOptions(), site=_client(handler), sleep=lambda _: None
        ),
        site=_upwork_site,
        facts=frozenset(
            {
                "budget_max",
                "budget_min",
                "contract_types",
                "currency",
                "duration",
                "duration_text",
                "hourly_rate_max",
                "hourly_rate_min",
                "remote_policy",
                "remote_regions",
                "skills",
                "workload",
                "extra.pay_label",
                "extra.seniority",
            }
        ),
    ),
}
SOURCES = sorted(SOURCE_REGISTRY)


def _down(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


def _unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("unreachable", request=request)


# A site that changed its answer: a page or JSON of a shape the source does not know.
def _other_page(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="<html><body>Not the page the source reads</body></html>")


def _other_object(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"unexpected": None})


def _other_list(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[None])


CHANGED_SITES = [_other_page, _other_object, _other_list]
CHANGED_IDS = ["page", "object", "list"]


def test_every_registered_source_has_a_case() -> None:
    assert set(CASES) == set(SOURCE_REGISTRY)


def test_the_default_settings_configure_every_source() -> None:
    assert set(default_settings().sources) == set(SOURCE_REGISTRY)


@pytest.mark.parametrize("name", SOURCES)
def test_every_option_is_a_bounded_number_the_interface_names(name: str) -> None:
    # A click on the Sources page sets them: each sizes a run between its two bounds.
    spec = SOURCE_REGISTRY[name]
    options = number_options(spec.options_model)  # raises for one without both bounds
    assert set(spec.options_text) == {option.name for option in options}
    for option in options:
        assert option.minimum <= option.default <= option.maximum, option
        text = spec.options_text[option.name]
        assert 0 < len(text.label) <= 50, text.label
        assert 0 < len(text.hint) <= 160, text.hint


@pytest.mark.parametrize("name", SOURCES)
def test_the_source_says_how_the_interface_shows_it(name: str) -> None:
    # The interface knows no source: each one brings its name, logo and description.
    spec = SOURCE_REGISTRY[name]
    assert spec.display_name
    assert spec.logo is not None
    # A short sentence for the user choosing their sources.
    assert 0 < len(spec.description) <= 160, spec.description
    for logo in [spec.logo, *([spec.logo_on_dark] if spec.logo_on_dark else [])]:
        assert logo.is_file(), logo
        assert logo.suffix in {".svg", ".png"}
        assert logo.stat().st_size < 20_000  # sent with every list of the sources
        if logo.suffix == ".svg":  # a drawing past its viewBox is cut in the interface
            assert drawing_inside_view_box(logo.read_text("utf-8")), logo


@pytest.mark.parametrize("name", SOURCES)
def test_default_options_build_the_source_without_touching_the_network(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("a factory must not touch the network")

    monkeypatch.setattr(httpx.Client, "send", no_network)
    spec = SOURCE_REGISTRY[name]
    source = spec.factory(spec.options_model())
    assert source.name == name


# The clients a source may open: the shared client's (httpx), and a site's own (curl_cffi, for
# the source that imitates a browser).
CLIENT_CLASSES: tuple[type, ...] = (httpx.Client, curl_requests.Session)


def _track_clients(monkeypatch: pytest.MonkeyPatch) -> tuple[list[object], list[object]]:
    """The clients opened from now on, and those closed, each time `close` is called on one."""
    opened: list[object] = []
    closed: list[object] = []

    def track(client_class: type) -> None:
        init, close = client_class.__init__, client_class.close

        def open_and_record(client: object, *args: object, **kwargs: object) -> None:
            init(client, *args, **kwargs)
            opened.append(client)

        def record_and_close(client: object) -> None:
            closed.append(client)
            close(client)

        monkeypatch.setattr(client_class, "__init__", open_and_record)
        monkeypatch.setattr(client_class, "close", record_and_close)

    for client_class in CLIENT_CLASSES:
        track(client_class)
    return opened, closed


def _ids(clients: list[object]) -> set[int]:
    return {id(client) for client in clients}


@pytest.mark.parametrize("name", SOURCES)
def test_closing_the_source_closes_every_client_it_opened(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The run closes the sources it built when it ends: the API builds new ones for every run, so
    # a client left open would hold its connections for the life of the process.
    opened, closed = _track_clients(monkeypatch)
    spec = SOURCE_REGISTRY[name]
    source = spec.factory(spec.options_model())
    assert opened, "a source reads its site through a client of its own"
    assert closed == []
    source.close()
    assert _ids(closed) == _ids(opened)


def test_linkedin_closes_its_signed_in_client_too(monkeypatch: pytest.MonkeyPatch) -> None:
    # A session signs in through a second client, kept apart from the guest one.
    monkeypatch.setenv(LI_AT_ENV, "AQEDsyntheticLiAt0123456789")
    monkeypatch.setenv(JSESSIONID_ENV, "ajax:1234567890123456789")
    opened, closed = _track_clients(monkeypatch)
    source = SOURCE_REGISTRY["linkedin"].factory(LinkedInOptions())
    assert len(opened) == 2
    source.close()
    assert _ids(closed) == _ids(opened)


@pytest.mark.parametrize("name", SOURCES)
def test_fetch_returns_items_in_the_common_format(name: str) -> None:
    result = CASES[name].build(CASES[name].site).fetch_offers(REQUEST)
    assert isinstance(result, FetchResult)
    assert result.items, "the mocked site has offers: the source must return them"
    ids = [item.native_id for item in result.items]
    assert len(ids) == len(set(ids)), "one item per offer"
    for item in result.items:
        assert item.source == name
        assert item.published_at.tzinfo is not None
        assert isinstance(item.facts, SourceFacts)
        assert item.title
        assert set(item.keywords) <= set(REQUEST.keywords), "only the keywords searched"


def _filled_facts(facts: SourceFacts) -> set[str]:
    """The fields a source filled, `extra`'s keys as "extra.<key>"."""
    filled = {name for name in facts.model_dump(exclude_defaults=True) if name != "extra"}
    return filled | {f"extra.{key}" for key in facts.extra}


@pytest.mark.parametrize("name", SOURCES)
def test_the_source_fills_the_facts_its_case_declares(name: str) -> None:
    # A source that changes how it reads its site (a new route, another API) keeps every fact the
    # old reading gave, or its case says which one goes: equality, so a fact added is declared too.
    source = CASES[name].build(CASES[name].site)
    filled: set[str] = set()
    for item in source.fetch_offers(REQUEST).items:
        filled |= _filled_facts(item.facts)
        filled |= _filled_facts(source.fetch_offer_details(_candidate(item)).facts)
    assert filled == CASES[name].facts


@pytest.mark.parametrize("name", SOURCES)
def test_the_source_recognises_the_urls_of_its_own_offers(name: str) -> None:
    url_key = SOURCE_REGISTRY[name].url_key
    if url_key is None:
        pytest.skip("this source declares no URL rule")
    items = CASES[name].build(CASES[name].site).fetch_offers(REQUEST).items
    # An aggregator also lists offers at another site's address: only its own ones count here.
    keys = [key for item in items if item.url and (key := url_key(item.url))]
    assert keys, "the offers on the source's own site map to a key"
    assert len(set(keys)) == len(keys)
    assert url_key("https://example.test/somewhere/else") is None


@pytest.mark.parametrize("name", SOURCES)
@pytest.mark.parametrize("site", [_down, _unreachable], ids=["down", "unreachable"])
def test_a_failing_site_raises_only_a_source_error(name: str, site: Handler) -> None:
    source = CASES[name].build(site)
    try:
        result = source.fetch_offers(REQUEST)
    except SourceError:
        return
    assert result.items == [] or result.new_cursor is None  # partial results hold the cursor


@pytest.mark.parametrize("name", SOURCES)
@pytest.mark.parametrize("site", CHANGED_SITES, ids=CHANGED_IDS)
def test_a_changed_answer_raises_only_a_source_error(name: str, site: Handler) -> None:
    # Never a KeyError, a TypeError or a StopIteration: the run reports a changed site.
    source = CASES[name].build(site)
    try:
        result = source.fetch_offers(REQUEST)
    except SourceError:
        return
    # Offers read from a foreign answer would be garbage: none, or the cursor holds.
    assert result.items == [] or result.new_cursor is None


def _candidate(item: RawItem) -> OfferCandidate:
    fields = item.model_dump(exclude={"title"})
    return OfferCandidate(
        candidate_id=f"{item.source}:{item.native_id}", title=item.title or "", **fields
    )


@pytest.mark.parametrize("name", SOURCES)
def test_fetch_offer_details_completes_an_offer_or_returns_it_unchanged(name: str) -> None:
    source = CASES[name].build(CASES[name].site)
    for item in source.fetch_offers(REQUEST).items:
        offer = _candidate(item)
        completed = source.fetch_offer_details(offer)
        assert (completed.candidate_id, completed.source, completed.url) == (
            offer.candidate_id,
            offer.source,
            offer.url,
        )
        if offer.has_full_details and not source.reads_details_of_every_offer:
            assert completed == offer, "a complete offer is returned as it is"
        elif offer.has_full_details:
            # A source that reads more of every offer adds facts to one listed in full.
            assert (completed.text, completed.has_full_details) == (offer.text, True)
        else:
            assert completed.has_full_details, "the detail page of a listed offer completes it"
            assert len(completed.text) >= len(offer.text)


@pytest.mark.parametrize("name", SOURCES)
@pytest.mark.parametrize(
    "site",
    [_down, _unreachable, *CHANGED_SITES],
    ids=["down", "unreachable", *(f"changed-{label}" for label in CHANGED_IDS)],
)
def test_a_failing_detail_page_never_stops_the_offer(name: str, site: Handler) -> None:
    listed = CASES[name].build(CASES[name].site).fetch_offers(REQUEST).items
    offer = _candidate(listed[0]).model_copy(update={"has_full_details": False})
    source = CASES[name].build(site)
    with contextlib.suppress(SourceError):
        assert source.fetch_offer_details(offer).candidate_id == offer.candidate_id
