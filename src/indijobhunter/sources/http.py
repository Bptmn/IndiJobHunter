"""Polite HTTP client that source modules call to read their site.

One client per source: it spaces the requests of a collection, retries the answers that mean
"not now" (HTTP 429, 5xx and any status the site uses to refuse) and the network failures that a
moment may cure (a timeout, a reset connection), logging each retry, and turns every failure into a
`SourceError` the graph understands. What is specific to a site (its URLs,
parameters, refusal statuses, delays) is passed in by the module; nothing here knows any site.
Its connections stay open until `close`, which the source calls from its own `close` once its
run ends.

One thing is shared by every source because it is not specific to a site: when the operator set
`HTTP_PROXY` (their own proxy, in `.env`), a request the site refuses with Cloudflare's check or
an access refusal (HTTP 401 or 403) is retried through that proxy, on a second client routed
through it, which serves the source's later requests of the run. When the site refuses the proxy's
address too, a fresh client opens new connections, which a rotating proxy serves from another
address, and sends the request once more. A request the site refuses for now (HTTP 429, a status
or a redirect its module counts as a refusal) is waited out, and sent through the proxy too once
refused a third time in a row. The rule is the same for every source: every client gets the
fallback unless its module turns it off (LinkedIn's signed-in search, whose session never leaves
the machine's address), and nothing is paid for until the site refuses the machine's address.
The proxy URL is never logged nor put in an error, as it carries the provider's credentials.
"""

import logging
import os
import random
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.base import (
    USER_AGENT,
    SourceError,
    raise_if_the_run_is_ending,
    sleep_unless_the_run_ends,
)

# Query parameters as pairs (a key may repeat), or as a mapping.
QueryPairs = list[tuple[str, str | int | float | bool | None]]
QueryParams = Mapping[str, str | int] | QueryPairs

# The variable naming the proxy a blocked request is retried through, set by the operator in
# `.env` and in Dokploy (`sources/upwork.py` reads it for the same reason, its own client).
PROXY_ENV = "HTTP_PROXY"

# A request the site refuses for now this many times in a row on the machine's address goes
# through the proxy, when there is one: two waits first, as a site that slows a reader down a few
# times a run serves it again a moment later, then the proxy, so a lasting limit on the address no
# longer fails the request.
REFUSALS_BEFORE_PROXY = 3

# The network failures a moment may cure, retried like a 5xx: a timeout, a connection refused or
# reset, a server that hung up mid-answer. Not an unsupported scheme, too many redirects, an
# undecodable body or a proxy's own refusal (its login), which a retry would only repeat.
_PASSING_FAILURES = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)

logger = logging.getLogger(__name__)


# Marks the log record of a request the client sends again (the site refused it for now, or it
# failed a moment): the server's logs keep it, the CLI leaves it out of the terminal, as a site
# that asks a reader to slow down a few times a run is the usual pace of reading it, not a failure.
RETRY_LOG_FIELD = "retried"


class PoliteHttpClient:
    """GET requests, and a site's own API called by POST, paced, retried and translated into
    `SourceError`s for one source.

    - Pacing: every request of a collection but the first waits a random delay between
      `min_delay_seconds` and `max_delay_seconds` (equal bounds give a fixed delay); call
      `start_collection` when a collection begins.
    - Retries: HTTP 429, 5xx, a status in `refusal_statuses` and, with `redirect_is_refusal`,
      a redirect (often a sign-in wall) are retried after each wait of `retry_waits`, each
      retry logged with the page (its host and path, never its query) and the status. A refused
      answer's numeric `Retry-After` lengthens a wait up to the longest of `retry_waits`, so the
      site's own figure is honoured within the module's bounds. A passing network failure (a
      timeout, a reset connection) is retried after the same waits, logged with its type.
    - Errors: a network failure or a refusal that outlasts the retries is `NETWORK`, HTTP 401 or
      403 is `ACCESS_DENIED`, another 4xx is `UNEXPECTED_FORMAT`. HTTP 404 is not an error:
      `get` returns None (an offer removed since it was listed).
    - Proxy: with `proxy` given (or `HTTP_PROXY` in the environment), a request refused with
      Cloudflare's check or HTTP 401 or 403 is retried through the proxy at once, on a second
      client routed through it, which then serves every later request until `close`. So is a
      request refused for now (HTTP 429, a status in `refusal_statuses`, a refusal redirect) for
      the `REFUSALS_BEFORE_PROXY`th time in a row, after the waits before it (so a client with the
      fallback gives two waits at least, which it checks); a 5xx, the site's own
      failure, is only waited out, and a proxy that fails after such a switch (out of credit,
      down, its login refused, an address the client cannot take) sends the client back to the
      direct address and its waits until `close`. A request the site refuses either way through
      the proxy is sent once more through a fresh proxied client, whose new connections a
      rotating proxy serves from another address, and which serves the later requests; then the
      usual rules apply (a block fails the request, a refusal is waited out). The switch and each
      fresh proxied client are logged with the page, the request's rank since
      `start_collection` and how it was refused; the return with the type of the proxy's failure.
      `proxy_fallback=False` turns the fallback off, whatever the environment says.
    """

    def __init__(
        self,
        *,
        min_delay_seconds: float = 0.0,
        max_delay_seconds: float = 0.0,
        retry_waits: tuple[float, ...] = (1.0, 2.0, 4.0),
        refusal_statuses: tuple[int, ...] = (),
        redirect_is_refusal: bool = False,
        proxy_fallback: bool = True,
        headers: Mapping[str, str] | None = None,
        timeout_seconds: float = 30.0,
        proxy: str | None = None,
        client: httpx.Client | None = None,
        open_proxied_client: Callable[[], httpx.Client] | None = None,
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,
        uniform: Callable[[float, float], float] = random.uniform,
    ) -> None:
        if min_delay_seconds > max_delay_seconds:
            raise ValueError("min_delay_seconds must not exceed max_delay_seconds")
        if proxy_fallback and len(retry_waits) < REFUSALS_BEFORE_PROXY - 1:
            # Fewer waits would fail the request before its refusal that goes through the proxy.
            raise ValueError(
                f"a client with the proxy fallback waits {REFUSALS_BEFORE_PROXY - 1} times at least"
            )
        self._delays = (min_delay_seconds, max_delay_seconds)
        self._retry_waits = retry_waits
        self._refusal_statuses = frozenset({429, *refusal_statuses})
        self._redirect_is_refusal = redirect_is_refusal
        self._headers = {"User-Agent": USER_AGENT, **(headers or {})}
        self._proxy = (proxy or os.environ.get(PROXY_ENV) or None) if proxy_fallback else None
        # Trusting the environment would make httpx route every request through the proxy it
        # finds there, the ones a direct address serves included: the proxy is the fallback below,
        # not the default.
        self._client_options: dict[str, Any] = {
            "timeout": timeout_seconds,
            "follow_redirects": not redirect_is_refusal,
            "trust_env": False,
        }
        self._direct_client = client or httpx.Client(**self._client_options)
        self._client = self._direct_client  # the direct client, or the proxied one once switched
        # Each call opens a new client routed through the proxy: a new session, with connections
        # of its own (a test passes clients that answer as the site would through it).
        self._open_proxied_client = open_proxied_client or self._new_proxied_client
        self._proxied_client: httpx.Client | None = None  # opened on fallback
        self._sleep = sleep
        self._uniform = uniform
        self._has_sent_a_request = False
        # The requests since the collection started, retries and detail pages included: the log
        # of a switch to the proxy says how far the site served the address first.
        self._requests_sent = 0
        self._using_proxy = False
        # Switched for a refusal for now, not a block: the direct address still serves the
        # source, so a failing proxy hands back to it.
        self._switched_on_refusal = False
        self._proxy_left = False  # it did, for the client's life
        # A fresh proxied client was opened for the request being sent: once per request.
        self._proxy_renewed_for_request = False
        # The refusals for now the request being sent met in a row on the direct address.
        self._refusals_for_request = 0

    def start_collection(self) -> None:
        """Begin a collection: its first request is sent without waiting."""
        self._has_sent_a_request = False
        self._requests_sent = 0

    def get(self, url: str, params: QueryParams | None = None) -> httpx.Response | None:
        """GET `url`: the response, or None when the page does not exist (HTTP 404)."""
        return self._send("GET", url, params, None)

    def post_json(self, url: str, payload: Any) -> Any:
        """POST `payload` as JSON to `url` (a site's own API, such as a GraphQL endpoint) and
        parse the JSON it answers; a missing endpoint or a non-JSON answer is an error."""
        return _json_of(self._send("POST", url, None, payload), url)

    def _send(
        self, method: str, url: str, params: QueryParams | None, payload: Any
    ) -> httpx.Response | None:
        """One request with the client's pacing, retries and proxy fallback: the response, or
        None when the page does not exist (HTTP 404)."""
        self._wait_before_request()
        self._proxy_renewed_for_request = False
        self._refusals_for_request = 0
        for attempt in range(len(self._retry_waits) + 1):
            # Each request, a retry too, is sent only while the run goes on: a stop asked during a
            # collection ends it at its next request or wait (`sleep_unless_the_run_ends`).
            raise_if_the_run_is_ending()
            try:
                response = self._request_with_proxy_fallback(method, url, params, payload)
            except SourceError as error:
                failure = error.__cause__
                if not isinstance(failure, _PASSING_FAILURES) or attempt == len(self._retry_waits):
                    raise
                self._refusals_for_request = 0  # a failure between two refusals breaks the row
                wait = self._retry_waits[attempt]
                # A read timeout or a reset connection on page 70 of a long collection must not
                # lose the pages read before it: a moment later, the site usually answers.
                logger.warning(
                    "%s failed (%s), retried in %.0f s",
                    _page_of(url),
                    type(failure).__name__,
                    wait,
                    extra={RETRY_LOG_FIELD: True},
                )
                self._sleep(wait)
                continue
            status = response.status_code
            if self._is_refusal(response):
                if attempt < len(self._retry_waits):
                    wait = self._wait_after(response, attempt)
                    # Logged, as a site that refuses for a while makes a collection slow without
                    # failing it: the log shows where its time went.
                    logger.warning(
                        "%s%s refused the request for now (HTTP %d), retried in %.0f s",
                        response.url.host,
                        response.url.path,
                        status,
                        wait,
                        extra={RETRY_LOG_FIELD: True},
                    )
                    self._sleep(wait)
                    continue
                raise SourceError(SourceErrorKind.NETWORK, f"HTTP {status} after retries")
            if status == 404:
                return None
            if status in (401, 403):
                raise SourceError(SourceErrorKind.ACCESS_DENIED, f"HTTP {status}")
            if status >= 400:
                raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, f"HTTP {status}")
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def _request_with_proxy_fallback(
        self, method: str, url: str, params: QueryParams | None, payload: Any
    ) -> httpx.Response:
        """One request, sent again through the proxy when the site refuses the address, and once
        more through a fresh proxy session when it refuses the proxy's address too."""
        response = self._request_once(method, url, params, payload)
        if not self._using_proxy:
            # In a row: another answer between two refusals (a 5xx) starts the count again.
            refused = self._is_refusal_for_now(response)
            self._refusals_for_request = self._refusals_for_request + 1 if refused else 0
        if not self._proxy or self._proxy_left or not self._proxy_may_get_past(response):
            return response
        if not self._using_proxy:
            # Cloudflare's challenge, an access refusal, or the third refusal for now in a row:
            # the address may be what the site dislikes. The log says how the site refused and
            # how many requests it served before, only once the proxy is in place: an unusable
            # address after a refusal for now leaves it.
            why = self._why_refused(response)  # told apart before the switch
            if not self._switch_to_proxy(on_refusal=not self._is_blocked(response)):
                return response
            logger.info(
                "%s%s refused request %d of the source's run (%s): it and the later ones go "
                "through the proxy",
                response.url.host,
                response.url.path,
                self._requests_sent,
                why,
            )
            self._wait_before_request()  # the retry is a request of the collection too
            response = self._request_once(method, url, params, payload)
            # Served, or the proxy failed and the direct client sent it again (`_leave_proxy`).
            if self._client is self._direct_client or not self._proxy_may_get_past(response):
                return response
        if self._proxy_renewed_for_request:
            return response
        # The site refuses the proxy's address too, at the switch or later in the run. A fresh
        # session opens new connections, which a rotating proxy serves from another address:
        # once per request, then the usual rules apply (a block fails it, a refusal is waited
        # out). The refused answer is small, so the attempt costs little of the proxy's traffic.
        self._renew_proxy_session()
        logger.info(
            "%s%s refused request %d of the source's run through the proxy (%s): it and the "
            "later ones go through a new proxy session",
            response.url.host,
            response.url.path,
            self._requests_sent,
            self._why_refused(response),
        )
        self._wait_before_request()
        return self._request_once(method, url, params, payload)

    def _wait_after(self, response: httpx.Response, attempt: int) -> float:
        """The wait before retrying a refused answer: the module's wait for this attempt, longer
        when the site's `Retry-After` asks for more, never past the module's longest wait."""
        wait = self._retry_waits[attempt]
        retry_after = response.headers.get("retry-after", "").strip()
        # A number of seconds only: the date form would need the machine's clock to agree with
        # the site's, and the module's own wait is a sound default.
        if retry_after.isdigit():
            return max(wait, min(float(retry_after), max(self._retry_waits)))
        return wait

    def close(self) -> None:
        """Close the HTTP clients and their connections: the API builds new sources for every
        run, so a client left open would hold its connections for the life of the process."""
        self._direct_client.close()
        if self._proxied_client is not None:
            self._proxied_client.close()

    def get_json(self, url: str, params: QueryParams | None = None) -> Any:
        """GET `url` and parse its JSON; a missing page or a non-JSON answer is an error."""
        return _json_of(self.get(url, params), url)

    def _request_once(
        self, method: str, url: str, params: QueryParams | None, payload: Any
    ) -> httpx.Response:
        # RequestError covers the transport, too many redirects and an undecodable body;
        # InvalidURL is raised before any request. A source raises only SourceError.
        self._requests_sent += 1
        try:
            return self._client.request(
                method, url, params=params, json=payload, headers=self._headers
            )
        except (httpx.RequestError, httpx.InvalidURL) as exc:
            if self._using_proxy and self._switched_on_refusal:
                # The proxy fails, not the site, which only rate-limited the direct address: the
                # request goes there again, and its refusals are waited out as without a proxy.
                self._leave_proxy(type(exc).__name__)
                return self._request_once(method, url, params, payload)
            # Through the proxy, only the failure's type: httpx and its transport may name the
            # proxy's address, credentials included, in their messages.
            reason = (
                f"request through the proxy failed ({type(exc).__name__})"
                if self._using_proxy
                else f"request failed: {exc}"
            )
            raise SourceError(SourceErrorKind.NETWORK, reason) from exc

    def _switch_to_proxy(self, *, on_refusal: bool) -> bool:
        """Send the requests through a client routed through the proxy, and say whether they
        are. The client that switched stays on the proxy until it is closed (one client serves a
        source for one run), unless the proxy fails after a switch `on_refusal`. A blocked
        request has no other way, so an unusable proxy address fails the source; a refused one is
        waited out, the direct client being kept for it."""
        if self._proxied_client is None:
            try:
                self._proxied_client = self._open_proxied_client()
            # A proxy address the client cannot take (an unknown scheme, `socks5://` without
            # httpx's `socks` extra, a malformed port or IPv6 literal) must not escape as its own
            # exception type: InvalidURL is not a ValueError. The cause is not logged as it comes,
            # httpx repeating the proxy URL (host and user) in some of its messages.
            except (ImportError, ValueError, httpx.InvalidURL) as exc:
                logger.warning("the %s address is unusable (%s)", PROXY_ENV, type(exc).__name__)
                if on_refusal:
                    self._proxy_left = True
                    return False
                raise SourceError(SourceErrorKind.NETWORK, "the proxy address is unusable") from exc
        self._client = self._proxied_client
        self._using_proxy = True
        self._switched_on_refusal = on_refusal
        return True

    def _renew_proxy_session(self) -> None:
        """Replace the proxied client with a new one, whose connections a rotating proxy serves
        from another address; the old one is closed, its kept-alive connections with it."""
        if self._proxied_client is not None:
            self._proxied_client.close()
        self._proxied_client = self._client = self._open_proxied_client()
        self._proxy_renewed_for_request = True

    def _new_proxied_client(self) -> httpx.Client:
        """A client routed through the proxy, with the direct client's options."""
        return httpx.Client(proxy=self._proxy, **self._client_options)

    def _leave_proxy(self, why: str) -> None:
        """Back to the direct client for the client's life, after the proxy failed."""
        logger.warning(
            "the proxy failed (%s): the source's requests go back to the direct address and its "
            "waits",
            why,
        )
        self._client = self._direct_client
        self._using_proxy = False
        self._proxy_left = True

    def _wait_before_request(self) -> None:
        if self._has_sent_a_request:
            self._sleep(self._uniform(*self._delays))
        self._has_sent_a_request = True

    def _is_refusal(self, response: httpx.Response) -> bool:
        return (
            response.status_code in self._refusal_statuses
            or response.status_code >= 500
            or (self._redirect_is_refusal and response.is_redirect)
        )

    def _is_blocked(self, response: httpx.Response) -> bool:
        """Whether the site refused the request in a way only a proxy may get past: Cloudflare's
        challenge, or an access refusal."""
        return bool(response.headers.get("cf-mitigated")) or response.status_code in (401, 403)

    def _is_refusal_for_now(self, response: httpx.Response) -> bool:
        """Whether the site refused the request for now (HTTP 429, a status in
        `refusal_statuses` such as LinkedIn's 999, a refusal redirect): never a 5xx, which is the
        site's own failure and another address would not mend."""
        return response.status_code in self._refusal_statuses or (
            self._redirect_is_refusal and response.is_redirect
        )

    def _proxy_may_get_past(self, response: httpx.Response) -> bool:
        """Whether another address may get past how the site refused the request: a block at
        once, a refusal for now at its `REFUSALS_BEFORE_PROXY`th time in a row on the direct
        address, or at once through the proxy, whose address a fresh session changes."""
        if self._is_blocked(response):
            return True
        if not self._is_refusal_for_now(response):
            return False
        return self._using_proxy or self._refusals_for_request >= REFUSALS_BEFORE_PROXY

    def _why_refused(self, response: httpx.Response) -> str:
        """How the site refused a request, for the log of a switch: Cloudflare's check, the
        bare status of a block, or the status of a refusal for now and how often it came."""
        if self._is_blocked(response) or self._using_proxy:
            return _why_blocked(response)
        return f"HTTP {response.status_code}, {self._refusals_for_request} times in a row"


def _json_of(response: httpx.Response | None, url: str) -> Any:
    """The JSON of an answer; a missing page or a non-JSON answer is the site's changed answer."""
    if response is None:
        raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, f"HTTP 404 for {url}")
    try:
        return response.json()
    except ValueError as exc:
        raise SourceError(SourceErrorKind.UNEXPECTED_FORMAT, "response is not JSON") from exc


def _page_of(url: str) -> str:
    """The host and path of `url`, for a log line: never its query, which may carry a search."""
    parsed = httpx.URL(url)
    return f"{parsed.host}{parsed.path}"


def _why_blocked(response: httpx.Response) -> str:
    """How the site refused a request: Cloudflare's check (its `cf-mitigated` header) or the bare
    status."""
    if response.headers.get("cf-mitigated"):
        return f"Cloudflare's check, HTTP {response.status_code}"
    return f"HTTP {response.status_code}"
