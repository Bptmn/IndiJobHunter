"""The demo mode: the app opened to anyone, on synthetic data written again every day
(docs/deployment.md, "A demo instance").

With `INDIJOBHUNTER_DEMO=true`, the API serves every route without a session, so a visitor lands
on a full inbox, and it replaces whatever its database holds with the demo's data
(api/demo_data.py) at its start, then once a day. Every visitor shares it, so the routes that
would delete it for all refuse on a demo (`refuse_on_a_demo` in api/services.py), as does
switching the daily run on. A demo holds nothing to protect, so it refuses to start with any key
or session in its environment: no model key (a run, keyword generation and the LinkedIn import
cannot start), no LinkedIn session, no proxy, no morning report, no traces. And it refuses a
database that holds data a demo did not write, which its first reset would delete: someone's
install switched to a demo by mistake keeps its data.
"""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime

import psycopg

from indijobhunter.api.data_reset import delete_all_data
from indijobhunter.api.demo_data import (
    DEMO_DECISIONS,
    DEMO_KEYWORDS,
    DEMO_OPENED,
    DEMO_PROFILE,
    demo_runs,
)
from indijobhunter.api.periodic_check import PeriodicCheck, now_utc
from indijobhunter.config.postgres_parameter_store import PROFILE_KEY, PostgresParameterStore
from indijobhunter.memory import Memory
from indijobhunter.memory_backends import open_postgres_store
from indijobhunter.reporting.inbox import PostgresInbox
from indijobhunter.sinks.postgres_results import PostgresResultsSink

logger = logging.getLogger(__name__)

DEMO_ENV = "INDIJOBHUNTER_DEMO"
# What a demo must not hold, as anyone uses it: each would spend its owner's money, open their
# accounts or send what visitors type somewhere.
SECRETS_A_DEMO_REFUSES = (
    "OPENROUTER_API_KEY",
    "LINKEDIN_LI_AT",
    "LINKEDIN_JSESSIONID",
    "HTTP_PROXY",
    "RESEND_API_KEY",
    "LANGSMITH_API_KEY",
)
CHECK_INTERVAL_SECONDS = 3600.0
# Where a demo marks the database as its own, in the memory store beside the profile's memory,
# which no other part reads: written first at each reset, so a reset cut short still leaves it.
DEMO_MARK = (("demo",), "written")


class DemoSettingError(ValueError):
    """`INDIJOBHUNTER_DEMO` holds neither `true` nor `false`."""


def demo_mode_of(environment: Mapping[str, str]) -> bool:
    """Whether the environment asks for a demo: `true` or `false`, absent or empty being
    `false`."""
    value = environment.get(DEMO_ENV, "").strip().lower()
    if value not in ("", "true", "false"):
        raise DemoSettingError(f"{DEMO_ENV} is true or false")
    return value == "true"


def secrets_set(environment: Mapping[str, str]) -> list[str]:
    """The variables of `SECRETS_A_DEMO_REFUSES` the environment sets, which a demo refuses."""
    return [name for name in SECRETS_A_DEMO_REFUSES if environment.get(name, "").strip()]


def holds_data_a_demo_did_not_write(database_url: str) -> bool:
    """Whether the database holds a profile, a run or an offer without the demo's mark: an
    install of someone's own, which a demo must not reset. An empty database, or one a demo
    wrote, holds none."""
    with psycopg.connect(database_url) as connection:
        row = connection.execute(
            "select exists (select from app.profile) or exists (select from app.runs)"
            " or exists (select from app.offers)"
        ).fetchone()
    if not (row and row[0]):
        return False
    with open_postgres_store(database_url) as store:
        namespace, key = DEMO_MARK
        return store.get(namespace, key) is None


def write_demo_data(database_url: str, now: datetime) -> None:
    """Write the demo's mark, then its profile, keywords, runs and offers through the app's own
    stores, as the interface and the runs write them, with the offers dated back from `now`, and
    where each source would start again, as after a run (without it, the inbox would offer a
    first run). The interface's language and time zone are cleared: each visitor's browser keeps
    its own language, and the demo keeps to UTC."""
    with open_postgres_store(database_url) as store:
        namespace, key = DEMO_MARK
        store.put(namespace, key, {"at": now.isoformat()}, index=False)
    parameters = PostgresParameterStore(database_url)
    parameters.save_profile(DEMO_PROFILE)
    parameters.save_search_keywords(DEMO_KEYWORDS)
    parameters.change_settings({"language": None, "time_zone": None})
    native_ids: dict[str, str] = {}
    runs = demo_runs(now)
    for run in runs:
        PostgresResultsSink(database_url, "manual").emit(run.events(), run.summary)
        native_ids.update({o.candidate.native_id: o.offer_id for o in run.offers})
    latest = runs[-1].summary
    with open_postgres_store(database_url) as store:
        memory = Memory(store, PROFILE_KEY)
        for source in latest.items_by_source:
            memory.set_cursor(source, latest.started_at)
    inbox = PostgresInbox(database_url)
    for decision in DEMO_DECISIONS:
        offer_id = native_ids[decision.native_id]
        inbox.save_tracking(offer_id, decision.status, decision.note, decision.reason)
    for native_id in DEMO_OPENED:
        inbox.mark_opened(native_ids[native_id])


def reset_demo(database_url: str) -> None:
    """Replace everything the database holds with the demo's data, written as of now."""
    delete_all_data(database_url)
    write_demo_data(database_url, datetime.now(UTC))


class DemoReset(PeriodicCheck):
    """Writes the demo's data again at the API's start, then once a day: what visitors changed
    goes, and the offers look fresh again."""

    thread_name = "demo-reset"

    def __init__(
        self,
        reset: Callable[[], None],
        # The day it last reset, in UTC: a demo has no user whose day it would follow.
        today: Callable[[], date] = lambda: now_utc().date(),
        check_interval: float = CHECK_INTERVAL_SECONDS,
    ) -> None:
        self._reset = reset
        self._today = today
        self._done_on: date | None = None
        super().__init__(check_interval)

    def check(self) -> bool:
        return self.reset_if_due()

    def reset_if_due(self) -> bool:
        """Reset if not done today; a failed reset is tried again at the next check. True when it
        reset."""
        today = self._today()
        if self._done_on == today:
            return False
        try:
            self._reset()
        except Exception:
            logger.exception("the demo's data could not be written again")
            return False
        self._done_on = today
        logger.info("the demo's data was written again")
        return True
