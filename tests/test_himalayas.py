import copy
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from indijobhunter.domain.items import ContractType, RemotePolicy
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.base import SearchRequest, SearchScope, SourceError
from indijobhunter.sources.himalayas import (
    REQUEST_DELAY_SECONDS,
    RETRY_WAITS,
    HimalayasOptions,
    HimalayasSource,
    offer_url_key,
)

SEARCH = json.loads((Path(__file__).parent / "fixtures" / "himalayas_search.json").read_text())
EARLY = datetime(2000, 1, 1, tzinfo=UTC)
LATE_CLOCK = datetime(2030, 1, 1, tzinfo=UTC)


def make_source(handler, *, sleeps=None, clock=LATE_CLOCK, **options):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HimalayasSource(
        HimalayasOptions(**options),
        client=client,
        sleep=(sleeps if sleeps is not None else []).append,
        clock=lambda: clock,
    )


def fetch(source, *, since=EARLY, keywords=("LLM",), scope=None):
    request = SearchRequest(since=since, keywords=tuple(keywords), scope=scope or SearchScope())
    return source.fetch_offers(request)


def site(requests, pages=None, total=None):
    """A mocked API: `pages` maps a page number to its jobs (the fixture by default)."""

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if pages is None:
            return httpx.Response(200, json=SEARCH)
        page = int(request.url.params["page"])
        jobs = pages.get(page, [])
        count = total if total is not None else sum(len(p) for p in pages.values())
        return httpx.Response(200, json={"totalCount": count, "jobs": jobs})

    return handler


def job(n: int, pub_date: int) -> dict:
    copied = copy.deepcopy(SEARCH["jobs"][1])
    copied.update(
        guid=f"https://himalayas.app/companies/demo-studio/jobs/job-{n}", pubDate=pub_date
    )
    return copied


def test_searches_each_keyword_in_each_profile_country_with_the_contract_filter():
    requests: list[httpx.Request] = []
    scope = SearchScope(contract_types=(ContractType.FREELANCE,), countries=("FR", "150", "GB"))
    fetch(make_source(site(requests)), keywords=("LLM", " ", "RAG"), scope=scope)
    searched = [(r.url.params["q"], r.url.params["country"]) for r in requests]
    assert searched == [("LLM", "FR"), ("LLM", "GB"), ("RAG", "FR"), ("RAG", "GB")]  # no region
    for request in requests:
        assert request.url.host == "himalayas.app"
        assert request.url.params["employment_type"] == "Contractor"
        assert request.url.params["sort"] == "recent"
        assert request.url.params["page"] == "1"


def test_several_contract_types_are_one_comma_separated_value():
    requests: list[httpx.Request] = []
    scope = SearchScope(contract_types=(ContractType.FREELANCE, ContractType.PERMANENT))
    fetch(make_source(site(requests)), scope=scope)
    assert requests[0].url.params.get_list("employment_type") == ["Contractor,Full Time"]


def test_a_profile_without_a_country_searches_every_country():
    requests: list[httpx.Request] = []
    fetch(make_source(site(requests)), scope=SearchScope(countries=("150",)))
    assert len(requests) == 1
    assert "country" not in requests[0].url.params


def test_reads_every_page_and_keeps_the_jobs_updated_since_the_cursor():
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    pages = {1: [job(n, 1762000000 + n) for n in range(20)], 2: [job(99, 1700000000)]}
    since = datetime.fromtimestamp(1762000005, UTC)
    result = fetch(make_source(site(requests, pages), sleeps=sleeps), since=since)
    assert [r.url.params["page"] for r in requests] == ["1", "2"]
    assert sleeps == [REQUEST_DELAY_SECONDS]
    assert len(result.items) == 14  # jobs 6 to 19
    assert result.new_cursor == datetime.fromtimestamp(1762000019, UTC)
    assert not result.truncated


def test_the_page_cap_stops_a_search_without_truncating(caplog):
    pages = {n: [job(n * 100 + i, 1762000000) for i in range(20)] for n in range(1, 5)}
    requests: list[httpx.Request] = []
    with caplog.at_level(logging.INFO):
        result = fetch(make_source(site(requests, pages), max_pages_per_search=2))
    assert len(requests) == 2
    assert len(result.items) == 40
    assert not result.truncated
    assert "read 2 pages of 'LLM' in every country" in caplog.text


def test_a_job_found_in_several_countries_is_kept_once():
    scope = SearchScope(countries=("FR", "GB"))
    result = fetch(make_source(site([])), keywords=("LLM", "RAG"), scope=scope)
    assert len(result.items) == 3
    assert all(item.keywords == ["LLM", "RAG"] for item in result.items)


def test_the_cursor_never_passes_the_fetch_start():
    started = datetime.fromtimestamp(1762600000, UTC)
    assert fetch(make_source(site([]), clock=started)).new_cursor == started


def test_maps_a_contract_job_to_the_common_format():
    item = fetch(make_source(site([]))).items[0]
    assert item.native_id == "exemplo-labs/llm-engineer-contract"
    assert item.url == "https://himalayas.app/companies/exemplo-labs/jobs/llm-engineer-contract"
    assert item.title == "LLM Engineer (Contract)"
    assert item.published_at == datetime.fromtimestamp(1762700000, UTC)
    assert item.has_full_details
    assert "Design LLM agents with LangGraph" in item.text
    assert "- Python" in item.text
    facts = item.facts
    assert facts.company == "Exemplo Labs"
    assert facts.remote_policy is RemotePolicy.FULL_REMOTE
    assert facts.contract_types == [ContractType.FREELANCE]
    assert facts.daily_rate_min is None
    assert facts.extra == {
        "pay_label": "7000 - 8000 EUR monthly",
        "candidates_based_in": "Europe",
        "seniority": "Mid-level, Senior",
    }


def test_a_worldwide_job_and_an_hourly_pay():
    item = fetch(make_source(site([]))).items[1]
    assert item.facts.extra == {"pay_label": "40 USD hourly", "candidates_based_in": "anywhere"}


def test_europe_with_other_countries_keeps_them():
    europe = SEARCH["jobs"][0]["locationRestrictions"]
    listed = job(1, 1762000000) | {"locationRestrictions": [*europe, "United States", "Canada"]}
    item = fetch(make_source(site([], {1: [listed]}))).items[0]
    assert item.facts.extra["candidates_based_in"] == "Europe, Canada, United States"


def test_a_long_list_outside_europe_is_counted():
    names = [
        "Brazil",
        "Argentina",
        "Chile",
        "Peru",
        "Colombia",
        "Mexico",
        "Uruguay",
        "Paraguay",
        "Bolivia",
        "Ecuador",
        "Venezuela",
        "Panama",
        "Costa Rica",
    ]
    listed = job(1, 1762000000) | {"locationRestrictions": names}
    item = fetch(make_source(site([], {1: [listed]}))).items[0]
    assert item.facts.extra["candidates_based_in"] == "13 countries"


def test_a_profile_with_the_world_searches_every_country():
    requests: list[httpx.Request] = []
    fetch(make_source(site(requests)), scope=SearchScope(countries=("FR", "001")))
    assert len(requests) == 1
    assert "country" not in requests[0].url.params


def test_a_permanent_job_with_a_short_country_list_and_no_pay():
    item = fetch(make_source(site([]))).items[2]
    assert item.facts.contract_types == [ContractType.PERMANENT]
    assert item.facts.extra == {"candidates_based_in": "France, Spain", "seniority": "Senior"}


def test_an_unknown_employment_type_states_no_contract():
    listed = job(1, 1762000000) | {"employmentType": "Volunteer"}
    item = fetch(make_source(site([], {1: [listed]}))).items[0]
    assert item.facts.contract_types == []


@pytest.mark.parametrize("payload", [{"jobs": []}, {"totalCount": 1}, []])
def test_an_unexpected_answer_is_a_source_error(payload):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


def test_a_refused_parameter_is_a_source_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"ok": False, "errors": "Invalid country"})

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


def test_a_job_with_an_unexpected_address_is_a_source_error():
    listed = job(1, 1762000000) | {"guid": "https://example.test/job/1"}
    with pytest.raises(SourceError):
        fetch(make_source(site([], {1: [listed]})))


def test_a_job_with_an_absurd_publication_time_is_a_source_error():
    listed = job(1, 10**20)
    with pytest.raises(SourceError) as error:
        fetch(make_source(site([], {1: [listed]})))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


@pytest.mark.parametrize(
    "url",
    [
        "https://himalayas.app/companies/exemplo-labs/jobs/llm-engineer-contract",
        "https://himalayas.app/companies/Exemplo-Labs/jobs/llm-engineer-contract?utm_source=api",
    ],
)
def test_every_address_of_a_job_shares_one_key(url):
    assert offer_url_key(url) == "site:himalayas:exemplo-labs/llm-engineer-contract"


def test_another_address_is_not_a_himalayas_job():
    assert offer_url_key("https://himalayas.app/companies/exemplo-labs") is None


def refusing_after(answers: int):
    """A mocked API that answers `answers` requests with the fixture, then only HTTP 429."""
    served: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        served.append(request)
        return httpx.Response(429) if len(served) > answers else httpx.Response(200, json=SEARCH)

    return handler


def test_a_refusal_keeps_the_jobs_read_and_holds_the_cursor(caplog):
    sleeps: list[float] = []
    source = make_source(refusing_after(1), sleeps=sleeps)
    with caplog.at_level(logging.WARNING):
        result = fetch(source, keywords=("LLM", "RAG"))
    assert len(result.items) == 3  # the first search's jobs
    assert all(item.keywords == ["LLM"] for item in result.items)
    assert result.new_cursor is None
    assert result.truncated
    assert sleeps[-len(RETRY_WAITS) :] == list(RETRY_WAITS)  # waited out before giving up
    assert "search stopped, HTTP 429 after retries (1 pages read, 3 jobs kept)" in caplog.text


def unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("unreachable", request=request)


@pytest.mark.parametrize(
    "failure",
    [lambda request: httpx.Response(403), lambda request: httpx.Response(503), unreachable],
    ids=["forbidden", "down", "unreachable"],
)
def test_any_refusal_or_network_failure_keeps_the_jobs_read(failure):
    served: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        served.append(request)
        return httpx.Response(200, json=SEARCH) if len(served) == 1 else failure(request)

    result = fetch(make_source(handler), keywords=("LLM", "RAG"))
    assert len(result.items) == 3
    assert result.new_cursor is None
    assert result.truncated


def test_searches_that_found_only_older_jobs_still_count_as_read():
    served: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        served.append(request)
        return httpx.Response(200, json=SEARCH) if len(served) == 1 else httpx.Response(429)

    since = datetime(2029, 1, 1, tzinfo=UTC)  # after every job of the fixture
    result = fetch(make_source(handler), since=since, keywords=("LLM", "RAG"))
    assert result.items == []
    assert result.new_cursor is None
    assert result.truncated


def test_the_pages_read_of_a_refused_search_are_kept():
    pages = {1: [job(n, 1762000000) for n in range(20)], 2: [job(99, 1762000000)]}
    answer = site([], pages)
    served: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        served.append(request)
        return answer(request) if len(served) == 1 else httpx.Response(429)

    result = fetch(make_source(handler))
    assert len(result.items) == 20  # page 1 of the search, page 2 refused
    assert result.truncated


def test_a_refusal_before_any_job_is_a_source_error():
    with pytest.raises(SourceError) as error:
        fetch(make_source(refusing_after(0)))
    assert error.value.kind is SourceErrorKind.NETWORK


def test_a_refusal_waited_out_loses_nothing():
    served: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        served.append(request)
        return httpx.Response(429) if len(served) == 2 else httpx.Response(200, json=SEARCH)

    sleeps: list[float] = []
    result = fetch(make_source(handler, sleeps=sleeps), keywords=("LLM", "RAG"))
    assert RETRY_WAITS[0] in sleeps
    assert all(item.keywords == ["LLM", "RAG"] for item in result.items)
    assert result.new_cursor is not None
    assert not result.truncated


def test_a_changed_answer_after_jobs_were_read_still_fails_the_source():
    served: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        served.append(request)
        return httpx.Response(200, json=SEARCH if len(served) == 1 else {"jobs": []})

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler), keywords=("LLM", "RAG"))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT
