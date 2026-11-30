"""Limits of the API on requests: how many one address may send a minute (`RequestRateLimit`),
how many sign-ins it may try (`SIGN_IN_ATTEMPTS_PER_MINUTE`) and every address together
(`SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL`), and how large a body may be.
"""

import ipaddress
import time
from collections import defaultdict, deque

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

# Requests one address may send a minute (`RequestRateLimit`).
REQUESTS_PER_MINUTE = 120
# Sign-ins one address may try a minute (routes/session.py): guessing the password stays hopeless.
SIGN_IN_ATTEMPTS_PER_MINUTE = 5
# Sign-ins every address together may try a minute, so the pace of guessing holds whatever address
# a request claims: where the interface's nginx trusts the forwarded address of every private
# peer (a local install on Docker Desktop, which a page of any site reaches through DNS
# rebinding), a caller can name a new address at each attempt (docs/security.md). The app has one
# user, who signs in a few times a month: while four addresses or more guess at once, every new
# sign-in is refused, the sessions already open going on.
SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL = 20
# The key `SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL` counts under, in a window of its own.
EVERY_ADDRESS = "every address"
# The largest body a request may send: a sign-in holds a password of 1,024 characters at most, and
# every other body a whole profile at most, a few tens of kilobytes. The LinkedIn import, which
# carries a PDF, sets its own (routes/parameters.py).
MAX_SIGN_IN_BODY_BYTES = 4_096
MAX_BODY_BYTES = 256_000


# Addresses kept before the idle ones are dropped: a sweep costs one pass over the map.
_ADDRESSES_BEFORE_SWEEP = 1024


class PerMinuteWindow:
    """At most `per_minute` events per address over any minute, kept in the process (one API
    process serves the app). Behind a reverse proxy, uvicorn must trust the proxy's forwarded
    address (`FORWARDED_ALLOW_IPS`, set in the image), or every request shares the proxy's."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._seen: defaultdict[str, deque[float]] = defaultdict(deque)

    def _forget_idle_addresses(self, now: float) -> None:
        """Drop the addresses quiet for a minute, so the map does not grow for the life of the
        process with every address that ever called."""
        for address in [a for a, seen in self._seen.items() if not seen or now - seen[-1] >= 60]:
            del self._seen[address]

    def seconds_to_wait(self, address: str, now: float) -> int | None:
        """Count an event of `address` at `now` (`time.monotonic()`) and return None, or, when the
        minute's events are used up, the seconds until the next one is allowed (not counted)."""
        wait = self.seconds_before_next(address, now)
        if wait is None:
            self._seen[address].append(now)
        return wait

    def seconds_before_next(self, address: str, now: float) -> int | None:
        """None when an event of `address` at `now` is allowed, else the seconds until one is;
        nothing is counted, for an event that another limit may still refuse."""
        if len(self._seen) >= _ADDRESSES_BEFORE_SWEEP:
            self._forget_idle_addresses(now)
        seen = self._seen[address]
        while seen and now - seen[0] >= 60:
            seen.popleft()
        if len(seen) >= self.per_minute:
            return max(1, int(60 - (now - seen[0])))
        return None


def address_of(request: Request) -> str:
    """The address a request comes from, as uvicorn gives it (the forwarded one behind a proxy)."""
    return request.client.host if request.client is not None else "unknown"


def network_of(address: str) -> str:
    """Who tries a sign-in: the address itself for IPv4, its /64 for IPv6, where one machine
    commonly holds the whole /64 and could take a new address at each attempt."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if parsed.version == 6:
        return str(ipaddress.ip_network(f"{parsed}/64", strict=False))
    return address


class RequestRateLimit:
    """At most `per_minute` requests per address over any minute (`PerMinuteWindow`); beyond,
    `429`."""

    def __init__(self, app: ASGIApp, per_minute: int) -> None:
        self.app = app
        self.window = PerMinuteWindow(per_minute)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        retry = self.window.seconds_to_wait(address_of(Request(scope)), time.monotonic())
        if retry is not None:
            response: Response = JSONResponse(
                {"detail": "too many requests, slow down"},
                status_code=429,
                headers={"Retry-After": str(retry)},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
