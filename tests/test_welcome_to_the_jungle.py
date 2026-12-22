import copy
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from indijobhunter.domain.items import ContractType, MissionDuration, OfferCandidate, RemotePolicy
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.base import SearchRequest, SearchScope, SourceError
from indijobhunter.sources.welcome_to_the_jungle import (
    WelcomeToTheJungleOptions,
    WelcomeToTheJungleSource,
    offer_url_key,
)

FIXTURES = Path(__file__).parent / "fixtures"
SEARCH = json.loads((FIXTURES / "welcome_to_the_jungle_search.json").read_text())
JOB = json.loads((FIXTURES / "welcome_to_the_jungle_job.json").read_text())
EARLY = datetime(2000, 1, 1, tzinfo=UTC)
LATE_CLOCK = datetime(2030, 1, 1, tzinfo=UTC)


def make_source(handler, *, sleeps=None, clock=LATE_CLOCK, **options):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return WelcomeToTheJungleSource(
        WelcomeToTheJungleOptions(**options),
        client=client,
        sleep=(sleeps if sleeps is not None else []).append,
        clock=lambda: clock,
    )


def fetch(source, *, since=EARLY, keywords=("IA",), scope=None):
    request = SearchRequest(since=since, keywords=tuple(keywords), scope=scope or SearchScope())
    return source.fetch_offers(request)


def search_site(requests, pages=None, detail=JOB):
    """A mocked API: `pages` maps a page number to its jobs (one page of the fixture by default);
    every job's detail is `detail`."""

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if not request.url.path.endswith("/public/jobs"):
            return httpx.Response(200, json=detail)
        if pages is None:
            return httpx.Response(200, json=SEARCH)
        page = int(request.url.params["page"])
        payload = {
            "data": pages.get(page, []),
            "metadata": {"total": 0, "page": page, "per_page": 10, "page_count": len(pages)},
        }
        return httpx.Response(200, json=payload)

    return handler


def job(reference_end: str, published_at: str, slug: str) -> dict:
    copied = copy.deepcopy(SEARCH["data"][0])
    copied.update(
        reference=f"0a1b2c3d-0000-4000-8000-{reference_end:0>12}",
        published_at=published_at,
        slug=slug,
    )
    return copied


def test_searches_each_keyword_with_the_contract_filter():
    requests: list[httpx.Request] = []
    scope = SearchScope(contract_types=(ContractType.FREELANCE,))
    fetch(make_source(search_site(requests)), keywords=("IA", " ", "LLM"), scope=scope)
    searches = [r for r in requests if r.url.path.endswith("/public/jobs")]
    assert [r.url.params["job_title"] for r in searches] == ["IA", "LLM"]
    for request in searches:
        assert request.url.host == "api.welcometothejungle.com"
        assert request.url.params.get_list("contract_type[]") == ["freelance"]
        assert request.url.params["page"] == "1"


def test_the_profile_contract_types_become_the_api_values():
    requests: list[httpx.Request] = []
    scope = SearchScope(contract_types=(ContractType.FREELANCE, ContractType.PERMANENT))
    fetch(make_source(search_site(requests)), scope=scope)
    assert requests[0].url.params.get_list("contract_type[]") == ["freelance", "full_time"]


def test_reads_every_page_since_results_are_ranked_by_relevance():
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    pages = {
        1: [job("1", "2026-11-01T10:00:00Z", "a")],
        2: [job("2", "2026-11-08T10:00:00Z", "b")],
        3: [job("3", "2026-10-01T10:00:00Z", "c")],
    }
    since = datetime(2026, 10, 15, tzinfo=UTC)
    result = fetch(make_source(search_site(requests, pages), sleeps=sleeps), since=since)
    assert [r.url.params["page"] for r in requests] == ["1", "2", "3"]
    assert sleeps == [1.0, 1.0]
    assert [item.native_id for item in result.items] == ["atelier-fictif/a", "atelier-fictif/b"]
    assert result.new_cursor == datetime(2026, 11, 8, 10, tzinfo=UTC)
    assert not result.truncated


def test_the_page_cap_keeps_the_most_relevant_jobs_without_truncating(caplog):
    # Every run reads each search by relevance whatever the cursor: the cap leaves out the least
    # relevant jobs, not a part of the window, so the collection is complete.
    pages = {n: [job(str(n), "2026-11-01T10:00:00Z", f"s{n}")] for n in range(1, 6)}
    requests: list[httpx.Request] = []
    with caplog.at_level(logging.INFO):
        result = fetch(make_source(search_site(requests, pages), max_pages_per_keyword=2))
    assert len(requests) == 2
    assert [item.native_id for item in result.items] == ["atelier-fictif/s1", "atelier-fictif/s2"]
    assert not result.truncated
    assert "read 2 of 5 pages for keyword 'IA'" in caplog.text


def test_a_search_as_long_as_the_cap_is_read_whole(caplog):
    pages = {n: [job(str(n), "2026-11-01T10:00:00Z", f"s{n}")] for n in range(1, 3)}
    requests: list[httpx.Request] = []
    with caplog.at_level(logging.INFO):
        fetch(make_source(search_site(requests, pages), max_pages_per_keyword=2))
    assert len(requests) == 2
    assert "pages for keyword" not in caplog.text


def test_merges_a_job_found_by_several_keywords():
    result = fetch(make_source(search_site([])), keywords=("IA", "LLM"))
    assert len(result.items) == 3
    assert all(item.keywords == ["IA", "LLM"] for item in result.items)


def test_the_cursor_never_passes_the_fetch_start():
    started = datetime(2026, 11, 7, tzinfo=UTC)
    result = fetch(make_source(search_site([]), clock=started))
    assert result.new_cursor == started


def test_nothing_new_gives_no_cursor():
    result = fetch(make_source(search_site([])), since=LATE_CLOCK)
    assert result.items == []
    assert result.new_cursor is None


def test_maps_a_listed_job_to_the_common_format():
    item = fetch(make_source(search_site([]))).items[0]
    assert item.native_id == "atelier-fictif/ingenieur-ia-freelance_lyon"
    assert (
        item.url
        == "https://www.welcometothejungle.com/fr/jobs/0a1b2c3d-0000-4000-8000-000000000001"
    )
    assert item.title == "Ingénieur IA - Freelance"
    assert item.published_at == datetime(2026, 11, 9, 9, 15, tzinfo=UTC)
    assert not item.has_full_details
    assert "Company: Atelier Fictif" in item.text
    assert "Location: Lyon, FR" in item.text
    facts = item.facts
    assert facts.company == "Atelier Fictif"
    assert (facts.locality, facts.country) == ("Lyon", "FR")
    assert facts.remote_policy is RemotePolicy.FULL_REMOTE
    assert facts.contract_types == [ContractType.FREELANCE]
    assert (facts.daily_rate_min, facts.daily_rate_max) == (500.0, 600.0)
    assert facts.extra == {"experience_years": "3 - 4"}


def test_a_yearly_pay_is_a_label_and_partial_remote_is_hybrid():
    item = fetch(make_source(search_site([]))).items[1]
    assert item.facts.remote_policy is RemotePolicy.HYBRID
    assert item.facts.daily_rate_min is None and item.facts.daily_rate_max is None
    assert item.facts.extra == {"pay_label": "55000 - 65000 EUR yearly"}


def test_an_unknown_remote_policy_and_no_pay_state_nothing():
    item = fetch(make_source(search_site([]))).items[2]
    assert item.facts.remote_policy is None
    assert item.facts.country == "ES"
    assert item.facts.extra == {}
    assert "Company activity" not in item.text


@pytest.mark.parametrize(
    ("remote", "policy"),
    [("punctual", RemotePolicy.HYBRID), ("no", RemotePolicy.ONSITE)],
)
def test_maps_the_other_remote_policies(remote, policy):
    listed = job("9", "2026-11-01T10:00:00Z", "x") | {"remote": remote}
    item = fetch(make_source(search_site([], {1: [listed]}))).items[0]
    assert item.facts.remote_policy is policy


def test_an_implausible_daily_rate_is_a_label():
    listed = job("9", "2026-11-01T10:00:00Z", "x") | {"salary_min": 20.0, "salary_max": None}
    item = fetch(make_source(search_site([], {1: [listed]}))).items[0]
    assert item.facts.daily_rate_min is None
    assert item.facts.extra["pay_label"] == "20 EUR daily"


def test_the_detail_completes_the_offer():
    requests: list[httpx.Request] = []
    source = make_source(search_site(requests))
    offer = OfferCandidate.from_raw_item(fetch(source).items[0])
    completed = source.fetch_offer_details(offer)
    assert requests[-1].url.path == (
        "/api/v3/organizations/atelier-fictif/jobs/ingenieur-ia-freelance_lyon"
    )
    assert completed.has_full_details
    assert "Concevoir des agents LLM" in completed.text
    assert "## Key missions\n\n- Construire les agents" in completed.text
    assert "## Profile\n\nTrois ans" in completed.text
    assert "## Company" in completed.text
    assert completed.facts.skills == ["LangGraph", "Python"]  # tools, not soft skills
    assert completed.facts.language == "fr"
    assert completed.facts.extra == {
        "experience_years": "3 - 4",
        "contract_duration_min": 6,
        "start_date": "2026-12-01",
    }
    assert completed.facts.remote_policy is RemotePolicy.FULL_REMOTE  # kept from the listing
    assert completed.facts.duration is MissionDuration.LONG  # 6 months at least
    assert completed.facts.apply_url == "https://careers.example.com/jobs/ingenieur-ia"


@pytest.mark.parametrize(
    ("shortest", "longest", "bucket"),
    [
        (3, 7, MissionDuration.LONG),  # a range falls in the bucket of its longest bound
        (1, 3, MissionDuration.INTERMEDIATE),
        (4, None, MissionDuration.INTERMEDIATE),  # its only bound
        (None, None, None),
    ],
)
def test_the_contract_duration_falls_in_the_bucket_of_its_longest_bound(shortest, longest, bucket):
    detail = copy.deepcopy(JOB)
    detail["job"].update(contract_duration_min=shortest, contract_duration_max=longest)
    source = make_source(search_site([], detail=detail))
    offer = OfferCandidate.from_raw_item(fetch(source).items[0])
    assert source.fetch_offer_details(offer).facts.duration is bucket


def test_offices_in_several_countries_state_no_country():
    listed = job("9", "2026-11-01T10:00:00Z", "x") | {
        "offices": [
            {"city": "Paris", "country_code": "FR"},
            {"city": "Bruxelles", "country_code": "BE"},
        ]
    }
    item = fetch(make_source(search_site([], {1: [listed]}))).items[0]
    assert item.facts.country is None
    assert item.facts.locality == "Paris, Bruxelles"
    assert "Location: Paris, Bruxelles" in item.text


def test_the_summary_leaves_out_the_company_tagline():
    item = fetch(make_source(search_site([]))).items[0]
    assert "Studio fictif" not in item.text


def test_a_detail_without_text_keeps_the_summary():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/public/jobs"):
            return httpx.Response(200, json=SEARCH)
        empty = {"job": {"description": None, "key_missions": [], "tools": []}}
        return httpx.Response(200, json=empty)

    source = make_source(handler)
    offer = OfferCandidate.from_raw_item(fetch(source).items[0])
    completed = source.fetch_offer_details(offer)
    assert completed == offer
    assert not completed.has_full_details


def test_a_removed_job_keeps_its_summary():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/public/jobs"):
            return httpx.Response(200, json=SEARCH)
        return httpx.Response(404, json={"error": "not found"})

    source = make_source(handler)
    offer = OfferCandidate.from_raw_item(fetch(source).items[0])
    assert source.fetch_offer_details(offer) == offer


def test_an_unreadable_detail_is_a_source_error():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/public/jobs"):
            return httpx.Response(200, json=SEARCH)
        return httpx.Response(200, json={"unexpected": True})

    source = make_source(handler)
    offer = OfferCandidate.from_raw_item(fetch(source).items[0])
    with pytest.raises(SourceError) as error:
        source.fetch_offer_details(offer)
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


@pytest.mark.parametrize("payload", [{"data": []}, {"metadata": {"page_count": 1}}, []])
def test_an_unexpected_search_answer_is_a_source_error(payload):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


def test_a_refused_parameter_is_a_source_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"errors": [{"detail": "Missing field: job_title"}]})

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


@pytest.mark.parametrize(
    "url",
    [
        "https://www.welcometothejungle.com/jobs/0A1B2C3D-0000-4000-8000-000000000001",
        "https://www.welcometothejungle.com/fr/jobs/0a1b2c3d-0000-4000-8000-000000000001?utm=x",
        "https://www.welcometothejungle.com/en-gb/jobs/0a1b2c3d-0000-4000-8000-000000000001",
    ],
)
def test_every_address_of_a_job_shares_one_key(url):
    assert offer_url_key(url) == "site:wttj:0a1b2c3d-0000-4000-8000-000000000001"


def test_a_company_page_is_not_a_job_address():
    url = "https://www.welcometothejungle.com/fr/companies/atelier-fictif/jobs/ingenieur-ia_lyon"
    assert offer_url_key(url) is None
