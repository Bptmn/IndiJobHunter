import inspect
import json
import logging
from collections.abc import Callable
from typing import get_type_hints

import httpx
import pytest

from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources import SOURCE_REGISTRY
from indijobhunter.sources.base import (
    USER_AGENT,
    CollectionStopped,
    SourceError,
    reading_until_the_run_ends,
    sleep_unless_the_run_ends,
)
from indijobhunter.sources.http import PROXY_ENV, REFUSALS_BEFORE_PROXY, PoliteHttpClient

URL = "https://site.example.test/jobs"
Handler = Callable[[httpx.Request], httpx.Response]


def _answers(*responses: httpx.Response, sent: list[httpx.Request] | None = None) -> Handler:
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if sent is not None:
            sent.append(request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return handler


def _client(handler: Handler, sleeps: list[float] | None = None, **options) -> PoliteHttpClient:
    return PoliteHttpClient(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=(sleeps if sleeps is not None else []).append,
        **options,
    )


def test_requests_of_a_collection_are_spaced_except_the_first() -> None:
    sleeps: list[float] = []
    http = _client(
        _answers(httpx.Response(200)),
        sleeps,
        min_delay_seconds=3,
        max_delay_seconds=7,
        uniform=lambda low, high: (low + high) / 2,
    )
    http.get(URL)
    http.get(URL)
    http.get(URL)
    assert sleeps == [5.0, 5.0]
    http.start_collection()
    http.get(URL)
    assert sleeps == [5.0, 5.0]  # a new collection starts without waiting


def test_equal_bounds_give_a_fixed_delay() -> None:
    sleeps: list[float] = []
    http = _client(_answers(httpx.Response(200)), sleeps, min_delay_seconds=1, max_delay_seconds=1)
    http.get(URL)
    http.get(URL)
    assert sleeps == [1.0]


@pytest.mark.parametrize("status", [429, 500, 503])
def test_not_now_answers_are_retried_then_succeed(status: int) -> None:
    sleeps: list[float] = []
    http = _client(_answers(httpx.Response(status), httpx.Response(200)), sleeps)
    response = http.get(URL)
    assert response is not None and response.status_code == 200
    assert sleeps == [1.0]  # one retry wait, no pacing between attempts


def test_each_retry_is_logged_with_the_page_and_the_status(caplog) -> None:
    http = _client(_answers(httpx.Response(429), httpx.Response(200)), retry_waits=(15.0, 60.0))
    with caplog.at_level(logging.WARNING, logger="indijobhunter.sources.http"):
        http.get(URL, {"keywords": "LangGraph"})
    assert caplog.messages == [
        "site.example.test/jobs refused the request for now (HTTP 429), retried in 15 s"
    ]


def test_a_refusal_that_outlasts_the_retries_is_a_network_error() -> None:
    sleeps: list[float] = []
    http = _client(_answers(httpx.Response(429)), sleeps, retry_waits=(15.0, 60.0))
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind == SourceErrorKind.NETWORK
    assert sleeps == [15.0, 60.0]


@pytest.mark.parametrize("status", [503, 429])
def test_by_default_three_retries_wait_longer_each_time_then_fail(status: int) -> None:
    sent: list[httpx.Request] = []
    sleeps: list[float] = []
    http = _client(_answers(httpx.Response(status), sent=sent), sleeps)
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind == SourceErrorKind.NETWORK
    assert sleeps == [1.0, 2.0, 4.0]
    assert len(sent) == 4


@pytest.mark.parametrize(
    ("retry_after", "wait"),
    [
        ("30", 30.0),  # the site asks for longer than the module's first wait
        ("600", 60.0),  # never past the module's longest wait
        ("5", 15.0),  # never shorter than the module's own wait
        ("Wed, 21 Oct 2026 07:28:00 GMT", 15.0),  # a date: the module's own wait
        ("soon", 15.0),
    ],
)
def test_a_refusal_waits_what_the_site_asks_within_the_module_bounds(
    retry_after: str, wait: float
) -> None:
    sleeps: list[float] = []
    refused = httpx.Response(429, headers={"Retry-After": retry_after})
    http = _client(_answers(refused, httpx.Response(200)), sleeps, retry_waits=(15.0, 60.0))
    http.get(URL)
    assert sleeps == [wait]


def test_a_site_specific_refusal_status_is_retried() -> None:
    http = _client(
        _answers(httpx.Response(999), httpx.Response(200)),
        refusal_statuses=(999,),
        retry_waits=(0, 0),
    )
    response = http.get(URL)
    assert response is not None and response.status_code == 200


def test_a_redirect_can_be_a_refusal() -> None:
    to_sign_in = httpx.Response(302, headers={"Location": "https://site.example.test/login"})
    http = _client(_answers(to_sign_in), redirect_is_refusal=True, retry_waits=(0, 0))
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind == SourceErrorKind.NETWORK


def test_a_missing_page_is_none() -> None:
    assert _client(_answers(httpx.Response(404))).get(URL) is None


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, SourceErrorKind.ACCESS_DENIED),
        (403, SourceErrorKind.ACCESS_DENIED),
        (400, SourceErrorKind.UNEXPECTED_FORMAT),
        (410, SourceErrorKind.UNEXPECTED_FORMAT),
    ],
)
def test_other_errors_become_source_errors(status: int, kind: SourceErrorKind) -> None:
    with pytest.raises(SourceError) as error:
        _client(_answers(httpx.Response(status))).get(URL)
    assert error.value.kind == kind


def test_an_unreachable_site_is_a_network_error() -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(SourceError) as error:
        _client(unreachable).get(URL)
    assert error.value.kind == SourceErrorKind.NETWORK


@pytest.mark.parametrize(
    "error",
    [httpx.TooManyRedirects("loop"), httpx.DecodingError("bad gzip"), httpx.InvalidURL("bad url")],
)
def test_any_failure_of_the_request_is_a_network_error(error: Exception) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        raise error

    with pytest.raises(SourceError) as raised:
        _client(handler).get(URL)
    assert raised.value.kind is SourceErrorKind.NETWORK
    assert len(sent) == 1  # a retry would only repeat it


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("connection refused"),
        httpx.ReadError("connection reset by peer"),
        httpx.RemoteProtocolError("server disconnected without sending a response"),
    ],
)
def test_a_passing_network_failure_is_retried_like_a_server_error(
    failure: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    """A timeout or a reset connection late in a long collection must not lose what was read."""
    answers = iter([failure])
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        error = next(answers, None)
        if error is not None:
            raise error
        return httpx.Response(200, text="ok")

    http = _client(handler, sleeps, retry_waits=(15.0, 60.0))
    with caplog.at_level(logging.WARNING, logger="indijobhunter.sources.http"):
        response = http.get(URL, {"keywords": "LangGraph"})
    assert response is not None and response.status_code == 200
    assert sleeps == [15.0]
    assert caplog.messages == [
        f"site.example.test/jobs failed ({type(failure).__name__}), retried in 15 s"
    ]


def test_a_network_failure_that_outlasts_the_retries_is_a_network_error() -> None:
    sent: list[httpx.Request] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(SourceError) as error:
        _client(handler, sleeps, retry_waits=(15.0, 60.0)).get(URL)
    assert error.value.kind is SourceErrorKind.NETWORK
    assert isinstance(error.value.__cause__, httpx.ReadTimeout)
    assert sleeps == [15.0, 60.0]
    assert len(sent) == 3


def test_a_client_without_retry_waits_fails_at_the_first_network_failure() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(SourceError):
        _client(handler, retry_waits=(), proxy_fallback=False).get(URL)
    assert len(sent) == 1


def test_every_request_identifies_the_agent_and_carries_the_site_headers() -> None:
    sent: list[httpx.Request] = []
    http = _client(_answers(httpx.Response(200), sent=sent), headers={"Accept-Language": "en"})
    http.get(URL, {"q": "RAG", "page": 2})
    (request,) = sent
    assert request.headers["User-Agent"] == USER_AGENT
    assert request.headers["Accept-Language"] == "en"
    assert request.url.params["q"] == "RAG"
    assert request.url.params["page"] == "2"


def test_repeated_query_keys_are_sent() -> None:
    sent: list[httpx.Request] = []
    http = _client(_answers(httpx.Response(200), sent=sent))
    http.get(URL, [("contracts", "contractor"), ("contracts", "permanent")])
    assert sent[0].url.params.get_list("contracts") == ["contractor", "permanent"]


def test_get_json_parses_or_reports_an_unexpected_format() -> None:
    assert _client(_answers(httpx.Response(200, json={"items": []}))).get_json(URL) == {"items": []}
    for answer in (httpx.Response(200, text="<html>"), httpx.Response(404)):
        with pytest.raises(SourceError) as error:
            _client(_answers(answer)).get_json(URL)
        assert error.value.kind == SourceErrorKind.UNEXPECTED_FORMAT


def test_delays_must_be_ordered() -> None:
    with pytest.raises(ValueError, match="min_delay_seconds"):
        PoliteHttpClient(min_delay_seconds=5, max_delay_seconds=1)


def test_closing_it_closes_its_connections() -> None:
    # The API builds new sources for every run: a client left open would hold its connections.
    own = PoliteHttpClient()
    own.close()
    assert own._client.is_closed
    given = httpx.Client(transport=httpx.MockTransport(_answers(httpx.Response(200))))
    PoliteHttpClient(client=given).close()
    assert given.is_closed


def test_post_json_sends_the_payload_and_parses_the_answer() -> None:
    sent: list[httpx.Request] = []
    http = _client(
        _answers(httpx.Response(200, json={"data": {"ok": True}}), sent=sent),
        headers={"Origin": "https://site.example.test"},
    )
    assert http.post_json(URL, {"query": "q", "variables": {"a": 1}}) == {"data": {"ok": True}}
    assert sent[0].method == "POST"
    assert json.loads(sent[0].content) == {"query": "q", "variables": {"a": 1}}
    assert sent[0].headers["origin"] == "https://site.example.test"
    assert sent[0].headers["user-agent"] == USER_AGENT


def test_post_json_is_paced_and_retried_like_a_get() -> None:
    sleeps: list[float] = []
    http = _client(
        _answers(httpx.Response(200), httpx.Response(429), httpx.Response(200, json={})),
        sleeps,
        min_delay_seconds=2,
        max_delay_seconds=2,
        retry_waits=(15.0, 60.0),
    )
    http.get(URL)
    assert http.post_json(URL, {}) == {}
    assert sleeps == [2.0, 15.0]  # spaced from the GET, then its refusal waited out


@pytest.mark.parametrize(
    "answer", [httpx.Response(404), httpx.Response(200, text="<html>not json</html>")]
)
def test_post_json_without_json_is_a_changed_answer(answer: httpx.Response) -> None:
    with pytest.raises(SourceError) as error:
        _client(_answers(answer)).post_json(URL, {})
    assert error.value.kind == SourceErrorKind.UNEXPECTED_FORMAT


# --- The proxy fallback -----------------------------------------------------


def _proxy_client(
    *responses: httpx.Response, sent: list[httpx.Request] | None = None
) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(_answers(*responses, sent=sent)))


def _sessions(*clients: httpx.Client) -> Callable[[], httpx.Client]:
    """The proxied clients a test's client opens, one per proxy session, in order."""
    left = iter(clients)

    def open_next() -> httpx.Client:
        client = next(left, None)
        if client is None:
            raise AssertionError("one proxy session more than the test expects")
        return client

    return open_next


def test_a_challenge_is_retried_through_the_proxy() -> None:
    direct: list[httpx.Request] = []
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(403, headers={"cf-mitigated": "challenge"}), sent=direct
        ),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"), sent=proxied)),
        proxy="http://proxy.test:8080",
    )
    assert http.get(URL).status_code == 200
    assert len(direct) == 1  # refused once, directly
    assert len(proxied) == 1  # then served through the proxy


def test_a_switch_to_the_proxy_says_why_and_when(caplog: pytest.LogCaptureFixture) -> None:
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(200, text="ok"),
            httpx.Response(403, headers={"cf-mitigated": "challenge"}),
        ),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"))),
        proxy="http://proxy.test:8080",
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        http.get(URL)
        http.get(URL)
    assert caplog.messages == [
        "site.example.test/jobs refused request 2 of the source's run (Cloudflare's check,"
        " HTTP 403): it and the later ones go through the proxy"
    ]


def test_the_rank_of_a_refused_request_counts_from_the_collection_start(
    caplog: pytest.LogCaptureFixture,
) -> None:
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(200, text="ok"), httpx.Response(401)),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"))),
        proxy="http://proxy.test:8080",
    )
    http.get(URL)
    http.start_collection()
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        http.get(URL)
    assert "refused request 1 of the source's run (HTTP 401)" in caplog.text


def test_a_401_is_retried_through_the_proxy() -> None:
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(401)),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"), sent=proxied)),
        proxy="http://proxy.test:8080",
    )
    assert http.get(URL).status_code == 200
    assert len(proxied) == 1


def test_a_blocked_request_without_a_proxy_is_an_access_denied() -> None:
    with pytest.raises(SourceError) as error:
        _client(_answers(httpx.Response(403))).get(URL)
    assert error.value.kind == SourceErrorKind.ACCESS_DENIED


def test_a_block_through_the_proxy_is_sent_once_more_on_a_fresh_session() -> None:
    """The proxy's address may be the one the site dislikes now: a fresh session, whose new
    connections a rotating proxy serves from another address, serves the request and the later
    ones; the session the site refused is closed."""
    first = _proxy_client(httpx.Response(403, headers={"cf-mitigated": "challenge"}))
    fresh: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403, headers={"cf-mitigated": "challenge"})),
        open_proxied_client=_sessions(
            first, _proxy_client(httpx.Response(200, text="ok"), sent=fresh)
        ),
        proxy="http://proxy.test:8080",
    )
    assert http.get(URL).status_code == 200
    assert http.get(URL).status_code == 200
    assert len(fresh) == 2
    assert first.is_closed


def test_a_block_through_both_proxy_sessions_is_an_access_denied() -> None:
    proxied: list[httpx.Request] = []
    fresh: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)),
        open_proxied_client=_sessions(
            _proxy_client(httpx.Response(403), sent=proxied),
            _proxy_client(httpx.Response(403), sent=fresh),
        ),
        proxy="http://proxy.test:8080",
    )
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind == SourceErrorKind.ACCESS_DENIED
    assert (len(proxied), len(fresh)) == (1, 1)  # one request each, no third session


def test_each_request_blocked_through_the_proxy_gets_a_fresh_session(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Later in the run too, once per request, and each is logged with its rank and the site's
    answer, never the proxy's address."""
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)),
        open_proxied_client=_sessions(
            _proxy_client(httpx.Response(200, text="ok"), httpx.Response(403)),
            _proxy_client(httpx.Response(200, text="ok"), httpx.Response(403)),
            _proxy_client(httpx.Response(200, text="ok")),
        ),
        proxy="http://operator:s3cret@proxy.test:8080",
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        assert http.get(URL).status_code == 200  # blocked directly, served through the proxy
        assert http.get(URL).status_code == 200  # blocked through it, served by a fresh session
        assert http.get(URL).status_code == 200  # and again, by a third
    assert caplog.messages[1:] == [
        "site.example.test/jobs refused request 3 of the source's run through the proxy"
        " (HTTP 403): it and the later ones go through a new proxy session",
        "site.example.test/jobs refused request 5 of the source's run through the proxy"
        " (HTTP 403): it and the later ones go through a new proxy session",
    ]
    assert "s3cret" not in caplog.text and "proxy.test" not in caplog.text


def test_the_proxy_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(PROXY_ENV, "http://proxy.test:8080")
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"), sent=proxied)),
    )
    assert http.get(URL).status_code == 200
    assert len(proxied) == 1


def test_the_proxied_client_is_built_from_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fallback client carries the proxy and never reads the environment on its own."""
    built: list[dict] = []
    real_client = httpx.Client

    def spy(**options: object) -> httpx.Client:
        built.append(dict(options))
        proxy = options.pop("proxy", None)
        answer = httpx.Response(200, text="ok") if proxy else httpx.Response(403)
        return real_client(transport=httpx.MockTransport(_answers(answer)), **options)

    monkeypatch.setattr("indijobhunter.sources.http.httpx.Client", spy)
    http = PoliteHttpClient(proxy="http://proxy.test:8080")
    assert http.get(URL).status_code == 200
    assert built[0].get("proxy") is None  # the direct client
    assert built[1]["proxy"] == "http://proxy.test:8080"  # the fallback client
    assert built[1]["trust_env"] is False


def test_a_fresh_proxied_client_is_built_from_the_proxy_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each new session carries the proxy and never reads the environment on its own, and
    closing the client closes the one in use."""
    built: list[dict] = []
    opened: list[httpx.Client] = []
    real_client = httpx.Client

    def spy(**options: object) -> httpx.Client:
        built.append(dict(options))
        proxy = options.pop("proxy", None)
        # direct: blocked; the first proxied session: blocked; the fresh one: served
        answer = httpx.Response(200, text="ok") if len(built) == 3 else httpx.Response(403)
        client = real_client(transport=httpx.MockTransport(_answers(answer)), **options)
        if proxy:
            opened.append(client)
        return client

    monkeypatch.setattr("indijobhunter.sources.http.httpx.Client", spy)
    http = PoliteHttpClient(proxy="http://proxy.test:8080")
    assert http.get(URL).status_code == 200
    assert [options.get("proxy") for options in built] == [
        None,
        "http://proxy.test:8080",
        "http://proxy.test:8080",
    ]
    assert all(options["trust_env"] is False for options in built)
    first, fresh = opened
    assert first.is_closed and not fresh.is_closed
    http.close()
    assert fresh.is_closed


def test_the_proxy_url_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"))),
        proxy="http://operator:s3cret@proxy.test:8080",
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        http.get(URL)
    assert "s3cret" not in caplog.text
    assert "proxy.test" not in caplog.text


def test_an_unusable_proxy_url_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    """The log and the error keep the proxy URL out, its address carrying the credentials."""
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)), proxy="ftp://operator:s3cret@proxy.test:21"
    )
    with (
        caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"),
        pytest.raises(SourceError) as error,
    ):
        http.get(URL)
    assert "s3cret" not in caplog.text
    assert "proxy.test" not in caplog.text
    assert "s3cret" not in str(error.value)
    assert "proxy.test" not in str(error.value)


def test_a_failure_through_the_proxy_never_names_the_proxy() -> None:
    """httpx and its transport may repeat the proxy's address in a failure's message: the error a
    run reports names only the failure's type."""

    def proxy_down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("cannot reach http://operator:s3cret@proxy.test:8080")

    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)),
        open_proxied_client=_sessions(httpx.Client(transport=httpx.MockTransport(proxy_down))),
        proxy="http://operator:s3cret@proxy.test:8080",
        sleep=lambda _: None,
    )
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind is SourceErrorKind.NETWORK
    assert "s3cret" not in str(error.value) and "proxy.test" not in str(error.value)
    assert "ConnectError" in str(error.value)


def test_a_client_can_turn_the_proxy_fallback_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """LinkedIn's signed-in search never sends its session through the proxy, whatever the
    environment names."""
    monkeypatch.setenv(PROXY_ENV, "http://proxy.test:8080")
    built: list[dict] = []
    real_client = httpx.Client

    def spy(**options: object) -> httpx.Client:
        built.append(dict(options))
        return real_client(**options)

    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403, headers={"cf-mitigated": "challenge"})),
        refusal_statuses=(999,),
        proxy_fallback=False,
    )
    monkeypatch.setattr("indijobhunter.sources.http.httpx.Client", spy)
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind is SourceErrorKind.ACCESS_DENIED
    assert built == []  # no client routed through the proxy


def test_closing_it_closes_the_proxied_client_too() -> None:
    proxied = _proxy_client(httpx.Response(200, text="ok"))
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)),
        open_proxied_client=_sessions(proxied),
        proxy="http://proxy.test:8080",
    )
    http.get(URL)  # switches to the proxied client
    http.close()
    assert proxied.is_closed


def test_a_block_after_a_retry_is_retried_through_the_proxy() -> None:
    """The fallback is checked on every answer, so a 403 that follows a retried 429 reaches it."""
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=httpx.Client(
            transport=httpx.MockTransport(
                _answers(httpx.Response(429), httpx.Response(403, headers={"cf-mitigated": "x"}))
            )
        ),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"), sent=proxied)),
        proxy="http://proxy.test:8080",
        sleep=lambda _: None,
    )
    assert http.get(URL).status_code == 200
    assert len(proxied) == 1


@pytest.mark.parametrize(
    ("refusal", "options"),
    [
        (httpx.Response(429), {}),
        (httpx.Response(999), {"refusal_statuses": (999,)}),
        (httpx.Response(303, headers={"location": "/authwall"}), {"redirect_is_refusal": True}),
    ],
)
def test_a_refusal_goes_through_the_proxy_at_its_third_time(
    refusal: httpx.Response, options: dict, caplog: pytest.LogCaptureFixture
) -> None:
    """Every source alike: a refusal for now is waited out twice, then the refused request goes
    through the proxy, and so do the next ones."""
    sleeps: list[float] = []
    direct: list[httpx.Request] = []
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(refusal, sent=direct),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200, text="ok"), sent=proxied)),
        proxy="http://proxy.test:8080",
        retry_waits=(15.0, 60.0),
        sleep=sleeps.append,
        **options,
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        assert http.get(URL).status_code == 200
        assert http.get(URL).status_code == 200
    assert REFUSALS_BEFORE_PROXY == 3
    assert (len(direct), len(proxied)) == (3, 2)
    assert sleeps == [15.0, 60.0, 0.0, 0.0]  # the two waits, then the pacing alone
    assert f"(HTTP {refusal.status_code}, 3 times in a row)" in caplog.text


def test_a_refusal_served_before_its_third_time_never_reaches_the_proxy() -> None:
    sleeps: list[float] = []
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(429), httpx.Response(429), httpx.Response(200)),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200), sent=proxied)),
        proxy="http://proxy.test:8080",
        retry_waits=(15.0, 60.0),
        sleep=sleeps.append,
    )
    assert http.get(URL).status_code == 200
    assert sleeps == [15.0, 60.0]
    assert proxied == []


def test_the_refusals_are_counted_per_request() -> None:
    """Two requests refused twice each, then served, never reach the proxy: the count starts
    again with each request."""
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200),
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200),
        ),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200), sent=proxied)),
        proxy="http://proxy.test:8080",
        sleep=lambda _: None,
    )
    assert http.get(URL).status_code == 200
    assert http.get(URL).status_code == 200
    assert proxied == []


def test_a_server_error_is_only_waited_out() -> None:
    """A 5xx is the site's own failure, which another address would not mend."""
    sleeps: list[float] = []
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(503), httpx.Response(503), httpx.Response(503), httpx.Response(200)
        ),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200), sent=proxied)),
        proxy="http://proxy.test:8080",
        sleep=sleeps.append,
    )
    assert http.get(URL).status_code == 200
    assert sleeps == [1.0, 2.0, 4.0]
    assert proxied == []


def test_another_answer_between_two_refusals_starts_the_count_again() -> None:
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429),
            httpx.Response(503),
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200),
        ),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(200), sent=proxied)),
        proxy="http://proxy.test:8080",
        retry_waits=(1.0, 2.0, 4.0, 8.0),
        sleep=lambda _: None,
    )
    assert http.get(URL).status_code == 200
    assert proxied == []  # two in a row at most


def test_a_client_with_the_fallback_waits_twice_at_least() -> None:
    """Fewer waits would fail a request before its refusal that goes through the proxy."""
    with pytest.raises(ValueError, match="waits 2 times at least"):
        PoliteHttpClient(retry_waits=(15.0,))
    PoliteHttpClient(retry_waits=(), proxy_fallback=False)  # LinkedIn's signed-in search


def test_a_refusal_without_a_proxy_is_waited_out_as_before() -> None:
    sleeps: list[float] = []
    http = _client(
        _answers(
            httpx.Response(429), httpx.Response(429), httpx.Response(429), httpx.Response(200)
        ),
        sleeps,
    )
    assert http.get(URL).status_code == 200
    assert sleeps == [1.0, 2.0, 4.0]


def test_a_refusal_through_both_proxy_sessions_is_waited_out() -> None:
    """The fresh session is tried once per request: a refusal of its address too is retried
    after the waits left, through it."""
    sleeps: list[float] = []
    proxied: list[httpx.Request] = []
    fresh: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(429)),
        open_proxied_client=_sessions(
            _proxy_client(httpx.Response(429), sent=proxied),
            _proxy_client(httpx.Response(429), httpx.Response(200, text="ok"), sent=fresh),
        ),
        proxy="http://proxy.test:8080",
        retry_waits=(15.0, 60.0, 90.0),
        sleep=sleeps.append,
    )
    assert http.get(URL).status_code == 200
    assert (len(proxied), len(fresh)) == (1, 2)
    assert sleeps == [15.0, 60.0, 0.0, 0.0, 90.0]  # two waits, the pacing of each session, a wait


def test_a_refusal_through_the_proxy_goes_to_a_fresh_session_at_once() -> None:
    """Once on the proxy, a refusal is of the proxy's address: another address is tried before
    any wait."""
    sleeps: list[float] = []
    fresh: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403)),
        open_proxied_client=_sessions(
            _proxy_client(httpx.Response(200), httpx.Response(429)),
            _proxy_client(httpx.Response(200, text="ok"), sent=fresh),
        ),
        proxy="http://proxy.test:8080",
        retry_waits=(15.0, 60.0),
        sleep=sleeps.append,
    )
    assert http.get(URL).status_code == 200  # blocked, served through the proxy
    sleeps.clear()
    assert http.get(URL).status_code == 200  # refused through the proxy, served by a fresh one
    assert len(fresh) == 1
    assert sleeps == [0.0, 0.0]  # the pacing only, never a retry wait


def test_a_failing_fresh_session_after_a_refusal_hands_back_to_the_direct_address() -> None:
    direct: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200, text="ok"),
            sent=direct,
        ),
        open_proxied_client=_sessions(_proxy_client(httpx.Response(429)), _failing_proxy([])),
        proxy="http://proxy.test:8080",
        sleep=lambda _: None,
    )
    assert http.get(URL).status_code == 200
    assert len(direct) == 4  # refused three times, then sent again once the proxy failed


def _failing_proxy(sent: list[httpx.Request]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        raise httpx.ProxyError("407 Proxy Authentication Required")

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_failing_proxy_after_a_refusal_hands_back_to_the_direct_waits(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A proxy out of credit or down must not cost the source more than the waits it replaced:
    the refused request is waited out on the direct address, and so are the next ones."""
    sleeps: list[float] = []
    direct: list[httpx.Request] = []
    proxied: list[httpx.Request] = []
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200, text="ok"),
            httpx.Response(200),
            sent=direct,
        ),
        open_proxied_client=_sessions(_failing_proxy(proxied)),
        proxy="http://operator:s3cret@proxy.test:8080",
        retry_waits=(15.0, 60.0, 90.0),
        sleep=sleeps.append,
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        assert http.get(URL).status_code == 200
        assert http.get(URL).status_code == 200
    assert len(proxied) == 1  # tried once, then left for the client's life
    # Refused three times, the retry the proxy failed, after 90 s, then the next request.
    assert len(direct) == 6
    assert 90.0 in sleeps
    assert "the proxy failed (ProxyError)" in caplog.text
    assert "s3cret" not in caplog.text and "proxy.test" not in caplog.text


def test_once_the_proxy_is_left_a_refusal_logs_no_switch(caplog: pytest.LogCaptureFixture) -> None:
    """The log is where a run's time and the proxy's traffic are read: it says a switch only when
    one happens."""
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200),
            httpx.Response(429),
            httpx.Response(200),
        ),
        open_proxied_client=_sessions(_failing_proxy([])),
        proxy="http://proxy.test:8080",
        sleep=lambda _: None,
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        http.get(URL)  # switches at the third refusal, the proxy fails, back to the direct address
        caplog.clear()
        http.get(URL)  # refused again: waited out, no proxy
    assert "go through the proxy" not in caplog.text
    assert "refused the request for now (HTTP 429), retried in" in caplog.text


def test_an_unusable_proxy_after_a_refusal_logs_no_switch(
    caplog: pytest.LogCaptureFixture,
) -> None:
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429), httpx.Response(429), httpx.Response(429), httpx.Response(200)
        ),
        proxy="ftp://proxy.test:21",
        sleep=lambda _: None,
    )
    with caplog.at_level(logging.INFO, logger="indijobhunter.sources.http"):
        http.get(URL)
    assert "go through the proxy" not in caplog.text
    assert "address is unusable" in caplog.text


def test_a_proxy_failing_later_hands_back_to_the_direct_address() -> None:
    """The proxy may run out of credit after serving some requests: the next ones go direct."""
    direct: list[httpx.Request] = []
    proxied: list[httpx.Request] = []
    served = iter([httpx.Response(200, text="ok")])

    def proxy_then_failing(request: httpx.Request) -> httpx.Response:
        proxied.append(request)
        answer = next(served, None)
        if answer is None:
            raise httpx.ConnectError("the proxy is down")
        return answer

    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200, text="ok"),
            sent=direct,
        ),
        open_proxied_client=_sessions(
            httpx.Client(transport=httpx.MockTransport(proxy_then_failing))
        ),
        proxy="http://proxy.test:8080",
        sleep=lambda _: None,
    )
    assert http.get(URL).status_code == 200  # refused three times, then served through the proxy
    assert http.get(URL).status_code == 200  # the proxy fails, the direct address serves it
    assert (len(direct), len(proxied)) == (4, 2)


def test_an_unusable_proxy_after_a_refusal_is_waited_out() -> None:
    sleeps: list[float] = []
    http = PoliteHttpClient(
        client=_proxy_client(
            httpx.Response(429), httpx.Response(429), httpx.Response(429), httpx.Response(200)
        ),
        proxy="ftp://proxy.test:21",
        retry_waits=(15.0, 60.0, 90.0),
        sleep=sleeps.append,
    )
    assert http.get(URL).status_code == 200
    assert sleeps == [15.0, 60.0, 90.0]


def test_a_failing_proxy_after_a_block_still_fails_the_request() -> None:
    """A blocked address has no other way: the proxy's failure is the request's."""
    http = PoliteHttpClient(
        client=_proxy_client(httpx.Response(403, headers={"cf-mitigated": "challenge"})),
        open_proxied_client=_sessions(_failing_proxy([])),
        proxy="http://proxy.test:8080",
    )
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind == SourceErrorKind.NETWORK


@pytest.mark.parametrize("proxy", ["not-a-url", "http://proxy.example:notaport", "http://[::1"])
def test_an_unusable_proxy_is_a_source_error(proxy: str) -> None:
    """A proxy URL the client cannot take must not escape as its own exception type: an unknown
    scheme or a `socks5://` without the extra is a ValueError, a malformed port or IPv6 literal an
    httpx.InvalidURL."""
    http = PoliteHttpClient(client=_proxy_client(httpx.Response(403)), proxy=proxy)
    with pytest.raises(SourceError) as error:
        http.get(URL)
    assert error.value.kind == SourceErrorKind.NETWORK
    assert "unusable" in str(error.value)


# A run that stops ----------------------------------------------------------------------------


def test_a_collection_whose_run_is_ending_sends_no_request() -> None:
    sent: list[httpx.Request] = []
    client = _client(_answers(httpx.Response(200), sent=sent))
    with reading_until_the_run_ends(lambda: True), pytest.raises(CollectionStopped):
        client.get(URL)
    assert sent == []


def test_a_collection_ends_at_its_next_request_once_its_run_is_ending() -> None:
    sent: list[httpx.Request] = []
    ending = False
    client = _client(_answers(httpx.Response(200), sent=sent))
    with reading_until_the_run_ends(lambda: ending):
        client.get(URL)
        ending = True
        with pytest.raises(CollectionStopped):
            client.get(URL)
    assert len(sent) == 1
    client.get(URL)  # out of a run, a source reads to its end
    assert len(sent) == 2


def test_a_wait_ends_within_a_second_of_its_run_ending(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pace between two requests and the waits after a refusal (a minute at most) never
    hold a stop: the wait looks at the run each second."""
    slept: list[float] = []
    ending = False

    def sleep(seconds: float) -> None:
        nonlocal ending
        slept.append(seconds)
        ending = len(slept) == 3  # the stop comes during the third second

    monkeypatch.setattr("indijobhunter.sources.base.time.sleep", sleep)
    with reading_until_the_run_ends(lambda: ending), pytest.raises(CollectionStopped):
        sleep_unless_the_run_ends(60)
    assert slept == [1.0, 1.0, 1.0]


def test_a_wait_out_of_a_run_sleeps_its_whole_length(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr("indijobhunter.sources.base.time.sleep", slept.append)
    sleep_unless_the_run_ends(2.5)
    assert slept == [1.0, 1.0, 0.5]


def test_every_source_waits_with_the_run_in_view() -> None:
    """A source module that kept `time.sleep` would hold a stop for its whole pace."""
    for name, spec in SOURCE_REGISTRY.items():
        # A factory is the source's class, or a function that builds it (LinkedIn's).
        source_class = (
            spec.factory
            if inspect.isclass(spec.factory)
            else get_type_hints(spec.factory)["return"]
        )
        defaults = inspect.signature(source_class).parameters
        assert defaults["sleep"].default is sleep_unless_the_run_ends, name
