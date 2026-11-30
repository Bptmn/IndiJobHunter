import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from indijobhunter.domain.items import ContractType, MissionDuration, RemotePolicy
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.base import SearchRequest, SearchScope, SourceError
from indijobhunter.sources.freelancermap import (
    FreelancermapOptions,
    FreelancermapSource,
    offer_url_key,
)

PAGE = (Path(__file__).parent / "fixtures" / "freelancermap_search.html").read_text()
NOW = datetime(2026, 11, 10, 12, tzinfo=UTC)
_COMPONENT = re.compile(r'(data-component-name="ProjectSearch"[^>]*>)(.*?)(</script>)', re.DOTALL)


def page_with(projects: list[dict], count: int) -> str:
    state = json.loads(_COMPONENT.search(PAGE).group(2))
    state["initialState"]["result"].update(projects=projects, count=count)
    return _COMPONENT.sub(lambda m: m.group(1) + json.dumps(state) + m.group(3), PAGE)


def projects() -> list[dict]:
    return json.loads(_COMPONENT.search(PAGE).group(2))["initialState"]["result"]["projects"]


def make_source(handler, *, sleeps=None, clock=NOW):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return FreelancermapSource(
        FreelancermapOptions(),
        client=client,
        sleep=(sleeps if sleeps is not None else []).append,
        clock=lambda: clock,
    )


def fetch(source, *, since=NOW - timedelta(days=7), keywords=("LLM",), scope=None):
    request = SearchRequest(since=since, keywords=tuple(keywords), scope=scope or SearchScope())
    return source.fetch_offers(request)


def site(requests, page=PAGE):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=page)

    return handler


def test_searches_each_keyword_over_the_days_since_the_cursor_newest_first():
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    since = NOW - timedelta(hours=30)
    fetch(make_source(site(requests), sleeps=sleeps), since=since, keywords=("LLM", " ", "RAG"))
    assert [r.url.params["query"] for r in requests] == ["LLM", "RAG"]
    assert sleeps == [2.0]
    for request in requests:
        assert request.url.host == "www.freelancermap.com"
        assert request.url.path == "/projects"
        assert request.url.params["created"] == "3"  # 30 hours, two days, and one more
        assert request.url.params["excludeDachProjects"] == "0"
        assert request.url.params["sort"] == "1"


def test_the_profile_becomes_the_board_filters():
    requests: list[httpx.Request] = []
    scope = SearchScope(
        contract_types=(ContractType.FREELANCE,),
        countries=("FR", "150", "GB"),
        work_modes=(RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID),
    )
    fetch(make_source(site(requests)), scope=scope)
    params = requests[0].url.params
    assert params.get_list("remoteInPercent[]") == ["100", "1"]
    assert params.get_list("projectContractTypes[]") == ["contracting"]
    assert params.get_list("continents[]") == ["1"]


def test_a_profile_beyond_europe_or_accepting_every_mode_sends_neither_filter():
    requests: list[httpx.Request] = []
    every_mode = (RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID, RemotePolicy.ONSITE)
    scope = SearchScope(countries=("FR", "US"), work_modes=every_mode)
    fetch(make_source(site(requests)), scope=scope)
    params = requests[0].url.params
    assert "continents[]" not in params
    assert "remoteInPercent[]" not in params


def test_keeps_the_projects_published_since_the_cursor():
    since = datetime(2026, 11, 9, 0, tzinfo=UTC)
    result = fetch(make_source(site([])), since=since)
    assert [item.native_id for item in result.items] == ["9000001", "9000002"]
    assert result.new_cursor == datetime(2026, 11, 10, 8, 30, tzinfo=UTC)
    assert not result.truncated


def test_a_search_past_the_visible_projects_is_truncated(caplog):
    page = page_with(projects(), count=40)
    with caplog.at_level(logging.WARNING):
        result = fetch(make_source(site([], page)))
    assert result.truncated
    assert len(result.items) == 3
    assert "40 projects for 'LLM' over 8 days, the newest 3 shown signed out" in caplog.text


def test_more_projects_than_shown_but_the_cursor_reached_is_not_truncated():
    page = page_with(projects(), count=40)
    since = datetime(2026, 11, 9, 0, tzinfo=UTC)  # the oldest project shown is older
    result = fetch(make_source(site([], page)), since=since)
    assert not result.truncated
    assert len(result.items) == 2


def test_a_short_window_still_asks_two_days():
    requests: list[httpx.Request] = []
    fetch(make_source(site(requests)), since=NOW - timedelta(hours=3))
    assert requests[0].url.params["created"] == "2"


def test_a_project_found_by_several_keywords_is_kept_once():
    result = fetch(make_source(site([])), keywords=("LLM", "RAG"))
    assert len(result.items) == 3
    assert all(item.keywords == ["LLM", "RAG"] for item in result.items)


def test_the_cursor_never_passes_the_fetch_start():
    started = datetime(2026, 11, 10, 6, tzinfo=UTC)
    result = fetch(make_source(site([]), clock=started), since=started - timedelta(days=3))
    assert result.new_cursor == started


def test_maps_a_remote_contract_project():
    item = fetch(make_source(site([]))).items[0]
    assert item.url == "https://www.freelancermap.com/project/remote-llm-engineer-english-speaking"
    assert item.title == "100% Remote: LLM Engineer (m/w/d) English speaking"
    assert item.has_full_details
    assert "Build LLM agents with LangGraph" in item.text
    assert "Alex" not in item.text and "Example" not in json.dumps(item.facts.model_dump())
    facts = item.facts
    assert facts.company == "Beispiel Consulting GmbH"
    assert (facts.locality, facts.country) == ("Berlin", "DE")
    assert facts.remote_policy is RemotePolicy.FULL_REMOTE
    assert facts.contract_types == [ContractType.FREELANCE]
    assert facts.skills == ["Python", "LangChain"]
    assert facts.extra == {"duration_months": 6, "start": "asap"}
    assert facts.duration is MissionDuration.LONG


def test_a_partial_remote_share_is_hybrid():
    item = fetch(make_source(site([]))).items[1]
    assert item.facts.remote_policy is RemotePolicy.HYBRID
    assert item.facts.extra == {"start": "ab sofort"}


def test_no_remote_share_states_no_mode_and_employee_leasing_is_a_label():
    item = fetch(make_source(site([]))).items[2]
    assert item.facts.remote_policy is None  # 0 % is also what projects without a share say
    assert item.facts.contract_types == []
    assert item.facts.country == "GB"
    assert item.facts.extra == {"employment_type_label": "employee leasing"}


@pytest.mark.parametrize(
    "page", ["<html>no component</html>", '<script data-component-name="ProjectSearch">{}</script>']
)
def test_an_unexpected_page_is_a_source_error(page):
    with pytest.raises(SourceError) as error:
        fetch(make_source(site([], page)))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


def test_a_project_without_its_link_is_a_source_error():
    broken = projects()[:1]
    del broken[0]["links"]
    with pytest.raises(SourceError):
        fetch(make_source(site([], page_with(broken, count=1))))


@pytest.mark.parametrize("broken", [{"title": "No date"}, "not a project"])
def test_an_unreadable_last_project_of_a_search_past_its_limit_is_a_source_error(broken):
    # The oldest project shown says whether the search was truncated: read like the others.
    with pytest.raises(SourceError):
        fetch(make_source(site([], page_with([*projects(), broken], count=99))))


@pytest.mark.parametrize(
    "url",
    [
        "https://www.freelancermap.com/project/remote-llm-engineer-english-speaking",
        "https://www.freelancermap.de/projekt/Remote-LLM-Engineer-English-Speaking?ref=x",
    ],
)
def test_every_address_of_a_project_shares_one_key(url):
    assert offer_url_key(url) == "site:freelancermap:remote-llm-engineer-english-speaking"


def test_another_page_is_not_a_project():
    assert offer_url_key("https://www.freelancermap.com/projects/remote") is None
