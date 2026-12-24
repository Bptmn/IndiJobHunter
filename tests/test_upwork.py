import copy
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

import indijobhunter.sources.upwork as upwork_module
from indijobhunter.domain.items import (
    ContractType,
    MissionDuration,
    OfferCandidate,
    RemotePolicy,
    Workload,
)
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.base import (
    CollectionStopped,
    SearchRequest,
    SourceError,
    reading_until_the_run_ends,
)
from indijobhunter.sources.upwork import (
    DETAILS_ALIAS,
    JOBS_PER_PAGE,
    REQUEST_DELAY_SECONDS,
    RETRY_WAITS,
    SEARCH_URL,
    TOKEN_URL,
    UpworkOptions,
    UpworkSource,
    _CurlSite,
    offer_url_key,
)

SEARCH = json.loads((Path(__file__).parent / "fixtures" / "upwork_search.json").read_text())
EARLY = datetime(2000, 1, 1, tzinfo=UTC)
LATE_CLOCK = datetime(2030, 1, 1, tzinfo=UTC)
RESULTS = SEARCH["data"]["search"]["universalSearchNuxt"]["visitorJobSearchV1"]["results"]


def make_source(handler, *, sleeps=None, clock=LATE_CLOCK, **options):
    site = httpx.Client(transport=httpx.MockTransport(handler))
    source = UpworkSource(
        UpworkOptions(**options),
        site=site,
        sleep=(sleeps if sleeps is not None else []).append,
        clock=lambda: clock,
    )
    # Tests that inject a plain httpx.Client as the site must not trigger the proxy
    # fallback, whatever HTTP_PROXY the developer's environment happens to set.
    source._proxy = None
    return source


def fetch(source, *, since=EARLY, keywords=("LLM",)):
    return source.fetch_offers(SearchRequest(since=since, keywords=tuple(keywords)))


def is_token_request(request: httpx.Request) -> bool:
    return str(request.url) == TOKEN_URL


def token_answer(value="synthetic-token"):
    """The visitor token's own address answering, as the site does: the token and its lifetime."""
    return httpx.Response(200, json={"accessToken": value, "expiresIn": 86400} if value else {})


def payload(results=None, total=None):
    copied = copy.deepcopy(SEARCH)
    search = copied["data"]["search"]["universalSearchNuxt"]["visitorJobSearchV1"]
    search["results"] = RESULTS if results is None else results
    search["paging"]["total"] = len(search["results"]) if total is None else total
    return copied


def site(requests, search=None, token="synthetic-token"):
    """A mocked site: the token's address answers the visitor token, then the search answers.

    `search` receives the number of search requests already served (from 1) and returns the answer.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if is_token_request(request):
            return token_answer(token)
        served = sum(1 for served_request in requests if not is_token_request(served_request))
        return httpx.Response(200, json=SEARCH) if search is None else search(served)

    return handler


def result(n: int, published: str) -> dict:
    copied = copy.deepcopy(RESULTS[0])
    job = copied["jobTile"]["job"]
    job["id"] = str(2120000000000000000 + n)
    job["cipherText"] = f"~02{job['id']}"
    job["publishTime"] = published
    return copied


def test_a_stop_ends_the_collection_even_when_each_request_takes_the_whole_pace(monkeypatch):
    # A request of 3 s or more leaves the pace no wait in which to see a stop: the loop looks at
    # it before each request, so a stop asked during the first request ends the collection there.
    now = [0.0]
    monkeypatch.setattr(upwork_module, "time", type("Clock", (), {"monotonic": lambda: now[0]}))
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        now[0] += REQUEST_DELAY_SECONDS + 1  # each request outlasts the pace
        requests.append(request)
        if is_token_request(request):
            return token_answer()
        page = [
            result(len(requests) * 100 + i, "2029-12-31T00:00:00.000Z")
            for i in range(JOBS_PER_PAGE)
        ]
        return httpx.Response(200, json=payload(page, total=JOBS_PER_PAGE * 4))

    # The module's own wait, which looks at the run only when the pace leaves it time to.
    site = httpx.Client(transport=httpx.MockTransport(handler))
    source = UpworkSource(
        UpworkOptions(max_pages_per_keyword=4), site=site, clock=lambda: LATE_CLOCK
    )
    source._proxy = None
    with pytest.raises(CollectionStopped), reading_until_the_run_ends(lambda: len(requests) >= 1):
        fetch(source, keywords=("LLM", "RAG"))
    assert len(requests) == 1


def test_asks_a_visitor_token_then_posts_the_search_with_it():
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    fetch(make_source(site(requests), sleeps=sleeps))
    assert [(r.method, r.url.path) for r in requests] == [
        ("POST", "/nx/search/api/visitor/gql-token"),
        ("POST", "/api/graphql/v1"),
    ]
    # The token's request, empty, says where it comes from as the site's own script does:
    # without `Origin` nor `Referer` it answered a server's address 2 times in 6 (2026-12-21).
    token_request = requests[0]
    assert token_request.content == b""
    assert token_request.headers["Origin"] == "https://www.upwork.com"
    assert token_request.headers["Referer"] == "https://www.upwork.com/nx/search/jobs/"
    # The pacing is measured on the real clock, which the injected `clock` does not replace.
    assert len(sleeps) == 1
    assert 0 < sleeps[0] <= REQUEST_DELAY_SECONDS
    search = requests[1]
    assert search.url.params["alias"] == "visitorJobSearch"
    assert search.headers["Authorization"] == "Bearer synthetic-token"
    body = json.loads(search.content)
    assert "VisitorJobSearch" in body["query"]
    assert body["variables"] == {
        "requestVariables": {
            "userQuery": "LLM",
            "sort": "recency",
            "highlight": False,
            "paging": {"offset": 0, "count": JOBS_PER_PAGE},
        }
    }


def test_maps_a_hourly_job_to_the_common_format():
    item = fetch(make_source(site([]))).items[0]
    assert item.native_id == "2120897321177927227"
    assert item.url == "https://www.upwork.com/jobs/~022120897321177927227"
    assert item.title == "LLM engineer for a synthetic analytics product"
    assert item.published_at == datetime(2026, 11, 12, 14, 57, 15, 288000, tzinfo=UTC)
    assert item.has_full_details
    assert "- Retrieval over LangChain pipelines" in item.text
    assert "H^" not in item.text
    facts = item.facts
    assert facts.contract_types == [ContractType.FREELANCE]
    assert facts.remote_policy == RemotePolicy.FULL_REMOTE  # every Upwork job is remote
    assert facts.skills == ["LangChain", "Python"]  # the child skill, not its parent
    assert facts.extra == {"seniority": "Expert"}
    assert facts.duration is MissionDuration.LONG  # "3 to 6 months": its longest bound
    assert facts.duration_text == "3 to 6 months"  # the site's words, which the inbox shows
    assert facts.workload is Workload.FULL_TIME  # "More than 30 hrs/week"
    # The pay as amounts too, which the filters and the inbox read.
    assert facts.currency == "USD"
    assert (facts.hourly_rate_min, facts.hourly_rate_max) == (80.0, 90.0)
    assert (facts.budget_min, facts.budget_max) == (None, None)


def test_maps_a_fixed_price_job():
    item = fetch(make_source(site([]))).items[1]
    assert item.facts.duration is MissionDuration.SHORT  # "Less than 1 month"
    assert item.facts.duration_text == "Less than 1 month"
    assert item.facts.workload is None  # a fixed-price job states no hours a week
    assert item.facts.extra == {"seniority": "Intermediate"}
    assert item.facts.currency == "USD"
    assert (item.facts.budget_min, item.facts.budget_max) == (1100.0, 1100.0)
    assert (item.facts.hourly_rate_min, item.facts.hourly_rate_max) == (None, None)


def test_maps_a_weekly_retainer_job_without_skills():
    item = fetch(make_source(site([]))).items[2]
    assert item.facts.duration is MissionDuration.LONG  # "More than 6 months"
    assert item.facts.duration_text == "More than 6 months"
    assert item.facts.workload is None  # "I don't know yet"
    assert item.facts.skills == []
    assert item.facts.extra == {
        "pay_label": "$1,500 / week",
        "seniority": "Entry level",
    }
    # No field states a weekly retainer: its label alone tells it.
    assert item.facts.currency == "USD"
    assert (item.facts.budget_min, item.facts.budget_max) == (None, None)
    assert (item.facts.hourly_rate_min, item.facts.hourly_rate_max) == (None, None)


def test_an_amount_of_zero_is_one_the_client_left_unset():
    fixed, hourly = copy.deepcopy(RESULTS[1]), copy.deepcopy(RESULTS[0])
    fixed["jobTile"]["job"]["fixedPriceAmount"] = {"amount": "0.0"}
    hourly["jobTile"]["job"]["hourlyBudgetMin"] = 0
    answer = httpx.Response(200, json=payload([hourly, fixed]))
    items = fetch(make_source(site([], search=lambda served: answer))).items
    by_id = {item.native_id: item.facts for item in items}
    fixed_facts = by_id[fixed["jobTile"]["job"]["id"]]
    assert (fixed_facts.budget_min, fixed_facts.budget_max) == (None, None)
    hourly_facts = by_id[hourly["jobTile"]["job"]["id"]]
    assert (hourly_facts.hourly_rate_min, hourly_facts.hourly_rate_max) == (None, 90.0)


def test_a_job_paid_by_the_hour_states_no_fixed_price_nor_retainer():
    job = copy.deepcopy(RESULTS[0])  # $80 - $90 an hour
    job["jobTile"]["job"]["fixedPriceAmount"] = {"amount": "500.0"}
    job["jobTile"]["job"]["weeklyRetainerBudget"] = 1500
    answer = httpx.Response(200, json=payload([job]))
    facts = fetch(make_source(site([], search=lambda served: answer))).items[0].facts
    assert (facts.hourly_rate_min, facts.hourly_rate_max) == (80.0, 90.0)
    assert (facts.budget_min, facts.budget_max) == (None, None)
    assert "pay_label" not in facts.extra


def test_reads_the_pages_the_cap_allows_without_truncating():
    requests: list[httpx.Request] = []
    pages = {n: [result(n, "2026-11-12T15:00:00.000Z")] for n in range(1, 5)}

    def search(served: int) -> httpx.Response:
        return httpx.Response(200, json=payload(pages.get(served, []), total=500))

    result_ = fetch(make_source(site(requests, search), max_pages_per_keyword=2))
    assert sum(1 for r in requests if not is_token_request(r)) == 2
    assert len(result_.items) == 2
    assert not result_.truncated
    assert result_.new_cursor == datetime(2026, 11, 12, 15, 0, tzinfo=UTC)


def test_a_page_whose_jobs_are_all_older_ends_the_search():
    requests: list[httpx.Request] = []
    page = [
        result(1, "2026-11-11T15:00:00.000Z"),
        result(2, "2026-11-10T15:00:00.000Z"),
    ]

    def search(served: int) -> httpx.Response:
        return httpx.Response(200, json=payload(page, total=500))

    since = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
    fetched = fetch(make_source(site(requests, search)), since=since)
    assert sum(1 for r in requests if not is_token_request(r)) == 1
    assert fetched.items == []  # nothing after the cursor


def test_a_job_found_by_several_keywords_is_kept_once():
    fetched = fetch(make_source(site([])), keywords=("LLM", "RAG"))
    assert len(fetched.items) == 3
    assert all(item.keywords == ["LLM", "RAG"] for item in fetched.items)


def test_the_cursor_is_the_newest_publication_and_never_passes_the_fetch_start():
    assert fetch(make_source(site([]))).new_cursor == datetime(
        2026, 11, 12, 14, 57, 15, 288000, tzinfo=UTC
    )
    # A job published after the collection started does not push the cursor past it.
    assert fetch(make_source(site([]), clock=EARLY)).new_cursor == EARLY


def test_a_search_that_found_only_older_jobs_still_counts_as_read():
    requests: list[httpx.Request] = []
    since = datetime(2027, 1, 1, tzinfo=UTC)
    fetched = fetch(make_source(site(requests)), since=since)
    assert fetched.items == []
    assert not fetched.truncated


def refusing_after(answers: int):
    """A mocked site that serves `answers` search requests, then only HTTP 429."""

    def search(served: int) -> httpx.Response:
        return httpx.Response(429) if served > answers else httpx.Response(200, json=SEARCH)

    return search


def test_a_refusal_keeps_the_jobs_read_and_holds_the_cursor(caplog):
    sleeps: list[float] = []
    source = make_source(site([], refusing_after(1)), sleeps=sleeps)
    with caplog.at_level(logging.WARNING):
        fetched = fetch(source, keywords=("LLM", "RAG"))
    assert len(fetched.items) == 3  # the first search's jobs
    assert all(item.keywords == ["LLM"] for item in fetched.items)
    assert fetched.new_cursor is None
    assert fetched.truncated
    # Waited out before giving up, the pacing sleeps of each retry counted apart.
    waited = [wait for wait in sleeps if wait in RETRY_WAITS]
    assert waited[-len(RETRY_WAITS) :] == list(RETRY_WAITS)
    assert "search stopped, HTTP 429" in caplog.text


def test_a_refusal_waited_out_loses_nothing():
    sleeps: list[float] = []
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()
        seen.append(request)
        served = sum(1 for r in seen if not is_token_request(r))
        return httpx.Response(429) if served == 1 else httpx.Response(200, json=SEARCH)

    fetched = fetch(make_source(handler, sleeps=sleeps))
    assert RETRY_WAITS[0] in sleeps
    assert len(fetched.items) == 3
    assert fetched.new_cursor is not None
    assert not fetched.truncated


def test_a_refusal_before_any_search_is_a_source_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED


def test_a_missing_visitor_token_is_a_source_error():
    with pytest.raises(SourceError) as error:
        fetch(make_source(site([], token="")))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT
    assert "visitor token" in error.value.message


def test_cloudflares_check_is_a_source_error():
    def handler(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()
        return httpx.Response(200, text="<html></html>", headers={"cf-mitigated": "challenge"})

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED


def test_an_unreachable_site_is_a_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable", request=request)

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.NETWORK


def test_the_own_client_imitates_a_browser_fingerprint(monkeypatch):
    """The one thing that gets the site to answer signed out: Chrome's TLS and HTTP fingerprint."""
    built: dict[str, object] = {}

    def session(**kwargs):
        built.update(kwargs)
        return httpx.Client(transport=httpx.MockTransport(lambda request: token_answer()))

    monkeypatch.setattr("indijobhunter.sources.upwork.curl_requests.Session", session)
    UpworkSource(UpworkOptions(), sleep=lambda _: None)  # no site given: it builds its own
    assert built.get("impersonate") == "chrome"
    # The first session reads directly, whatever proxy the environment names.
    assert "proxy" not in built and "proxies" not in built
    assert built.get("trust_env") is False


@pytest.mark.parametrize("answer", [{"data": {}}, {"errors": [{"message": "invalid query"}]}, []])
def test_an_unexpected_answer_is_a_source_error(answer):
    def search(served: int) -> httpx.Response:
        return httpx.Response(200, json=answer)

    with pytest.raises(SourceError) as error:
        fetch(make_source(site([], search)))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


def test_a_changed_answer_after_jobs_were_read_still_fails_the_source():
    def search(served: int) -> httpx.Response:
        return (
            httpx.Response(200, json=SEARCH)
            if served == 1
            else httpx.Response(200, json={"data": {}})
        )

    with pytest.raises(SourceError) as error:
        fetch(make_source(site([], search)), keywords=("LLM", "RAG"))
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


@pytest.mark.parametrize(
    "url",
    [
        "https://www.upwork.com/jobs/~022120897321177927227",
        "https://www.upwork.com/freelance-jobs/apply/Some-Title_~022120897321177927227/",
    ],
)
def test_every_address_of_a_job_shares_one_key(url):
    assert offer_url_key(url) == "site:upwork:022120897321177927227"


@pytest.mark.parametrize(
    "url", ["https://www.upwork.com/freelance-jobs/ai/", "https://example.test/~02212"]
)
def test_another_address_is_not_an_upwork_job(url):
    assert offer_url_key(url) is None


# --- Proxy fallback -------------------------------------------------------


class _ProxySite:
    """A test double for `_CurlSite` that supports `switch_to_proxy`.

    It routes requests to httpx handlers: `direct` before any proxy switch, then one proxied
    session per switch, each answered by the next of `proxied_handler` (a handler, or a list of
    them, one per session, the last reused). The proxy URL of each switch is recorded.
    """

    def __init__(self, direct_handler, proxied_handler=None):
        self._direct = httpx.Client(transport=httpx.MockTransport(direct_handler))
        self._proxied_handlers = (
            proxied_handler if isinstance(proxied_handler, list) else [proxied_handler]
        )
        self._proxied_client = None
        self.switches: list[str] = []
        self.closed_sessions = 0  # the proxied sessions replaced by a new one

    @property
    def switched_to(self) -> str | None:
        return self.switches[-1] if self.switches else None

    def switch_to_proxy(self, proxy: str) -> None:
        self.switches.append(proxy)
        self._direct.close()
        if self._proxied_client:
            self._proxied_client.close()
            self.closed_sessions += 1
        handler = self._proxied_handlers[min(len(self.switches), len(self._proxied_handlers)) - 1]
        self._proxied_client = (
            httpx.Client(transport=httpx.MockTransport(handler)) if handler else None
        )

    def post(self, url, *, json, headers, timeout):
        client = self._proxied_client if self.switches else self._direct
        return client.post(url, json=json, headers=headers, timeout=timeout)

    def close(self):
        self._direct.close()
        if self._proxied_client:
            self._proxied_client.close()


def make_source_with_proxy(direct_handler, proxied_handler=None, proxy="socks5://proxy.test:1080"):
    proxy_site = _ProxySite(direct_handler, proxied_handler)
    source = UpworkSource(UpworkOptions(), site=proxy_site, sleep=lambda _: None)
    source._proxy = proxy
    return source, proxy_site


def test_a_stop_asked_during_a_blocked_request_sends_nothing_through_the_proxy():
    # The resend through the proxy is a request of its own: a stop asked while the site refused the
    # direct one ends the collection before it, so no paid traffic follows a stop.
    stopped = [False]
    proxied: list[httpx.Request] = []

    def direct_handler(request: httpx.Request) -> httpx.Response:
        stopped[0] = True  # the user stops the run while the site refuses this request
        return httpx.Response(403, text="blocked")

    def proxied_handler(request: httpx.Request) -> httpx.Response:
        proxied.append(request)
        return token_answer()

    source, _ = make_source_with_proxy(direct_handler, proxied_handler)
    with pytest.raises(CollectionStopped), reading_until_the_run_ends(lambda: stopped[0]):
        fetch(source)
    assert proxied == []


def test_no_proxy_fallback_when_direct_succeeds():
    """Direct access works: the proxy is never called."""
    requests: list = []
    source, proxy_site = make_source_with_proxy(site(requests))
    fetch(source)
    assert proxy_site.switched_to is None
    assert len([r for r in requests if not is_token_request(r)]) == 1


def test_proxy_fallback_on_cloudflare_check():
    """The direct token request is blocked by Cloudflare: the source retries through the proxy."""
    direct_requests: list = []
    proxied_requests: list = []

    def direct_handler(request: httpx.Request) -> httpx.Response:
        direct_requests.append(request)
        # The token request is blocked; no other request reaches the machine's address.
        return httpx.Response(200, text="<html></html>", headers={"cf-mitigated": "challenge"})

    def proxied_handler(request: httpx.Request) -> httpx.Response:
        proxied_requests.append(request)
        if is_token_request(request):
            return token_answer()
        return httpx.Response(200, json=SEARCH)

    source, proxy_site = make_source_with_proxy(direct_handler, proxied_handler)
    result = fetch(source)
    assert proxy_site.switched_to == "socks5://proxy.test:1080"
    assert len(result.items) == len(RESULTS)


def test_proxy_fallback_on_403():
    """HTTP 403 from the direct session triggers the proxy fallback."""
    direct_requests: list = []

    def direct_handler(request: httpx.Request) -> httpx.Response:
        direct_requests.append(request)
        return httpx.Response(403)

    def proxied_handler(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()
        return httpx.Response(200, json=SEARCH)

    source, proxy_site = make_source_with_proxy(direct_handler, proxied_handler)
    fetch(source)
    assert proxy_site.switched_to is not None


def test_a_switch_to_the_proxy_says_why(caplog):
    def direct_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    def proxied_handler(request: httpx.Request) -> httpx.Response:
        return token_answer() if is_token_request(request) else httpx.Response(200, json=SEARCH)

    source, _ = make_source_with_proxy(
        direct_handler, proxied_handler, proxy="socks5://operator:s3cret@proxy.test:1080"
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.upwork"):
        fetch(source)
    assert any(
        message.startswith("upwork: HTTP 403 from https://www.upwork.com/")
        and message.endswith(" at request 1 of the collection, retrying through the proxy")
        for message in caplog.messages
    )
    assert "s3cret" not in caplog.text and "proxy.test" not in caplog.text


def _search_refused(*statuses: int):
    """The direct site: the token's address answers, the search answers `statuses` in turn, the last
    repeated."""
    left = list(statuses)

    def handler(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()
        status = left.pop(0) if len(left) > 1 else left[0]
        return httpx.Response(status, json=SEARCH if status == 200 else {})

    return handler


def _proxied_search(request: httpx.Request) -> httpx.Response:
    return token_answer() if is_token_request(request) else httpx.Response(200, json=SEARCH)


def test_a_search_refused_three_times_goes_through_the_proxy(caplog):
    """As every source's: a refusal for now is waited out twice, then the search goes through
    the proxy, its visitor token fetched again there."""
    sleeps: list[float] = []
    proxy_site = _ProxySite(_search_refused(429), _proxied_search)
    source = UpworkSource(UpworkOptions(), site=proxy_site, sleep=sleeps.append)
    source._proxy = "socks5://proxy.test:1080"
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.upwork"):
        result = fetch(source)
    assert len(result.items) == len(RESULTS)
    assert proxy_site.switches == ["socks5://proxy.test:1080"]
    assert [wait for wait in sleeps if wait in RETRY_WAITS] == list(RETRY_WAITS)
    assert "429 from https://www.upwork.com/" in caplog.text
    assert "3 times in a row at request" in caplog.text


def test_a_search_refused_twice_then_served_never_reaches_the_proxy():
    source, proxy_site = make_source_with_proxy(_search_refused(429, 429, 200), _proxied_search)
    assert len(fetch(source).items) == len(RESULTS)
    assert proxy_site.switches == []


def test_a_server_error_is_only_waited_out():
    """A 5xx is the site's own failure, which another address would not mend."""
    source, proxy_site = make_source_with_proxy(_search_refused(503), _proxied_search)
    with pytest.raises(SourceError) as error:
        fetch(source)
    assert error.value.kind is SourceErrorKind.NETWORK
    assert proxy_site.switches == []


def test_a_search_refused_through_the_proxy_is_waited_out():
    """The search is bound to its session's token: through the proxy, a refusal for now is
    waited out rather than paid with a new session and a token request."""
    sleeps: list[float] = []
    blocked = lambda request: httpx.Response(403)  # noqa: E731
    proxy_site = _ProxySite(blocked, _search_refused(429, 429, 200))
    source = UpworkSource(UpworkOptions(), site=proxy_site, sleep=sleeps.append)
    source._proxy = "socks5://proxy.test:1080"
    assert len(fetch(source).items) == len(RESULTS)
    assert len(proxy_site.switches) == 1
    assert [wait for wait in sleeps if wait in RETRY_WAITS] == list(RETRY_WAITS)


def test_a_search_switched_after_three_refusals_waits_out_one_through_the_proxy():
    sleeps: list[float] = []
    proxy_site = _ProxySite(_search_refused(429), _search_refused(429, 200))
    source = UpworkSource(UpworkOptions(), site=proxy_site, sleep=sleeps.append)
    source._proxy = "socks5://proxy.test:1080"
    assert len(fetch(source).items) == len(RESULTS)
    assert len(proxy_site.switches) == 1
    # The two waits before the switch, then one through the proxy.
    assert [wait for wait in sleeps if wait in RETRY_WAITS] == [*RETRY_WAITS, RETRY_WAITS[0]]


def test_proxy_fallback_blocked_too_is_access_denied():
    """Direct blocked, then both proxy sessions: ACCESS_DENIED, not an endless loop."""

    def blocked(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    source, proxy_site = make_source_with_proxy(blocked, blocked)
    with pytest.raises(SourceError) as error:
        fetch(source)
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED
    assert len(proxy_site.switches) == 2  # the proxy, then one fresh session, no third


def test_a_check_through_the_proxy_is_retried_on_a_fresh_session(caplog):
    """As on the run of 2026-11-29, Cloudflare checks the token's request directly, then through
    the proxy. A fresh session, whose new connections a rotating proxy serves from another
    address, reads the search; no retry wait is spent before either proxied attempt."""

    def checked(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="<html></html>", headers={"cf-mitigated": "challenge"})

    def served(request: httpx.Request) -> httpx.Response:
        return token_answer() if is_token_request(request) else httpx.Response(200, json=SEARCH)

    sleeps: list[float] = []
    proxy_site = _ProxySite(checked, [checked, served])
    source = UpworkSource(UpworkOptions(), site=proxy_site, sleep=sleeps.append)
    source._proxy = "socks5://operator:s3cret@proxy.test:1080"
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.upwork"):
        result = fetch(source)
    assert len(result.items) == len(RESULTS)
    assert len(proxy_site.switches) == 2
    assert proxy_site.closed_sessions == 1  # the refused session is closed
    assert not [wait for wait in sleeps if wait in RETRY_WAITS]  # the pacing only
    assert any(
        message.endswith(" at request 2 of the collection, retrying through a new proxy session")
        for message in caplog.messages
    )
    assert "s3cret" not in caplog.text and "proxy.test" not in caplog.text


def test_each_request_blocked_through_the_proxy_gets_a_fresh_session():
    """A search refused through the proxy after the token request gets a fresh session of its
    own, which fetches its own visitor token."""
    proxied_requests: list[httpx.Request] = []

    def first_session(request: httpx.Request) -> httpx.Response:
        proxied_requests.append(request)
        return token_answer() if is_token_request(request) else httpx.Response(403)

    def fresh_session(request: httpx.Request) -> httpx.Response:
        # A search sent with another session's token may be refused: the fresh session refuses the
        # first session's, and the search's own retry fetches one there.
        proxied_requests.append(request)
        if is_token_request(request):
            return token_answer("fresh-token")
        if request.headers["authorization"] != "Bearer fresh-token":
            return httpx.Response(401)
        return httpx.Response(200, json=SEARCH)

    def blocked(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    source, proxy_site = make_source_with_proxy(blocked, [first_session, fresh_session])
    result = fetch(source)
    assert len(result.items) == len(RESULTS)
    assert len(proxy_site.switches) == 2
    searches = [request for request in proxied_requests if not is_token_request(request)]
    assert [search.headers["authorization"] for search in searches] == [
        "Bearer synthetic-token",  # refused by the first session
        "Bearer fresh-token",  # the search's own retry, on the fresh session, with its token
    ]


def test_no_proxy_configured_gives_access_denied_on_cloudflare():
    """No proxy set: Cloudflare block raises ACCESS_DENIED normally."""

    def handler(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()
        return httpx.Response(200, text="blocked", headers={"cf-mitigated": "challenge"})

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED


def test_the_own_client_uses_the_proxy_from_the_environment(monkeypatch):
    """When HTTP_PROXY is set, the source reads it and passes it to switch_to_proxy on fallback."""
    built: list[dict[str, object]] = []

    def session(**kwargs):
        built.append(dict(kwargs))
        return httpx.Client(transport=httpx.MockTransport(lambda request: token_answer()))

    monkeypatch.setenv("HTTP_PROXY", "socks5://proxy.test:1080")
    monkeypatch.setattr("indijobhunter.sources.upwork.curl_requests.Session", session)
    source = UpworkSource(UpworkOptions(), sleep=lambda _: None)
    # The initial session is built without a proxy (direct-first); the proxy is applied only
    # when switch_to_proxy is called on a Cloudflare block.
    assert built[0].get("impersonate") == "chrome"
    assert source._proxy == "socks5://proxy.test:1080"


def test_the_proxied_session_takes_the_proxy_for_every_request():
    """curl_cffi takes the proxy's URL as `proxy`: given as `proxies`, the URL failed the first
    request ("'str' object has no attribute 'get'"). The real session, and no request sent."""
    site = _CurlSite()
    site.switch_to_proxy("socks5://proxy.test:1080")
    try:
        assert site._session.proxies == {"all": "socks5://proxy.test:1080"}
        assert site._session.trust_env is False  # no NO_PROXY from the environment skips it
    finally:
        site.close()


def test_a_failure_through_the_proxy_never_tells_its_address():
    """curl repeats a proxy address it cannot use, with its credentials."""

    def direct_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    def proxied_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Unsupported proxy syntax in 'http://user:secretpw@host:port'")

    source, _ = make_source_with_proxy(direct_handler, proxied_handler)
    with pytest.raises(SourceError) as error:
        fetch(source)
    assert error.value.kind is SourceErrorKind.NETWORK
    assert "secretpw" not in error.value.message
    assert "the request through the proxy failed (ConnectError)" in error.value.message


def test_a_second_collection_knows_its_session_goes_through_the_proxy():
    """The session stays on the proxy once switched, so a later collection of the same source
    still keeps the proxy's address out of a failure's message."""
    served: list[httpx.Request] = []

    def direct_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    def proxied_handler(request: httpx.Request) -> httpx.Response:
        served.append(request)
        if len(served) > 2:  # the first collection's token request and search went through
            raise httpx.ConnectError("Unsupported proxy syntax in 'http://user:secretpw@host'")
        return token_answer() if is_token_request(request) else httpx.Response(200, json=SEARCH)

    source, _ = make_source_with_proxy(direct_handler, proxied_handler)
    fetch(source)
    source._token = None  # a new collection fetches its token again
    with pytest.raises(SourceError) as error:
        fetch(source)
    assert "secretpw" not in error.value.message
    assert "the request through the proxy failed (ConnectError)" in error.value.message


def test_the_proxy_is_read_from_environment_at_source_construction(monkeypatch):
    """HTTP_PROXY in the environment sets _proxy on the source."""
    monkeypatch.setenv("HTTP_PROXY", "socks5://proxy.test:1080")
    monkeypatch.setattr(
        "indijobhunter.sources.upwork.curl_requests.Session",
        lambda **kwargs: httpx.Client(transport=httpx.MockTransport(lambda r: token_answer())),
    )
    source = UpworkSource(UpworkOptions(), sleep=lambda _: None)
    assert source._proxy == "socks5://proxy.test:1080"


# --- A refused visitor token ----------------------------------------------


def test_a_refused_search_fetches_a_fresh_token_and_retries_once():
    """The token is fetched by one request and refused on another (a rotating proxy): the
    search fetches a fresh token and retries with it, without opening a new session."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if is_token_request(request):
            served = sum(1 for seen in requests if is_token_request(seen))
            return token_answer(f"token-{served}")  # a different token at each request
        served = sum(1 for seen in requests if not is_token_request(seen))
        return httpx.Response(401) if served == 1 else httpx.Response(200, json=SEARCH)

    fetched = fetch(make_source(handler))
    assert len(fetched.items) == len(RESULTS)
    posts = [request for request in requests if not is_token_request(request)]
    # Two searches: the refused one carries the first token, the retry the fresh one.
    assert [request.headers["Authorization"] for request in posts] == [
        "Bearer token-1",
        "Bearer token-2",
    ]


def test_a_second_refused_search_fails():
    """The retry is bounded to one: a still-refused search fails the source."""

    def search(served: int) -> httpx.Response:
        return httpx.Response(401)

    with pytest.raises(SourceError) as error:
        fetch(make_source(site([], search)))
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED


def test_a_refused_token_request_is_not_retried():
    """A refusal before the token was fetched is the token request's: it propagates at once."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(403)  # the token request itself is refused

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler))
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED
    assert sum(1 for request in requests if is_token_request(request)) == 1


def test_a_search_refused_everywhere_is_tried_three_times_at_most():
    """The move to the proxy does not count against the search's one retry, and happens once:
    one search at the machine's address, two through the proxy, then the source fails."""
    direct: list[httpx.Request] = []
    proxied: list[httpx.Request] = []

    def searches_blocked(seen: list[httpx.Request]):
        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return token_answer() if is_token_request(request) else httpx.Response(403)

        return handler

    source, _ = make_source_with_proxy(searches_blocked(direct), searches_blocked(proxied))
    with pytest.raises(SourceError) as error:
        fetch(source)
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED
    assert sum(1 for request in direct if not is_token_request(request)) == 1
    assert sum(1 for request in proxied if not is_token_request(request)) == 2


def test_a_search_refused_at_the_address_and_the_first_proxy_session_reads_the_second():
    """The token's address may answer the machine's address while the search is checked there
    (2026-12-21): the search then gets the proxy and the fresh session of the shared rule."""
    proxied_searches: list[httpx.Request] = []

    def direct_handler(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()
        return httpx.Response(403, headers={"cf-mitigated": "challenge"})

    def first_session(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()
        proxied_searches.append(request)
        return httpx.Response(403, headers={"cf-mitigated": "challenge"})

    def fresh_session(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer("fresh-token")
        proxied_searches.append(request)
        return httpx.Response(200, json=SEARCH)

    source, proxy_site = make_source_with_proxy(direct_handler, [first_session, fresh_session])
    fetched = fetch(source)
    assert len(fetched.items) == len(RESULTS)
    assert len(proxy_site.switches) == 2
    assert [search.headers["authorization"] for search in proxied_searches] == [
        "Bearer synthetic-token",
        "Bearer fresh-token",
    ]


def test_a_search_blocked_directly_is_not_sent_again_with_the_direct_token():
    """A search sent with another session's token may be refused: after the switch, the search's own
    retry fetches one through the proxy instead of sending the direct session's, which the
    proxy's address would refuse."""
    proxied_requests: list[httpx.Request] = []

    def direct_handler(request: httpx.Request) -> httpx.Response:
        if is_token_request(request):
            return token_answer()  # the token is fetched directly, the search is not
        return httpx.Response(403, headers={"cf-mitigated": "challenge"})

    def proxied_handler(request: httpx.Request) -> httpx.Response:
        proxied_requests.append(request)
        if is_token_request(request):
            return token_answer("proxied-token")
        if request.headers["authorization"] != "Bearer proxied-token":
            return httpx.Response(401)
        return httpx.Response(200, json=SEARCH)

    source, proxy_site = make_source_with_proxy(direct_handler, proxied_handler)
    fetched = fetch(source)
    assert proxy_site.switched_to is not None
    assert len(fetched.items) == len(RESULTS)
    assert [
        (str(request.url), request.headers.get("authorization")) for request in proxied_requests
    ] == [
        (TOKEN_URL, None),
        (f"{SEARCH_URL}?alias=visitorJobSearch", "Bearer proxied-token"),
    ]


# --- The job's own query: where its client wants its freelancers ----------------------------

JOB_URL = f"https://www.upwork.com/jobs/{RESULTS[0]['jobTile']['job']['cipherText']}"


def is_details_request(request: httpx.Request) -> bool:
    return request.url.params.get("alias") == DETAILS_ALIAS


def details_answer(countries=None, regions=None, world_region=None, hired=0, positions=1):
    """The job's query answering its client's places for candidates and its hires of the
    positions it opened, as the site writes them."""
    qualifications = {
        "countries": countries,
        "regions": regions,
        "location": {"worldRegion": world_region} if world_region else None,
    }
    activity = {"totalHired": hired, "numberOfPositionsToHire": positions}
    job = {"opening": {"clientActivity": activity}, "qualifications": qualifications}
    return httpx.Response(200, json={"data": {"jobPubDetails": job}})


def listed_offer(source=None) -> OfferCandidate:
    """The first job of the search, as the graph hands it to `fetch_offer_details`."""
    reader = source or make_source(site([]))
    return OfferCandidate.from_raw_item(fetch(reader).items[0])


def details_of(answer, requests=None):
    """The listed offer completed by a site whose job query gives `answer`."""
    seen = requests if requests is not None else []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if is_token_request(request):
            return token_answer()
        if is_details_request(request):
            return answer(request) if callable(answer) else answer
        return httpx.Response(200, json=SEARCH)

    source = make_source(handler)
    offer = listed_offer(source)
    return offer, source.fetch_offer_details(offer)


def test_the_source_reads_the_details_of_every_offer():
    # Its jobs are listed in full, so the graph asks for their places only because it says so.
    assert UpworkSource.reads_details_of_every_offer is True


def test_a_location_the_client_requires_becomes_the_offer_s_remote_regions():
    requests: list[httpx.Request] = []
    offer, completed = details_of(details_answer(countries=["United States"]), requests)
    assert completed.facts.remote_regions == ["US"]
    assert completed.text == offer.text
    assert completed.facts.hourly_rate_max == offer.facts.hourly_rate_max  # the search's facts kept
    sent = requests[-1]
    assert str(sent.url) == f"{SEARCH_URL}?alias={DETAILS_ALIAS}"
    assert json.loads(sent.content)["variables"] == {"id": JOB_URL.rsplit("/", 1)[-1]}
    # The search's token: no second token request for the details.
    assert sent.headers["authorization"] == "Bearer synthetic-token"
    assert sum(1 for request in requests if is_token_request(request)) == 1


def test_the_countries_and_regions_the_client_names_add_up():
    # The page joins them into one "Location" line: a freelancer in any of them fits.
    _, completed = details_of(
        details_answer(
            countries=["United States", "Turkey"], regions=["Europe"], world_region="Europe"
        )
    )
    assert completed.facts.remote_regions == ["US", "TR", "150"]


def test_the_continents_the_clients_name_are_read():
    _, completed = details_of(details_answer(regions=["Americas", "Asia"], world_region="Asia"))
    assert completed.facts.remote_regions == ["019", "142"]


@pytest.mark.parametrize(
    "answer",
    [
        details_answer(),
        details_answer(countries=[], regions=[]),
        httpx.Response(200, json={"data": {"jobPubDetails": {"qualifications": None}}}),
    ],
    ids=["none", "empty", "no-qualifications"],
)
def test_a_job_that_names_no_place_is_left_as_listed(answer):
    offer, completed = details_of(answer)
    assert completed == offer


def test_a_job_shown_only_signed_in_is_left_as_listed():
    # 18 of 158 recent jobs answered so on 2026-12-22 (`docs/sources.md`).
    hidden = httpx.Response(
        200,
        json={
            "errors": [
                {
                    "message": "Access is restricted to registered users only",
                    "extensions": {"code": "error.job.requires.account"},
                }
            ],
            "data": {"jobPubDetails": None},
        },
    )
    offer, completed = details_of(hidden)
    assert completed == offer


def test_a_private_job_is_closed_to_applications():
    # Listed by the search, it opens only to the freelancers its client invites ("This job is
    # private"): 1 of 37 recent jobs on 2026-12-23.
    private = httpx.Response(
        200,
        json={
            "errors": [
                {
                    "message": "This job is private",
                    "extensions": {"code": "error.job.is.private"},
                }
            ],
            "data": {"jobPubDetails": None},
        },
    )
    offer, completed = details_of(private)
    assert completed.facts.closed_to_applications is True
    assert completed.facts.model_copy(update={"closed_to_applications": False}) == offer.facts
    assert completed.text == offer.text


@pytest.mark.parametrize(
    ("hired", "positions", "closed"),
    [
        (1, 1, True),
        (3, 2, True),
        (0, 1, False),
        (1, 2, False),
        (0, 0, False),  # a job that opened no position says nothing of it
        (None, None, False),
    ],
)
def test_a_job_whose_every_position_is_filled_is_closed_to_applications(hired, positions, closed):
    _, completed = details_of(
        details_answer(countries=["United States"], hired=hired, positions=positions)
    )
    assert completed.facts.closed_to_applications is closed


def test_a_job_with_no_activity_in_its_answer_is_read_for_its_places():
    answer = httpx.Response(
        200,
        json={
            "data": {
                "jobPubDetails": {
                    "opening": None,
                    "qualifications": {"countries": ["United States"], "regions": []},
                }
            }
        },
    )
    _, completed = details_of(answer)
    assert completed.facts.remote_regions == ["US"]
    assert completed.facts.closed_to_applications is False


def test_a_place_the_code_does_not_know_sets_no_limit(caplog):
    # Read in part, the limit could exclude a user living in the part left out.
    caplog.set_level(logging.INFO, logger="indijobhunter.sources.upwork")
    offer, completed = details_of(details_answer(countries=["South Africa"], regions=["Oceania"]))
    assert completed == offer
    assert "Oceania" in caplog.text


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, json={"errors": [{"message": "Validation error", "extensions": {}}]}),
        httpx.Response(200, json={"data": {}}),
        httpx.Response(200, json={"data": {"jobPubDetails": {"qualifications": {"countries": 3}}}}),
        details_answer(countries=[{"name": "United States"}]),
        details_answer(hired="1", positions=1),
        httpx.Response(200, text="<html>not json</html>"),
    ],
    ids=[
        "refused-query",
        "no-job",
        "countries-not-a-list",
        "countries-not-names",
        "hires-not-a-number",
        "not-json",
    ],
)
def test_a_changed_details_answer_leaves_the_job_and_the_next_ones_as_listed(answer, caplog):
    requests: list[httpx.Request] = []
    caplog.set_level(logging.WARNING, logger="indijobhunter.sources.upwork")

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if is_token_request(request):
            return token_answer()
        return answer if is_details_request(request) else httpx.Response(200, json=SEARCH)

    source = make_source(handler)
    offers = [OfferCandidate.from_raw_item(item) for item in fetch(source).items]
    assert [source.fetch_offer_details(offer) for offer in offers] == offers
    assert sum(1 for request in requests if is_details_request(request)) == 1
    assert "the next jobs keep what the search gave" in caplog.text


def test_a_refused_job_stops_the_details_of_the_run_without_more_proxy_sessions():
    # A site that refuses one job's query would refuse the next at the same cost.
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if is_token_request(request):
            return token_answer()
        if is_details_request(request):
            return httpx.Response(403, headers={"cf-mitigated": "challenge"})
        return httpx.Response(200, json=SEARCH)

    source = make_source(handler)
    offers = [OfferCandidate.from_raw_item(item) for item in fetch(source).items]
    assert [source.fetch_offer_details(offer) for offer in offers] == offers
    # The first job's request and its retry with a fresh token, then nothing.
    assert sum(1 for request in requests if is_details_request(request)) == 2


def test_a_refused_details_request_fetches_a_fresh_token_and_retries_once():
    requests: list[httpx.Request] = []
    refusals = iter([httpx.Response(401), details_answer(countries=["United States"])])
    _, completed = details_of(lambda _request: next(refusals), requests)
    assert completed.facts.remote_regions == ["US"]
    assert sum(1 for request in requests if is_token_request(request)) == 2


def test_an_offer_at_an_address_of_another_shape_is_left_as_listed():
    source = make_source(site([]))
    offer = listed_offer(source).model_copy(
        update={"url": "https://www.upwork.com/freelance-jobs/apply/x"}
    )
    assert source.fetch_offer_details(offer) == offer


@pytest.mark.parametrize(
    ("hours", "workload"),
    [
        ("FULL_TIME", Workload.FULL_TIME),  # "More than 30 hrs/week"
        # "Less than 30 hrs/week" groups `AS_NEEDED` with `PART_TIME`, as the site's filter does.
        ("PART_TIME", Workload.PART_TIME),
        ("AS_NEEDED", Workload.PART_TIME),
        ("NOT_SURE", None),
        ("A_NEW_VALUE", None),
        (None, None),
    ],
)
def test_reads_the_hours_a_week_of_an_hourly_job_as_its_workload(hours, workload):
    job = copy.deepcopy(RESULTS[0])
    job["jobTile"]["job"]["hourlyEngagementType"] = hours
    answer = payload([job])
    item = fetch(make_source(site([], search=lambda _: httpx.Response(200, json=answer)))).items[0]
    assert item.facts.workload is workload
