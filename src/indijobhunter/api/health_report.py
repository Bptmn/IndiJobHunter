"""The morning report: once a day, the API emails the user that it is up (docs/deployment.md).

Its job is to tell that the API works: the message itself says the process runs, and it checks
that the database answers. No message one morning means the API is down: the report's absence is
the alert, with no outside service watching it. In English.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Protocol
from zoneinfo import ZoneInfo

import httpx
import psycopg

from indijobhunter.api.periodic_check import PeriodicCheck, now_utc
from indijobhunter.config.settings import DEFAULT_TIME_ZONE

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 60.0
REPORT_TIME = time(9, 0)  # in the user's time zone, after the daily run
RESEND_EMAILS_URL = "https://api.resend.com/emails"
TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True)
class Check:
    """One thing the report looked at: what, whether it is well, and what it saw."""

    name: str
    ok: bool
    detail: str


def check_database(ping: Callable[[], None]) -> Check:
    try:
        ping()
    except Exception as exc:
        return Check("Database", False, f"unreachable ({type(exc).__name__})")
    return Check("Database", True, "answers")


def compose_report(day: date, checks: list[Check]) -> tuple[str, str]:
    """The email's subject and plain text."""
    when = day.isoformat()  # 2026-11-26: unambiguous to any reader
    problems = [check for check in checks if not check.ok]
    subject = (
        f"IndiJobHunter: {len(problems)} problem(s) on {when}"
        if problems
        else f"IndiJobHunter: the API is up on {when}"
    )
    lines = [f"{'OK' if c.ok else 'PROBLEM'} {c.name}: {c.detail}" for c in checks]
    lines += ["", "No message one morning means the API is down."]
    return subject, "\n".join(lines)


class ReportSender(Protocol):
    def send(self, sender: str, recipient: str, subject: str, text: str) -> None: ...


class ResendEmail:
    """Sends through Resend's API (the deployment's `RESEND_API_KEY`).

    Each send opens its own HTTP client and closes it: one email a day keeps no use for a
    connection held open between them, and nothing is left to close when the API stops.
    `transport` is for the tests (a mocked Resend).
    """

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._api_key = api_key
        self._transport = transport

    def send(self, sender: str, recipient: str, subject: str, text: str) -> None:
        # The environment's proxies are ignored: HTTP_PROXY is the sources' paid fallback.
        with httpx.Client(
            timeout=TIMEOUT_SECONDS, transport=self._transport, trust_env=False
        ) as http:
            response = http.post(
                RESEND_EMAILS_URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={"from": sender, "to": [recipient], "subject": subject, "text": text},
            )
        response.raise_for_status()


class HealthReporter(PeriodicCheck):
    """Sends the report from `sender_address` to `recipient` once a day, once `REPORT_TIME` has
    passed in the user's time zone (`time_zone`, read at each check). While the settings cannot be
    read, it keeps to the zone last read, UTC before any: the report is what tells the database
    is down."""

    thread_name = "health-report"

    def __init__(
        self,
        run_checks: Callable[[], list[Check]],
        sender: ReportSender,
        sender_address: str,
        recipient: str,
        time_zone: Callable[[], str],
        now: Callable[[], datetime] = now_utc,
        check_interval: float = CHECK_INTERVAL_SECONDS,
    ) -> None:
        self._run_checks = run_checks
        self._sender = sender
        self._sender_address = sender_address
        self._recipient = recipient
        self._time_zone = time_zone
        self._last_time_zone = ZoneInfo(DEFAULT_TIME_ZONE)
        self._time_zone_unreadable = False
        self._now = now
        self._sent_on: date | None = None
        super().__init__(check_interval)

    def check(self) -> bool:
        return self.send_if_due()

    def send_if_due(self) -> bool:
        """Send today's report if its time has passed and it was not tried yet; tried once a day,
        so a failed send is not repeated every minute (the missing email then tells)."""
        now = self._now().astimezone(self._time_zone_in_force())
        if now.time() < REPORT_TIME or self._sent_on == now.date():
            return False
        self._sent_on = now.date()
        try:
            self._send(now.date())
        except Exception:
            logger.exception("the health report of %s could not be sent", now.date())
            return False
        logger.info("health report of %s sent", now.date())
        return True

    def _time_zone_in_force(self) -> ZoneInfo:
        try:
            self._last_time_zone = ZoneInfo(self._time_zone())
            self._time_zone_unreadable = False
        except Exception:
            # Once per outage, with its cause: the check runs every minute.
            if not self._time_zone_unreadable:
                logger.warning(
                    "the user's time zone could not be read: the report keeps to %s",
                    self._last_time_zone.key,
                    exc_info=True,
                )
            self._time_zone_unreadable = True
        return self._last_time_zone

    def _send(self, day: date) -> None:
        subject, text = compose_report(day, self._run_checks())
        self._sender.send(self._sender_address, self._recipient, subject, text)


def build_health_reporter(
    *,
    resend_api_key: str,
    sender_address: str,
    recipient: str,
    database_url: str,
    time_zone: Callable[[], str],
) -> HealthReporter:
    """The deployment's reporter: the database check, and Resend as sender."""

    def ping_database() -> None:
        with psycopg.connect(database_url) as connection:
            connection.execute("select 1")

    return HealthReporter(
        lambda: [check_database(ping_database)],
        ResendEmail(resend_api_key),
        sender_address,
        recipient,
        time_zone,
    )
