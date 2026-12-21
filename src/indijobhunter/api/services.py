"""What the API routes work with, built once by `create_app` and reached through dependencies:
the services, the session every route but signing in and out requires, what a demo refuses, and
the parameters."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from indijobhunter.api.auth import SESSION_COOKIE, AppPassword
from indijobhunter.api.demo import DemoReset
from indijobhunter.api.health_report import HealthReporter
from indijobhunter.api.limits import (
    SIGN_IN_ATTEMPTS_PER_MINUTE,
    SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL,
    PerMinuteWindow,
)
from indijobhunter.api.offer_retention import OfferRetention
from indijobhunter.api.run_manager import RunManager
from indijobhunter.api.run_recovery import RunRecovery
from indijobhunter.api.scheduler import DailyRunScheduler
from indijobhunter.config.parameter_store import ParameterStore
from indijobhunter.config.settings import Settings
from indijobhunter.llm.client import LLMClient, RoutedLLMClient
from indijobhunter.llm.openrouter_catalog import OpenRouterCatalog
from indijobhunter.reporting.inbox import PostgresInbox
from indijobhunter.runner import check_model_credentials
from indijobhunter.sinks.base import Sink

SETTINGS_SOURCE = Path("settings")


def build_routed_llm(settings: Settings) -> LLMClient:
    """The models of the settings, after checking OpenRouter's key is set."""
    check_model_credentials(SETTINGS_SOURCE)
    return RoutedLLMClient(settings.models)


@dataclass
class ApiServices:
    """Who may sign in, where the parameters come from, the runs, how a one-off LLM step
    (keyword generation, the LinkedIn import, an application draft or a CV) gets its models, and
    OpenRouter's catalog of models the Settings page offers (`model_catalog`, read at most once a
    day).

    Every request but signing in and out needs the session of the app's `password` (api/auth.py),
    and `sign_in_attempts` limits how often an address may try it, `sign_in_attempts_in_all` how
    often every address together may. `parameters` are the app's (the
    database). `results_sink`, when set, makes the output that writes a run's results to the
    database, `langsmith_project_url`, when set, links an offer to its LLM calls, `inbox` reads the
    results back, `run_recovery`, when set, takes up at start the runs a restart cut short,
    `scheduler`, when set, starts the daily runs while the API is up, `health_reporter`, when set,
    emails the user the morning report, `offer_retention`, when set, deletes the old offers
    every day, and `delete_all_data` deletes everything of the user's when they start again from
    zero. The deployment sets them all but the morning report without its Resend variables; tests
    leave out the optional ones they do not exercise.

    `demo` opens every route without a session, for a demo instance (api/demo.py), whose
    `demo_reset` writes its synthetic data again at start and every hour.
    """

    password: AppPassword
    parameters: ParameterStore
    inbox: PostgresInbox
    delete_all_data: Callable[[], None]
    sign_in_attempts: PerMinuteWindow = field(
        default_factory=lambda: PerMinuteWindow(SIGN_IN_ATTEMPTS_PER_MINUTE)
    )
    sign_in_attempts_in_all: PerMinuteWindow = field(
        default_factory=lambda: PerMinuteWindow(SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL)
    )
    results_sink: Callable[[], Sink] | None = None
    langsmith_project_url: str | None = None
    runs: RunManager = field(default_factory=RunManager)
    run_recovery: RunRecovery | None = None
    scheduler: DailyRunScheduler | None = None
    health_reporter: HealthReporter | None = None
    offer_retention: OfferRetention | None = None
    demo: bool = False
    demo_reset: DemoReset | None = None
    build_llm: Callable[[Settings], LLMClient] = build_routed_llm
    model_catalog: OpenRouterCatalog = field(default_factory=OpenRouterCatalog)


# The dependencies are `async`: they do no I/O, so they run on the event loop rather than each
# taking a hop to FastAPI's thread pool on every request (the banner polls every two seconds).


async def get_services(request: Request) -> ApiServices:
    services: ApiServices = request.app.state.services
    return services


Services = Annotated[ApiServices, Depends(get_services)]


async def require_session(request: Request, services: Services) -> None:
    """Refuses a request without a session of the app's password; every route but signing in and
    out depends on it. A missing, altered or ended session gets one answer, so a caller learns
    nothing about sessions. A demo needs none: anyone may open it."""
    if services.demo:
        return
    session = request.cookies.get(SESSION_COOKIE)
    if not services.password.session_holds(session, datetime.now(UTC)):
        raise HTTPException(401, "sign-in required")


# What a demo answers a request it does not offer (`refuse_on_a_demo`).
DEMO_REFUSAL_TEXT = (
    "The demo does not offer this, as every visitor shares it: install the app to use it."
)


async def refuse_on_a_demo(services: Services) -> None:
    """Refuses, on a demo, a route that would delete what every visitor shares: its offers, or
    everything it holds. The interface explains instead of calling it; this keeps a direct call
    from emptying the demo for everyone until its hourly reset (api/demo.py)."""
    if services.demo:
        raise HTTPException(403, DEMO_REFUSAL_TEXT)


def refuse_the_daily_run_on_a_demo(services: ApiServices, settings: Settings) -> None:
    """Refuses, on a demo, settings that leave the daily run on: a demo has no model key to run
    with, and every visitor shares its settings. Called on a change before it is kept, so the
    refusal keeps nothing."""
    if services.demo and settings.daily_run_enabled:
        raise HTTPException(403, DEMO_REFUSAL_TEXT)


async def get_parameters(services: Services) -> ParameterStore:
    """The parameters, in the database."""
    return services.parameters


Parameters = Annotated[ParameterStore, Depends(get_parameters)]


def extra_sinks_for(services: ApiServices) -> list[Sink] | None:
    """What the API adds to a run: the output writing its results to the database."""
    if services.results_sink is None:
        return None
    return [services.results_sink()]
