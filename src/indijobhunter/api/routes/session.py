"""Session routes: signing in with the app's password, and signing out (api/auth.py).

The session lives in a cookie that the page's scripts cannot read (HttpOnly) and that a browser
sends with no request another site starts (SameSite=Strict); another page of the same site (a
subdomain, another port) is kept from acting in the user's name by api/same_origin.py. Over HTTPS
the cookie is sent over HTTPS only (Secure). The routes are `async`: they run on the event loop,
one at a time, so the counting of attempts never races.
"""

import time
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from indijobhunter.api.auth import SESSION_COOKIE, SESSION_DAYS
from indijobhunter.api.limits import EVERY_ADDRESS, address_of, network_of
from indijobhunter.api.models import INVALID, ErrorResponse, Responses
from indijobhunter.api.services import Services

router = APIRouter(tags=["session"])


class SignIn(BaseModel):
    """A sign-in: the app's password, as the user typed it."""

    password: str = Field(max_length=1024)


SIGN_IN_REFUSED: Responses = {
    401: {"model": ErrorResponse, "description": "Not the app's password."},
    429: {
        "model": ErrorResponse,
        "description": "Too many attempts, from this address or from every address together.",
    },
}


def _cookie_options(request: Request) -> dict[str, object]:
    # The scheme is the browser's: behind the interface's proxy, uvicorn reads it from the
    # forwarded headers. Over plain HTTP (a local start), a Secure cookie would not be kept.
    return {
        "path": "/",
        "httponly": True,
        "samesite": "strict",
        "secure": request.url.scheme == "https",
    }


@router.post("/session", status_code=204, responses=SIGN_IN_REFUSED | INVALID)
async def sign_in(body: SignIn, request: Request, response: Response, services: Services) -> None:
    """Sign in with the app's password: the answer sets the session's cookie, for 30 days."""
    # An attempt either limit refuses counts in neither: one address alone never uses up the
    # minute of every address, and the user's retries while others use it up spend none of theirs.
    now = time.monotonic()
    who = network_of(address_of(request))
    waits = [
        services.sign_in_attempts.seconds_before_next(who, now),
        services.sign_in_attempts_in_all.seconds_before_next(EVERY_ADDRESS, now),
    ]
    retry = max((wait for wait in waits if wait is not None), default=None)
    if retry is not None:
        raise HTTPException(
            429, "too many sign-in attempts, try again in a minute", {"Retry-After": str(retry)}
        )
    services.sign_in_attempts.seconds_to_wait(who, now)
    services.sign_in_attempts_in_all.seconds_to_wait(EVERY_ADDRESS, now)
    if not services.password.matches(body.password):
        raise HTTPException(401, "wrong password")
    response.set_cookie(
        SESSION_COOKIE,
        services.password.new_session(datetime.now(UTC)),
        max_age=SESSION_DAYS * 24 * 3600,
        **_cookie_options(request),  # type: ignore[arg-type]
    )


@router.delete("/session", status_code=204)
async def sign_out(request: Request, response: Response) -> None:
    """Sign this browser out: the answer removes its session's cookie."""
    response.delete_cookie(SESSION_COOKIE, **_cookie_options(request))  # type: ignore[arg-type]
