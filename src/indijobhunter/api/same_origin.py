"""Writes from the interface's own page only: a browser sends the session's cookie with a request
another page of the same site makes (another subdomain, another port of localhost), as SameSite
looks at the site, not the origin. So every request that may change something (any method but
GET, HEAD and OPTIONS) is refused with `403` when the browser says it comes from elsewhere.

The browser says so in `Sec-Fetch-Site`, which every current browser sends; failing it, in
`Origin`, compared with the address the request was sent to (`Host`, kept by the proxies). A
request with neither comes from no browser, and carries no cookie a browser would add by itself.
"""

from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope["headers"]:
        if key == name:
            return str(value.decode("latin-1"))
    return None


def comes_from_elsewhere(scope: Scope) -> bool:
    """Whether the browser says the request comes from another page than the app's own."""
    fetch_site = _header(scope, b"sec-fetch-site")
    if fetch_site is not None:
        return fetch_site != "same-origin"
    origin = _header(scope, b"origin")
    if origin is None:
        return False
    return urlsplit(origin).netloc != _header(scope, b"host")


class SameOriginWrites:
    """Refuses, with `403`, a request that may change something when a browser sends it from
    another page than the interface's (an ASGI middleware)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        writes = scope["type"] == "http" and scope["method"] not in READ_METHODS
        if writes and comes_from_elsewhere(scope):
            response = JSONResponse({"detail": "refused from another page"}, status_code=403)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
