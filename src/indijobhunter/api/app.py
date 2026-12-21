"""The FastAPI application: routers, error responses, the session every route but signing in and
out requires, writes from the interface's own page only, the security headers, and while the
application is up, its background tasks: the daily-run scheduler, the morning health report,
the offers' retention and, on a demo, its hourly reset. At start, it takes up the runs a restart
cut short; before it stops, it pauses the runs going, for the next process to take them up
(docs/api.md, "Restarts")."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from indijobhunter import __version__
from indijobhunter.api.limits import MAX_BODY_BYTES, MAX_SIGN_IN_BODY_BYTES, RequestRateLimit
from indijobhunter.api.models import ConfigErrorResponse, ErrorResponse, LLMErrorResponse
from indijobhunter.api.offer_deletion import RunGoingError
from indijobhunter.api.routes import (
    cities,
    inbox,
    onboarding,
    parameters,
    runs,
    session,
    sources,
    step_models,
    tailored_cv,
    user,
)
from indijobhunter.api.run_manager import (
    RunAlreadyActiveError,
    RunAlreadyOverError,
    RunNotFoundError,
)
from indijobhunter.api.same_origin import SameOriginWrites
from indijobhunter.api.services import ApiServices, require_session
from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.parameter_store import ProfileNotFoundError
from indijobhunter.llm.client import AccountRefusal, LLMStepError
from indijobhunter.runner import RunnerError

# What an invalid request's answer names as validated (`ConfigErrorResponse.source`).
INVALID_REQUEST_SOURCE = Path("request")
# The answers are JSON for the interface, never a page.
SECURITY_HEADERS = [
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"cache-control", b"no-store"),  # answers hold the user's data
]


class SecurityHeaders:
    """Adds `SECURITY_HEADERS` to every answer (an ASGI middleware, so streams are untouched)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *SECURITY_HEADERS]
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _answer_internal_error(_: Request, __: Exception) -> PlainTextResponse:
    # Starlette sends an unexpected error's answer from its outermost layer, outside
    # `SecurityHeaders`, so this answer carries the headers itself; never the error's detail.
    headers = {name.decode(): value.decode() for name, value in SECURITY_HEADERS}
    return PlainTextResponse("Internal Server Error", status_code=500, headers=headers)


def _error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(ErrorResponse(detail=detail).model_dump(), status_code=status_code)


def _answer_config_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ConfigError)
    body = ConfigErrorResponse(detail=str(exc), source=exc.source.name, issues=exc.issues)
    return JSONResponse(body.model_dump(), status_code=422)


def _answer_invalid_request(request: Request, exc: Exception) -> JSONResponse:
    # Answered as invalid parameters are, field by field (`validate_config_data`), so every `422`
    # has one shape. Without the values sent (FastAPI's own answer repeats them): a password is
    # never sent back, and a value JSON cannot carry (a lone surrogate) never breaks the answer.
    assert isinstance(exc, RequestValidationError)
    issues = []
    for error in exc.errors():
        where, *path = error["loc"]  # where: body, query, path...
        issues.append(
            ConfigIssue(
                field=".".join(str(part) for part in path) or str(where),
                message=error["msg"].removeprefix("Value error, "),
            )
        )
    return _answer_config_error(request, ConfigError(INVALID_REQUEST_SOURCE, issues))


def _answer_not_found(_: Request, exc: Exception) -> JSONResponse:
    return _error(404, str(exc))


def _answer_conflict(_: Request, exc: Exception) -> JSONResponse:
    return _error(409, str(exc))


_ACCOUNT_REFUSAL_TEXTS = {
    AccountRefusal.KEY_REFUSED: "the model provider refused the app's API key",
    AccountRefusal.CREDITS_EXHAUSTED: "the model provider's account lacks credit for the call",
}


def _answer_llm_step_failure(_: Request, exc: Exception) -> JSONResponse:
    # A fixed text: the error wraps the provider's answer or the model's own output, which the
    # client logged with each attempt (docs/security.md). Failed attempts are billed too.
    assert isinstance(exc, LLMStepError)
    refusal = exc.account_refusal
    failure = _ACCOUNT_REFUSAL_TEXTS[refusal] if refusal else f"the LLM step {exc.step} failed"
    spent = sum(cost.cost_usd or 0.0 for cost in exc.costs)
    body = LLMErrorResponse(detail=f"{failure} (cost ${spent:.4f})", account_refusal=refusal)
    return JSONResponse(body.model_dump(mode="json"), status_code=502)


def create_app(services: ApiServices, requests_per_minute: int | None = None) -> FastAPI:
    """The API over `services` (the app's password, origin of the parameters, run manager, LLM
    builder).

    It is served behind the interface's address (its proxy sends it `/api/`), so a browser calls
    it from that one origin and no other is allowed: no CORS policy, and a write a browser sends
    from another page is refused (api/same_origin.py). `requests_per_minute` limits each address.
    Every route but signing in and out needs the session of the app's password, except on a demo.
    Every answer carries the security headers, and the interactive documentation is off: the
    interface's types come from the committed `openapi.json` (`indijobhunter openapi`).
    """

    @asynccontextmanager
    async def run_background_tasks_while_up(_: FastAPI) -> AsyncIterator[None]:
        # First the runs the last process left, so the daily runs' first check sees them going.
        if services.run_recovery is not None:
            await asyncio.to_thread(services.run_recovery.take_up_unfinished_runs)
        tasks = (
            services.scheduler,
            services.health_reporter,
            services.offer_retention,
            services.demo_reset,
        )
        background = [task for task in tasks if task]
        for task in background:
            task.start()
        try:
            yield
        finally:
            for task in background:
                task.stop()
            # Uvicorn gets here on SIGTERM, once it stopped taking requests (a redeployment).
            await asyncio.to_thread(services.runs.pause_runs_for_restart)

    app = FastAPI(
        title="IndiJobHunter API",
        summary="Parameters, keywords, runs and results of the freelance-mission watch agent.",
        version=__version__,
        lifespan=run_background_tasks_while_up,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.services = services
    app.add_middleware(SameOriginWrites)
    if requests_per_minute is not None:
        app.add_middleware(RequestRateLimit, per_minute=requests_per_minute)
    # Added last, so it wraps everything else: rate-limit and other-page refusals too.
    app.add_middleware(SecurityHeaders)
    app.add_exception_handler(Exception, _answer_internal_error)
    app.add_exception_handler(RequestValidationError, _answer_invalid_request)
    app.add_exception_handler(ConfigError, _answer_config_error)
    app.add_exception_handler(ProfileNotFoundError, _answer_not_found)
    app.add_exception_handler(RunNotFoundError, _answer_not_found)
    app.add_exception_handler(RunAlreadyActiveError, _answer_conflict)
    app.add_exception_handler(RunGoingError, _answer_conflict)
    app.add_exception_handler(RunAlreadyOverError, _answer_conflict)
    app.add_exception_handler(RunnerError, _answer_conflict)
    app.add_exception_handler(LLMStepError, _answer_llm_step_failure)
    # A body past its limit is refused with `413` as its bytes arrive, before it is held whole.
    app.include_router(session.router, max_body_size=MAX_SIGN_IN_BODY_BYTES)
    for module in (
        parameters,
        onboarding,
        runs,
        inbox,
        tailored_cv,
        user,
        sources,
        step_models,
        cities,
    ):
        app.include_router(
            module.router, dependencies=[Depends(require_session)], max_body_size=MAX_BODY_BYTES
        )
    return app
