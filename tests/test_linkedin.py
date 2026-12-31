import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fakes import keyword_hits
from pydantic import ValidationError

from indijobhunter.domain.items import ContractType, OfferCandidate, RawItem, RemotePolicy
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources import SOURCE_REGISTRY
from indijobhunter.sources.base import SearchArea, SearchRequest, SearchScope, SourceError
from indijobhunter.sources.linkedin import (
    DETAIL_PATH,
    SEARCH_PAGE_PATH,
    SIGNED_IN_SEARCH_PATH,
    LinkedInOptions,
    LinkedInSession,
    LinkedInSource,
    SearchPlace,
    card_country,
    daily_rate_from_pay,
    parse_offer_cards,
    parse_offer_detail,
    parse_signed_in_cards,
    resolved_geo_id,
    search_places,
    search_query,
    searched_location,
    signed_in_search_url,
)

FIXTURES = Path(__file__).parent / "fixtures"
RESULTS_PAGE = (FIXTURES / "linkedin_search.html").read_text()
DETAIL = (FIXTURES / "linkedin_detail.html").read_text()
NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
FREELANCE_IN_FRANCE_AND_EUROPE = SearchScope(
    contract_types=(ContractType.FREELANCE,), countries=("FR", "150")
)
FRANCE = SearchScope(countries=("FR",))


def _card(job_id: int, title: str = "Data Engineer", company: str | None = None) -> str:
    subtitle = f'<h4 class="base-search-card__subtitle">{company}</h4>' if company else ""
    return (
        f'<div data-entity-urn="urn:li:jobPosting:{job_id}">'
        f'<h3 class="base-search-card__title">{title}</h3>{subtitle}</div>'
    )


def make_source(handler, *, sleeps=None, **options) -> LinkedInSource:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    sleeps = [] if sleeps is None else sleeps
    return LinkedInSource(
        LinkedInOptions(**options),
        client=client,
        sleep=sleeps.append,
        clock=lambda: NOW,
        uniform=lambda low, high: (low + high) / 2,
    )


def site(requests, *, results=RESULTS_PAGE, detail=DETAIL, detail_status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == SEARCH_PAGE_PATH:
            return httpx.Response(200, text=results)
        return httpx.Response(detail_status, text=detail)

    return handler


def search(*keywords: str, since=NOW - timedelta(hours=24), scope=FREELANCE_IN_FRANCE_AND_EUROPE):
    return SearchRequest(since=since, keywords=keywords, scope=scope)


def candidate(item: RawItem) -> OfferCandidate:
    fields = item.model_dump(exclude={"title"})
    return OfferCandidate(
        candidate_id=f"{item.source}:{item.native_id}", title=item.title or "", **fields
    )


# --- parsing ----------------------------------------------------------------------------------


def test_parse_offer_cards_reads_id_title_company_location_and_date() -> None:
    cards = parse_offer_cards(RESULTS_PAGE, NOW)
    assert [c.job_id for c in cards] == ["9000000001", "9000000002", "9000000003"]
    first = cards[0]
    assert first.title == "Automation Engineer (n8n) - Freelance"
    assert first.company == "Kelvane Systèmes"
    assert first.location == "Paris, Île-de-France, France"
    assert first.published_at == NOW - timedelta(hours=2)  # "2 hours ago" is precise
    assert cards[1].published_at == datetime(2026, 10, 20, tzinfo=UTC)  # "1 day ago": the day


def test_parse_offer_cards_skips_cards_without_id_or_title() -> None:
    html = '<div data-entity-urn="urn:li:jobPosting:12"></div>' + _card(13)
    assert [c.job_id for c in parse_offer_cards(html, NOW)] == ["13"]


def test_parse_offer_detail_reads_description_and_english_criteria() -> None:
    detail = parse_offer_detail(DETAIL)
    assert "Build n8n workflows connecting a CRM to an ERP." in detail["description"]
    assert detail["seniority_level"] == "Mid-Senior level"
    assert detail["employment_type_label"] == "Contract"
    assert detail["job_function"] == "Information Technology"
    assert detail["industries"] == "IT Services and IT Consulting"
    assert detail["pay"] == "€550.00/daily - €600.00/daily"


@pytest.mark.parametrize(
    ("pay", "rate"),
    [
        ("€550.00/daily - €600.00/daily", (550.0, 600.0)),
        ("€500.00/daily - €500.00/daily", (500.0, 500.0)),
        ("€400.00/yr - €500.00/yr", (None, None)),  # a daily rate filed per year: left to the text
        ("€70,000.00/yr - €100,000.00/yr", (None, None)),
        ("$60.00/hr - $80.00/hr", (None, None)),
        ("£600.00/daily - £700.00/daily", (None, None)),  # not euros
        ("€5,000.00/daily - €6,000.00/daily", (None, None)),  # not a plausible daily rate
        (None, (None, None)),
    ],
)
def test_daily_rate_from_pay_reads_only_euros_per_day(pay, rate) -> None:
    assert daily_rate_from_pay(pay) == rate


def test_searched_location_is_the_search_bar_value() -> None:
    page = '<input id="job-search-bar-location" name="location" value="United States">'
    assert searched_location(page) == "United States"
    assert searched_location(RESULTS_PAGE) is None


# --- fetch_offers -----------------------------------------------------------------------------


def test_fetch_offers_reads_one_results_page_per_keyword_and_location() -> None:
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    result = make_source(site(requests), sleeps=sleeps).fetch_offers(search("n8n"))

    assert [r.url.path for r in requests] == [SEARCH_PAGE_PATH, SEARCH_PAGE_PATH]  # no details
    assert [r.url.params["location"] for r in requests] == ["France", "Europe"]
    for sent in requests:
        assert sent.url.params["keywords"] == "n8n freelance"  # freelance only: steered
        assert sent.url.params["f_TPR"] == "r93600"  # 24 h since the cursor + 2 h margin
        assert "start" not in sent.url.params  # the page lists up to 60 offers at once
        assert sent.headers["User-Agent"].startswith("IndiJobHunter/")
        assert sent.headers["Accept-Language"].startswith("en-US")
    assert sleeps == [2.25]  # every request but the first is spaced

    items = {item.native_id: item for item in result.items}
    assert set(items) == {"9000000001", "9000000002", "9000000003"}
    first = items["9000000001"]
    assert first.source == "linkedin"
    assert first.url == "https://www.linkedin.com/jobs/view/9000000001"
    assert first.has_full_details is False
    assert first.text == "Company: Kelvane Systèmes\nLocation: Paris, Île-de-France, France"
    assert first.facts.company == "Kelvane Systèmes"
    assert first.facts.country == "FR"  # the last part of the card's location
    assert first.facts.contract_types == []  # LinkedIn shows guests no reliable contract type
    assert first.found_signed_in is False  # found on the public page
    assert keyword_hits(result) == {"n8n": 3}
    assert result.new_cursor == NOW
    assert result.truncated is False


def test_other_contract_types_search_without_steering_and_worldwide_without_countries() -> None:
    requests: list[httpx.Request] = []
    scope = SearchScope(contract_types=(ContractType.FREELANCE, ContractType.PERMANENT))
    make_source(site(requests)).fetch_offers(search("RAG", scope=scope))
    (sent,) = requests
    assert sent.url.params["keywords"] == "RAG"
    assert sent.url.params["location"] == "Worldwide"


def test_results_beyond_the_per_keyword_limit_are_dropped_in_linkedin_order() -> None:
    page = "".join(_card(n, title=f"Offer {n}") for n in range(100, 112))
    source = make_source(site([], results=page), max_results_per_keyword=5)
    result = source.fetch_offers(search("IA", scope=FRANCE))
    assert [item.native_id for item in result.items] == ["100", "101", "102", "103", "104"]


def test_search_window_is_bounded_and_an_older_cursor_is_a_truncated_collection() -> None:
    requests: list[httpx.Request] = []
    source = make_source(site(requests))
    too_old = source.fetch_offers(search("IA", since=NOW - timedelta(days=400)))
    recent = source.fetch_offers(search("IA", since=NOW - timedelta(minutes=5)))
    # A year at most, an hour at least, plus the two hours of LinkedIn's indexing delay.
    assert {r.url.params["f_TPR"] for r in requests} == {f"r{365 * 86400 + 7200}", "r10800"}
    assert too_old.truncated is True  # offers older than a year are left out
    assert recent.truncated is False


def test_a_location_linkedin_does_not_know_is_skipped() -> None:
    def handler(sent: httpx.Request) -> httpx.Response:
        searched = "france" if sent.url.params["location"] == "France" else "United States"
        bar = f'<input id="job-search-bar-location" name="location" value="{searched}">'
        return httpx.Response(200, text=bar + RESULTS_PAGE)

    scope = SearchScope(countries=("FR", "BL"))  # Saint Barthélemy: a name LinkedIn may not know
    result = make_source(handler).fetch_offers(search("IA", scope=scope))
    assert len(result.items) == 3  # France's offers (case ignored); none from the United States
    assert result.truncated is False


@pytest.mark.parametrize(
    ("countries", "locations"),
    [
        ((), ["Worldwide"]),
        (("FR", "BE"), ["France", "Belgium"]),
        (("FR", "001"), ["France", "Worldwide"]),
        # Every place, however many: a region's results are not its countries'.
        (
            ("FR", "150", "GB", "NL", "IE"),
            ["France", "Europe", "United Kingdom", "Netherlands", "Ireland"],
        ),
        (("FR", "FR"), ["France"]),
    ],
)
def test_the_countries_become_linkedin_locations(countries, locations) -> None:
    places = search_places(SearchScope(countries=countries))
    assert places == [SearchPlace(location) for location in locations]


BORDEAUX = 3031582
BORDEAUX_30_KM = SearchScope(
    countries=("FR",),
    work_modes=(RemotePolicy.HYBRID,),
    home_area=SearchArea(city_id=BORDEAUX, city="Bordeaux", country="FR", radius_km=30),
)
# What LinkedIn's results page says it searched, as it answers the source's English requests.
BORDEAUX_AS_LINKEDIN_NAMES_IT = "Bordeaux, Nouvelle-Aquitaine, France"


def _city(location: str, city_id: int, country: str) -> SearchPlace:
    return SearchPlace(location, miles=19, city_id=city_id, country=country)


def test_a_profile_without_full_remote_searches_its_home_city_in_miles() -> None:
    (place,) = search_places(BORDEAUX_30_KM)
    # 30 km is 18.6 miles, rounded up: never short of the area the filter keeps.
    assert place == SearchPlace(
        "Bordeaux, France",
        miles=19,
        city_id=BORDEAUX,
        country="FR",
        instead=SearchPlace("France"),
    )


@pytest.mark.parametrize(
    ("place", "searched", "found"),
    [
        (SearchPlace("France"), "france", True),
        (SearchPlace("France"), "United States", False),
        (_city("Bordeaux, France", BORDEAUX, "FR"), BORDEAUX_AS_LINKEDIN_NAMES_IT, True),
        (_city("Bordeaux, France", BORDEAUX, "FR"), "Greater Bordeaux Metropolitan Area", True),
        (_city("Bordeaux, France", BORDEAUX, "FR"), "United States", False),
        # Its other names, as the city table keeps them.
        (_city("Köln, Germany", 2886242, "DE"), "Cologne, North Rhine-Westphalia, Germany", True),
        (
            _city("'s-Hertogenbosch, Netherlands", 2747351, "NL"),
            "'s-Hertogenbosch, North Brabant, Netherlands",
            True,
        ),
        # A homonym in another country, or a longer name, is another city.
        (_city("Lille, Belgium", 2792360, "BE"), "Lille, Hauts-de-France, France", False),
        (
            _city("Saint-Ouen, France", 2977824, "FR"),
            "Saint-Ouen-l'Aumône, Île-de-France, France",
            False,
        ),
    ],
)
def test_a_place_is_searched_as_linkedin_names_it(place, searched, found) -> None:
    assert place.searched_as(searched) is found


def _linkedin_naming(requests: list[httpx.Request], searched: str):
    """LinkedIn's results page, naming every place it searched `searched`."""

    def handler(sent: httpx.Request) -> httpx.Response:
        requests.append(sent)
        bar = f'<input id="job-search-bar-location" value="{searched}">'
        geo = '<input name="geoId" value="104787182" type="hidden">'
        if sent.url.path == SIGNED_IN_SEARCH_PATH:
            return httpx.Response(403)  # the session refused: the guest search takes over
        return httpx.Response(200, text=bar + geo + RESULTS_PAGE)

    return handler


def test_a_guest_search_around_the_home_city_sends_its_distance() -> None:
    requests: list[httpx.Request] = []
    handler = _linkedin_naming(requests, BORDEAUX_AS_LINKEDIN_NAMES_IT)
    result = make_source(handler).fetch_offers(search("n8n", scope=BORDEAUX_30_KM))
    lookup, sent = requests  # the city checked once, then one search per keyword
    assert lookup.url.params["location"] == "Bordeaux, France"
    assert "keywords" not in lookup.url.params
    assert sent.url.params["location"] == "Bordeaux, France"
    assert sent.url.params["distance"] == "19"
    assert sent.url.params["keywords"] == "n8n freelance"
    assert len(result.items) == 3


def test_a_home_city_linkedin_does_not_find_has_its_country_searched(caplog) -> None:
    requests: list[httpx.Request] = []

    def handler(sent: httpx.Request) -> httpx.Response:
        requests.append(sent)
        searched = "France" if sent.url.params["location"] == "France" else "Bordeaux, WA, USA"
        return httpx.Response(
            200, text=f'<input id="job-search-bar-location" value="{searched}">' + RESULTS_PAGE
        )

    with caplog.at_level(logging.WARNING):
        result = make_source(handler).fetch_offers(search("n8n", scope=BORDEAUX_30_KM))
    _, sent = requests
    assert sent.url.params["location"] == "France"  # as before the home area was searched
    assert "distance" not in sent.url.params
    assert len(result.items) == 3
    assert "'France' is searched instead" in caplog.text


def test_a_signed_in_failure_around_the_home_city_hands_over_with_the_distance(caplog) -> None:
    requests: list[httpx.Request] = []
    source = signed_in_source(_linkedin_naming(requests, BORDEAUX_AS_LINKEDIN_NAMES_IT))
    with caplog.at_level(logging.WARNING):
        source.fetch_offers(search("n8n", scope=BORDEAUX_30_KM))
    lookup, signed_in, guest = requests
    assert "keywords" not in lookup.url.params
    assert "distance:List(19)" in signed_in.url.query.decode()
    assert (guest.url.params["location"], guest.url.params["distance"]) == (
        "Bordeaux, France",
        "19",
    )


def test_a_country_search_sends_no_distance() -> None:
    requests: list[httpx.Request] = []
    make_source(site(requests)).fetch_offers(search("n8n", scope=FRANCE))
    assert all("distance" not in sent.url.params for sent in requests)


@pytest.mark.parametrize(
    ("location", "country"),
    [("Paris, Île-de-France, France", "FR"), ("Czechia", "CZ"), ("Europe", None), (None, None)],
)
def test_a_card_gives_its_country(location, country) -> None:
    assert card_country(location) == country


def test_one_job_posted_for_several_cities_is_kept_once() -> None:
    page = (
        _card(1, "Agent Builder", "Kelvane Systèmes")
        + _card(2, "Agent Builder", "Kelvane Systèmes")
        + _card(3, "Agent Builder")
    )
    result = make_source(site([], results=page)).fetch_offers(search("IA", scope=FRANCE))
    assert [item.native_id for item in result.items] == ["1", "3"]  # 3 has another company
    assert keyword_hits(result) == {"IA": 2}


def test_no_keywords_means_no_request() -> None:
    requests: list[httpx.Request] = []
    result = make_source(site(requests)).fetch_offers(search("  "))
    assert requests == []
    assert result.items == []
    assert result.new_cursor is None


# --- refusals ---------------------------------------------------------------------------------


def test_refusal_is_retried_after_a_pause() -> None:
    requests: list[httpx.Request] = []
    sleeps: list[float] = []

    def handler(sent: httpx.Request) -> httpx.Response:
        requests.append(sent)
        return httpx.Response(429) if len(requests) == 1 else httpx.Response(200, text="")

    result = make_source(handler, sleeps=sleeps).fetch_offers(search("IA", scope=FRANCE))
    assert len(requests) == 2
    assert 15.0 in sleeps
    assert result.items == []
    assert result.new_cursor == NOW


def test_persistent_refusal_before_any_offer_fails_the_source() -> None:
    def handler(sent: httpx.Request) -> httpx.Response:
        return httpx.Response(999)

    with pytest.raises(SourceError) as exc_info:
        make_source(handler).fetch_offers(search("IA"))
    assert exc_info.value.kind == SourceErrorKind.NETWORK


def test_a_redirect_to_sign_in_counts_as_a_refusal() -> None:
    def handler(sent: httpx.Request) -> httpx.Response:
        return httpx.Response(303, headers={"location": "https://www.linkedin.com/authwall?x=1"})

    with pytest.raises(SourceError):
        make_source(handler).fetch_offers(search("IA"))


def test_refusal_after_some_offers_keeps_them_and_holds_the_cursor() -> None:
    def handler(sent: httpx.Request) -> httpx.Response:
        if sent.url.params["location"] == "France":
            return httpx.Response(200, text=RESULTS_PAGE)
        return httpx.Response(429)

    result = make_source(handler).fetch_offers(search("IA"))
    assert len(result.items) == 3
    assert result.new_cursor is None  # the next run reads the window again
    assert result.truncated is True


def test_a_refused_keyword_leaves_the_next_ones_searched() -> None:
    """LinkedIn refuses guest searches at random: a keyword refused through its retries is one
    keyword lost, not the collection."""

    def handler(sent: httpx.Request) -> httpx.Response:
        if sent.url.params.get("keywords", "").startswith("IA"):
            return httpx.Response(429)
        return httpx.Response(200, text=RESULTS_PAGE)

    result = make_source(handler).fetch_offers(search("IA", "LLM", scope=FRANCE))
    assert keyword_hits(result) == {"LLM": 3}
    assert result.new_cursor is None  # the next run reads the window again
    assert result.truncated is True


# --- fetch_offer_details ----------------------------------------------------------------------


def _listed_offer(
    requests: list[httpx.Request], **options
) -> tuple[LinkedInSource, OfferCandidate]:
    source = make_source(site(requests), **options)
    item = source.fetch_offers(search("IA", scope=FRANCE)).items[0]
    requests.clear()
    return source, candidate(item)


def test_fetch_offer_details_completes_the_offer_from_its_detail_page() -> None:
    requests: list[httpx.Request] = []
    source, offer = _listed_offer(requests)
    completed = source.fetch_offer_details(offer)
    assert [r.url.path for r in requests] == [DETAIL_PATH.format(job_id="9000000001")]
    assert completed.has_full_details is True
    assert "Build n8n workflows" in completed.text
    assert completed.facts.company == "Kelvane Systèmes"  # the card's facts are kept
    assert completed.facts.extra["employment_type_label"] == "Contract"
    assert completed.facts.contract_types == []  # the label is not a reliable contract type
    assert (completed.facts.daily_rate_min, completed.facts.daily_rate_max) == (550.0, 600.0)
    assert "pay" not in completed.facts.extra and "pay_label" not in completed.facts.extra


def test_a_pay_range_that_is_no_daily_rate_is_a_label_for_the_extraction() -> None:
    detail = DETAIL.replace("€550.00/daily - €600.00/daily", "€70,000.00/yr - €100,000.00/yr")
    source = make_source(site([], detail=detail))
    offer = candidate(source.fetch_offers(search("IA", scope=FRANCE)).items[0])
    completed = source.fetch_offer_details(offer)
    assert completed.facts.daily_rate_max is None
    assert completed.facts.extra["pay_label"] == "€70,000.00/yr - €100,000.00/yr"


def test_a_complete_offer_is_returned_without_a_request() -> None:
    requests: list[httpx.Request] = []
    source, offer = _listed_offer(requests)
    complete = offer.model_copy(update={"has_full_details": True})
    assert source.fetch_offer_details(complete) is complete
    assert requests == []


def test_a_missing_detail_page_leaves_the_offer_unchanged() -> None:
    source = make_source(site([], detail_status=404))
    offer = candidate(source.fetch_offers(search("IA", scope=FRANCE)).items[0])
    assert source.fetch_offer_details(offer) == offer


def test_the_detail_budget_leaves_the_next_offers_with_their_summary() -> None:
    requests: list[httpx.Request] = []
    source, offer = _listed_offer(requests, max_detail_requests=1)
    assert source.fetch_offer_details(offer).has_full_details is True
    other = offer.model_copy(update={"native_id": "9000000003"})
    assert source.fetch_offer_details(other) == other
    assert len(requests) == 1
    source.fetch_offers(search("IA", scope=FRANCE))  # a new run resets the budget
    assert source.fetch_offer_details(other).has_full_details is True


def test_after_a_refused_detail_page_no_other_is_requested(caplog) -> None:
    requests: list[httpx.Request] = []

    def refusing_after_the_listing(sent: httpx.Request) -> httpx.Response:
        requests.append(sent)
        return httpx.Response(200, text=RESULTS_PAGE) if len(requests) == 1 else httpx.Response(429)

    source = make_source(refusing_after_the_listing)
    offer = candidate(source.fetch_offers(search("IA", scope=FRANCE)).items[0])
    assert len(requests) == 1  # the listing, answered
    with caplog.at_level(logging.WARNING):
        assert source.fetch_offer_details(offer) == offer
    assert requests[-1].url.path == DETAIL_PATH.format(job_id=offer.native_id)
    assert "detail pages refused (HTTP 429 after retries)" in caplog.text  # what stopped them
    sent_until_refusal = len(requests)
    assert source.fetch_offer_details(offer) == offer
    assert len(requests) == sent_until_refusal


def test_with_a_proxy_a_detail_page_refused_three_times_goes_through_it(monkeypatch) -> None:
    """From a server, LinkedIn rate-limits the address after a few pages: with `HTTP_PROXY`, a
    page refused after 15 then 60 seconds of waiting goes through the proxy, as every source's
    does, and so do the next ones."""
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.test:8080")
    direct: list[httpx.Request] = []
    proxied: list[httpx.Request] = []
    sleeps: list[float] = []
    source = make_source(site(direct, detail_status=429), sleeps=sleeps)
    offer = candidate(source.fetch_offers(search("IA", scope=FRANCE)).items[0])
    real_client = httpx.Client

    def client_through_the_proxy(**options: object) -> httpx.Client:
        assert options["proxy"] == "http://proxy.test:8080"
        return real_client(transport=httpx.MockTransport(site(proxied)))

    monkeypatch.setattr(httpx, "Client", client_through_the_proxy)
    assert source.fetch_offer_details(offer).has_full_details is True
    other = offer.model_copy(update={"native_id": "9000000003"})
    assert source.fetch_offer_details(other).has_full_details is True
    detail = DETAIL_PATH.format(job_id=offer.native_id)
    assert [r.url.path for r in direct][-3:] == [detail] * 3  # refused three times
    assert [r.url.path for r in proxied] == [detail, DETAIL_PATH.format(job_id="9000000003")]
    assert {15.0, 60.0} <= set(sleeps)  # the two waits, before the proxy


# --- signed-in search -------------------------------------------------------------------------

SIGNED_IN_ANSWER = json.loads((FIXTURES / "linkedin_signed_in_search.json").read_text())
SESSION = LinkedInSession(
    li_at="AQEDsyntheticLiAt0123456789", jsessionid="ajax:1234567890123456789"
)
FULL_REMOTE_IN_FRANCE_AND_EUROPE = SearchScope(
    contract_types=(ContractType.FREELANCE,),
    countries=("FR", "150"),
    work_modes=(RemotePolicy.FULL_REMOTE,),
)
GEO_IDS = {"France": "105015875", "Europe": "100506914"}


def signed_in_source(
    handler, *, sleeps=None, session=SESSION, shuffle=None, **options
) -> LinkedInSource:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LinkedInSource(
        LinkedInOptions(**options),
        client=client,
        sleep=([] if sleeps is None else sleeps).append,
        clock=lambda: NOW,
        uniform=lambda low, high: (low + high) / 2,
        session=session,
        shuffle=shuffle or (lambda keywords: None),
    )


def signed_in_site(requests, *, signed_in=None):
    """LinkedIn with its public results page (which resolves a place name to its id) and the
    signed-in search answering `signed_in` (the synthetic job cards by default)."""

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == SIGNED_IN_SEARCH_PATH:
            return signed_in or httpx.Response(200, json=SIGNED_IN_ANSWER)
        if request.url.path == SEARCH_PAGE_PATH and "keywords" not in request.url.params:
            place = request.url.params["location"]
            bar = f'<input id="job-search-bar-location" name="location" value="{place}">'
            geo = f'<input name="geoId" value="{GEO_IDS.get(place, "103644278")}" type="hidden">'
            return httpx.Response(200, text=bar + geo)
        return httpx.Response(200, text=RESULTS_PAGE)

    return handler


def test_parse_signed_in_cards_reads_title_company_place_work_mode_and_date() -> None:
    cards = parse_signed_in_cards(SIGNED_IN_ANSWER, NOW)
    # In LinkedIn's order; a card missing from `included` (4) or without a title (5) is skipped.
    assert [card.job_id for card in cards] == ["9100000001", "9100000002", "9100000003"]
    remote, hybrid, unstated = cards
    assert (remote.title, remote.company) == ("Agent Builder - Freelance", "Kelvane Systèmes")
    assert (remote.location, remote.remote_policy) == ("France", RemotePolicy.FULL_REMOTE)
    assert remote.published_at == datetime(2026, 10, 21, 8, 0, tzinfo=UTC)  # LISTED_DATE
    assert hybrid.title == "Data Engineer"
    assert hybrid.location == "Paris, Île-de-France, France"
    assert hybrid.remote_policy == RemotePolicy.HYBRID
    assert unstated.location == "Lyon, Auvergne-Rhône-Alpes, France"
    assert unstated.remote_policy is None  # no mode after the place
    assert unstated.published_at == NOW  # no posting time on the card


@pytest.mark.parametrize("answer", [{"status": 403}, [], {"data": {"elements": None}}])
def test_an_answer_without_job_cards_is_a_source_error(answer) -> None:
    with pytest.raises(SourceError) as exc_info:
        parse_signed_in_cards(answer, NOW)
    assert exc_info.value.kind == SourceErrorKind.UNEXPECTED_FORMAT


def test_a_signed_in_search_around_the_home_city_sends_its_id_and_distance() -> None:
    requests: list[httpx.Request] = []
    names = {"Bordeaux, France": BORDEAUX_AS_LINKEDIN_NAMES_IT}

    def handler(sent: httpx.Request) -> httpx.Response:
        requests.append(sent)
        if sent.url.path == SIGNED_IN_SEARCH_PATH:
            return httpx.Response(200, json=SIGNED_IN_ANSWER)
        searched = names.get(sent.url.params["location"], sent.url.params["location"])
        bar = f'<input id="job-search-bar-location" value="{searched}">'
        return httpx.Response(
            200, text=bar + '<input name="geoId" value="104787182" type="hidden">'
        )

    signed_in_source(handler).fetch_offers(search("n8n", scope=BORDEAUX_30_KM))
    lookup, signed_in = requests  # one lookup gives the check and the id
    assert lookup.url.params["location"] == "Bordeaux, France"
    assert "distance" not in lookup.url.params
    query = signed_in.url.query.decode()
    assert "locationUnion:(geoId:104787182)" in query  # the id the public page gave
    assert "selectedFilters:(distance:List(19),timePostedRange:List(r93600))" in query


def test_signed_in_search_url_keeps_the_query_structure_and_encodes_the_values() -> None:
    url = signed_in_search_url("IA générative, (RAG)", "105015875", timedelta(hours=26), 30)
    assert url.startswith("https://www.linkedin.com/voyager/api/voyagerJobsDashJobCards?")
    assert "&count=30&q=jobSearch&query=(origin:JOB_SEARCH_PAGE_QUERY_EXPANSION," in url
    assert url.endswith("spellCorrectionEnabled:true)&start=0")
    # A space is "+" (with "%20" LinkedIn reads no keyword); the query's own signs are encoded.
    assert "keywords:IA+g%C3%A9n%C3%A9rative%2C+%28RAG%29," in url
    assert "locationUnion:(geoId:105015875)" in url
    # LinkedIn reads no work-mode filter any more, signed in or not: the query's words steer it.
    assert "selectedFilters:(timePostedRange:List(r93600))" in url
    assert "workplaceType" not in url


FREELANCE = (ContractType.FREELANCE,)
REMOTE = (RemotePolicy.FULL_REMOTE,)


@pytest.mark.parametrize(
    ("contract_types", "work_modes", "query"),
    [
        (FREELANCE, REMOTE, "RAG freelance remote"),
        (FREELANCE, (RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID), "RAG freelance"),
        (FREELANCE, (), "RAG freelance"),
        ((ContractType.FREELANCE, ContractType.PERMANENT), REMOTE, "RAG remote"),
        ((ContractType.PERMANENT,), (RemotePolicy.HYBRID,), "RAG"),
    ],
)
def test_the_query_carries_the_profile_terms_linkedin_reads_as_words(
    contract_types, work_modes, query
) -> None:
    scope = SearchScope(contract_types=contract_types, work_modes=work_modes)
    assert search_query("RAG", scope) == query


def test_resolved_geo_id_is_the_results_page_hidden_field() -> None:
    assert resolved_geo_id('<input name="geoId" value="101165590" type="hidden">') == "101165590"
    assert resolved_geo_id('<input name="geoId" value="" type="hidden">') is None
    assert resolved_geo_id("<html></html>") is None


def test_fetch_offers_searches_signed_in_with_the_guest_query() -> None:
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    source = signed_in_source(signed_in_site(requests), sleeps=sleeps)
    result = source.fetch_offers(search("n8n", scope=FULL_REMOTE_IN_FRANCE_AND_EUROPE))

    lookups = [r for r in requests if r.url.path == SEARCH_PAGE_PATH]
    signed_in = [r for r in requests if r.url.path != SEARCH_PAGE_PATH]
    # One public results page per place gives its id, without the session.
    assert [r.url.params["location"] for r in lookups] == ["France", "Europe"]
    assert all("keywords" not in r.url.params for r in lookups)
    for sent in lookups:
        assert sent.url.path == SEARCH_PAGE_PATH
        assert "cookie" not in sent.headers
        assert sent.headers["User-Agent"].startswith("IndiJobHunter/")
    assert [r.url.path for r in signed_in] == [SIGNED_IN_SEARCH_PATH] * 2  # no detail page
    for sent, geo_id in zip(signed_in, GEO_IDS.values(), strict=True):
        query = sent.url.query.decode()
        assert "keywords:n8n+freelance+remote," in query  # freelance and full remote only
        assert f"locationUnion:(geoId:{geo_id})" in query
        assert "workplaceType" not in query  # a filter LinkedIn no longer reads
        assert "timePostedRange:List(r93600)" in query  # 24 h since the cursor + 2 h margin
        assert sent.headers["cookie"] == f'li_at={SESSION.li_at}; JSESSIONID="{SESSION.jsessionid}"'
        assert sent.headers["csrf-token"] == SESSION.jsessionid
        assert sent.headers["User-Agent"].startswith("Mozilla/5.0")  # a browser, not the project
        assert sent.headers["Accept"] == "application/vnd.linkedin.normalized+json+2.1"
    assert sleeps == [2.25, 14.0]  # the guest lookups 1.5-3 s apart, the searches 8-20 s apart

    items = {item.native_id: item for item in result.items}
    assert set(items) == {"9100000001", "9100000002", "9100000003"}
    remote = items["9100000001"]
    assert remote.facts.remote_policy == RemotePolicy.FULL_REMOTE  # a key fact, from the card
    assert (remote.facts.locality, remote.facts.country) == ("France", "FR")
    assert remote.published_at == datetime(2026, 10, 21, 8, 0, tzinfo=UTC)
    assert items["9100000002"].facts.remote_policy == RemotePolicy.HYBRID
    assert items["9100000003"].facts.remote_policy is None
    assert all(item.found_signed_in for item in result.items)  # kept with the stored offer
    assert keyword_hits(result) == {"n8n": 3}
    assert result.new_cursor == NOW
    assert result.truncated is False


def test_without_a_session_the_search_is_a_guest_one_with_the_same_query() -> None:
    requests: list[httpx.Request] = []
    scope = SearchScope(countries=("FR",), work_modes=(RemotePolicy.FULL_REMOTE,))
    source = signed_in_source(signed_in_site(requests), session=None)
    result = source.fetch_offers(search("n8n", scope=scope))
    assert [r.url.path for r in requests] == [SEARCH_PAGE_PATH]
    assert requests[0].url.params["keywords"] == "n8n freelance remote"
    assert "cookie" not in requests[0].headers
    assert all(item.facts.remote_policy is None for item in result.items)


@pytest.mark.parametrize(
    "work_modes",
    [
        (RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID, RemotePolicy.ONSITE),  # every mode
        (),  # no preference stated
    ],
)
def test_with_a_session_the_search_is_signed_in_whatever_the_work_modes(
    work_modes,
) -> None:
    requests: list[httpx.Request] = []
    scope = SearchScope(countries=("FR",), work_modes=work_modes)
    source = signed_in_source(signed_in_site(requests))
    result = source.fetch_offers(search("n8n", scope=scope))
    signed_in = [r for r in requests if r.url.path == SIGNED_IN_SEARCH_PATH]
    assert len(signed_in) == 1
    assert "keywords:n8n+freelance," in signed_in[0].url.query.decode()  # no "remote"
    # The cards state each offer's work mode, a key fact whatever the profile accepts.
    assert {item.facts.remote_policy for item in result.items} == {
        RemotePolicy.FULL_REMOTE,
        RemotePolicy.HYBRID,
        None,
    }


@pytest.mark.parametrize(
    ("refusal", "advice"),
    [
        (
            httpx.Response(302, headers={"location": "https://www.linkedin.com/checkpoint/x"}),
            "renew the session in LINKEDIN_LI_AT and LINKEDIN_JSESSIONID",
        ),
        (httpx.Response(401), "renew the session"),
        (httpx.Response(429), "renew the session"),
        (httpx.Response(999), "renew the session"),
        (httpx.Response(200, text="<html>Sign in</html>"), "the source needs updating"),
        (httpx.Response(200, json={"status": 400}), "the source needs updating"),
    ],
)
def test_a_refused_signed_in_search_hands_over_to_the_guest_search(refusal, advice, caplog) -> None:
    requests: list[httpx.Request] = []
    source = signed_in_source(signed_in_site(requests, signed_in=refusal))
    with caplog.at_level(logging.WARNING, logger="indijobhunter.sources.linkedin"):
        result = source.fetch_offers(search("IA", scope=FULL_REMOTE_IN_FRANCE_AND_EUROPE))

    signed_in = [r for r in requests if r.url.path == SIGNED_IN_SEARCH_PATH]
    guest = [r for r in requests if "keywords" in r.url.params]
    assert len(signed_in) == 1  # never retried, never asked again in this collection
    assert [r.url.params["location"] for r in guest] == ["France", "Europe"]
    assert all("cookie" not in r.headers for r in guest)  # the session stays signed in
    assert {item.native_id for item in result.items} == {"9000000001", "9000000002", "9000000003"}
    assert result.truncated is False
    assert "the guest search takes over" in caplog.text
    assert advice in caplog.text  # what the user should do
    assert SESSION.li_at not in caplog.text and SESSION.jsessionid not in caplog.text


@pytest.mark.parametrize("status", [401, 403, 429, 999])
def test_a_refused_signed_in_search_never_goes_through_the_proxy(monkeypatch, status: int) -> None:
    """The account's pace is its protection, and an ended session no address's fault: a refused
    signed-in search hands over to the guest search, never to the proxy's address with the
    session, whether the refusal is one the guest client sends to the proxy (429, 999) or a
    block every other client does (401, 403)."""
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.test:8080")
    requests: list[httpx.Request] = []
    source = signed_in_source(signed_in_site(requests, signed_in=httpx.Response(status)))
    built: list[dict] = []
    real_client = httpx.Client

    def spy(**options: object) -> httpx.Client:
        built.append(dict(options))
        return real_client(**options)

    monkeypatch.setattr(httpx, "Client", spy)
    result = source.fetch_offers(search("IA", scope=FULL_REMOTE_IN_FRANCE_AND_EUROPE))
    assert result.items  # the guest search took over
    assert not [options for options in built if options.get("proxy")]


def test_a_failure_after_signed_in_pages_keeps_them_and_searches_the_rest_as_a_guest() -> None:
    requests: list[httpx.Request] = []
    site_handler = signed_in_site(requests)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SIGNED_IN_SEARCH_PATH and "100506914" in request.url.query.decode():
            requests.append(request)
            return httpx.Response(401)  # the session ends before the search of Europe
        return site_handler(request)

    result = signed_in_source(handler).fetch_offers(
        search("IA", scope=FULL_REMOTE_IN_FRANCE_AND_EUROPE)
    )
    guest_requests = [r for r in requests if "keywords" in r.url.params]
    guest = [r.url.params["location"] for r in guest_requests]
    assert guest == ["Europe"]  # France was searched signed in, and is not searched again
    assert all("cookie" not in r.headers for r in guest_requests)
    signed_in_ids = {"9100000001", "9100000002", "9100000003"}
    guest_ids = {"9000000001", "9000000002", "9000000003"}
    assert {item.native_id for item in result.items} == signed_in_ids | guest_ids
    found_signed_in = {item.native_id for item in result.items if item.found_signed_in}
    assert found_signed_in == signed_in_ids  # the guest search's cards are marked public


def test_a_job_the_public_page_lists_too_is_public() -> None:
    # The session ends before the search of Europe, whose guest page lists a job already found
    # signed in (9100000001) and another post of a signed-in job (same title and company).
    page = _card(9100000001, "Agent Builder - Freelance", "Kelvane Systèmes") + _card(
        9000000009, "Data Engineer", "Orvanne Data"
    )
    requests: list[httpx.Request] = []
    site_handler = signed_in_site(requests)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SIGNED_IN_SEARCH_PATH and "100506914" in request.url.query.decode():
            return httpx.Response(401)
        if "keywords" in request.url.params:
            return httpx.Response(200, text=page)
        return site_handler(request)

    result = signed_in_source(handler).fetch_offers(
        search("IA", scope=FULL_REMOTE_IN_FRANCE_AND_EUROPE)
    )
    marks = {item.native_id: item.found_signed_in for item in result.items}
    assert marks == {"9100000001": False, "9100000002": False, "9100000003": True}


def test_a_place_without_an_id_is_searched_as_a_guest(caplog) -> None:
    requests: list[httpx.Request] = []
    site_handler = signed_in_site(requests)

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if params.get("location") == "Europe" and "keywords" not in params:
            requests.append(request)  # a results page whose markup changed: no geoId field
            return httpx.Response(200, text='<input id="job-search-bar-location" value="Europe">')
        return site_handler(request)

    with caplog.at_level(logging.WARNING, logger="indijobhunter.sources.linkedin"):
        signed_in_source(handler).fetch_offers(search("IA", scope=FULL_REMOTE_IN_FRANCE_AND_EUROPE))
    signed_in = [r.url.query.decode() for r in requests if r.url.path == SIGNED_IN_SEARCH_PATH]
    guest = [r.url.params["location"] for r in requests if "keywords" in r.url.params]
    assert len(signed_in) == 1 and "geoId:105015875" in signed_in[0]
    assert guest == ["Europe"]
    assert "no id for 'Europe'" in caplog.text


@pytest.mark.parametrize(
    "answer",
    [
        {"data": {"elements": ["x"]}},
        {"data": {"elements": [{"jobCardUnion": "x"}]}},
        {"data": {"elements": [{"jobCardUnion": {"*jobPostingCard": 7}}]}, "included": 5},
    ],
)
def test_an_odd_answer_gives_no_card_rather_than_an_error(answer) -> None:
    assert parse_signed_in_cards(answer, NOW) == []


def test_an_implausible_posting_time_is_now() -> None:
    answer = json.loads(json.dumps(SIGNED_IN_ANSWER))
    answer["included"][0]["footerItems"] = [{"type": "LISTED_DATE", "timeAt": 10**20}]
    assert parse_signed_in_cards(answer, NOW)[0].published_at == NOW


def test_the_signed_in_searches_come_in_a_new_order_each_collection() -> None:
    requests: list[httpx.Request] = []
    source = signed_in_source(signed_in_site(requests), shuffle=lambda searches: searches.reverse())
    result = source.fetch_offers(search("RAG", "n8n", scope=FULL_REMOTE_IN_FRANCE_AND_EUROPE))
    searched = [r.url.query.decode() for r in requests if r.url.path == SIGNED_IN_SEARCH_PATH]
    expected = [
        ("n8n", "100506914"),
        ("n8n", "105015875"),
        ("RAG", "100506914"),
        ("RAG", "105015875"),
    ]
    assert len(searched) == len(expected)
    for query, (keyword, geo_id) in zip(searched, expected, strict=True):
        assert f"keywords:{keyword}+" in query and f"geoId:{geo_id}" in query
    assert result.items[0].keywords == ["RAG", "n8n"]  # the profile's order is kept


def signed_in_page(first_id: int, count: int) -> dict:
    """A signed-in results page of `count` distinct remote jobs, their ids from `first_id`."""
    urns = [f"urn:li:fsd_jobPostingCard:({first_id + n},JOBS_SEARCH)" for n in range(count)]
    return {
        "data": {"elements": [{"jobCardUnion": {"*jobPostingCard": urn}} for urn in urns]},
        "included": [
            {
                "entityUrn": urn,
                "jobPostingTitle": f"Agent Builder {first_id + n}",
                "primaryDescription": {"text": "Kelvane Systèmes"},
                "secondaryDescription": {"text": "France (Remote)"},
            }
            for n, urn in enumerate(urns)
        ],
    }


def test_the_signed_in_search_reads_one_page_of_the_per_keyword_limit() -> None:
    requests: list[httpx.Request] = []
    page = httpx.Response(200, json=signed_in_page(9200000000, 7))
    source = signed_in_source(signed_in_site(requests, signed_in=page), max_results_per_keyword=5)
    result = source.fetch_offers(search("RAG", scope=SearchScope(countries=("FR",))))
    searched = [r.url.params for r in requests if r.url.path == SIGNED_IN_SEARCH_PATH]
    assert [(p["count"], p["start"]) for p in searched] == [("5", "0")]  # its first page only
    assert len(result.items) == 5  # more cards than asked are dropped, in LinkedIn's order


def test_a_place_linkedin_does_not_know_is_not_searched_signed_in() -> None:
    requests: list[httpx.Request] = []
    site_handler = signed_in_site(requests)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("location") == "Saint Barthélemy":
            requests.append(request)
            bar = '<input id="job-search-bar-location" name="location" value="United States">'
            return httpx.Response(200, text=bar + '<input name="geoId" value="103644278">')
        return site_handler(request)

    scope = SearchScope(countries=("FR", "BL"))
    signed_in_source(handler).fetch_offers(search("IA", scope=scope))
    searched = [r.url.query.decode() for r in requests if r.url.path == SIGNED_IN_SEARCH_PATH]
    assert len(searched) == 1
    assert "geoId:105015875" in searched[0]  # France only


@pytest.mark.parametrize("pasted", ["“AQEDsecret”", "AQED secret", "AQEDsec\nret", "AQED;secret"])
def test_a_session_pasted_wrong_is_refused_without_showing_it(pasted, caplog) -> None:
    environ = {"LINKEDIN_LI_AT": pasted, "LINKEDIN_JSESSIONID": "ajax:42"}
    with caplog.at_level(logging.WARNING, logger="indijobhunter.sources.linkedin"):
        assert LinkedInSession.from_environment(environ) is None
    assert "LINKEDIN_LI_AT is no cookie value" in caplog.text
    assert "secret" not in caplog.text


def test_the_session_comes_from_the_environment_and_is_never_shown() -> None:
    environ = {"LINKEDIN_LI_AT": ' "AQEDsecret" ', "LINKEDIN_JSESSIONID": '"ajax:42"'}
    session = LinkedInSession.from_environment(environ)
    assert session == LinkedInSession(li_at="AQEDsecret", jsessionid="ajax:42")
    assert "AQEDsecret" not in repr(session) and "ajax:42" not in repr(session)
    assert LinkedInSession.from_environment({"LINKEDIN_LI_AT": "AQEDsecret"}) is None


def test_the_registered_source_takes_its_session_from_the_environment(monkeypatch) -> None:
    factory = SOURCE_REGISTRY["linkedin"].factory
    monkeypatch.delenv("LINKEDIN_LI_AT", raising=False)
    monkeypatch.delenv("LINKEDIN_JSESSIONID", raising=False)
    assert factory(LinkedInOptions())._signed_in_http is None
    monkeypatch.setenv("LINKEDIN_LI_AT", "AQEDsecret")
    monkeypatch.setenv("LINKEDIN_JSESSIONID", "ajax:42")
    assert factory(LinkedInOptions())._signed_in_http is not None


# --- options and registration -----------------------------------------------------------------


def test_options_and_registration() -> None:
    with pytest.raises(ValidationError):
        LinkedInOptions(max_results_per_keyword=61)  # one results page lists at most 60
    assert SOURCE_REGISTRY["linkedin"].options_model is LinkedInOptions
    assert LinkedInSource(LinkedInOptions()).supports_keywords is True
