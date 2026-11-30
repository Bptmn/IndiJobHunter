"""The morning report: once a day after its time, it says the API is up and whether the database
answers; a failed send is not repeated every minute."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from indijobhunter.api.health_report import (
    Check,
    HealthReporter,
    ResendEmail,
    check_database,
    compose_report,
)

PARIS = ZoneInfo("Europe/Paris")
ADDRESSES = ("Health <h@example.test>", "me@example.test")


def test_the_database_check_says_whether_it_answers() -> None:
    assert check_database(lambda: None) == Check("Database", True, "answers")

    def down() -> None:
        raise ConnectionError("refused")

    assert check_database(down) == Check("Database", False, "unreachable (ConnectionError)")


def test_the_subject_says_the_api_is_up_or_counts_the_problems() -> None:
    day = date(2026, 10, 29)
    subject, text = compose_report(day, [Check("Database", True, "answers")])
    assert subject == "IndiJobHunter: the API is up on 2026-10-29"
    assert "OK Database: answers" in text
    assert "the API is down" in text
    subject, _ = compose_report(day, [Check("Database", False, "unreachable (X)")])
    assert subject == "IndiJobHunter: 1 problem(s) on 2026-10-29"


def test_resend_ignores_the_environment_s_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP_PROXY is the sources' paid fallback: the morning report never goes through it. httpx
    reads the environment's proxies only for a client without a transport, as in production."""
    trust_env_asked: list[bool] = []
    real_client = httpx.Client

    def client(**options: object) -> httpx.Client:
        trust_env_asked.append(bool(options.get("trust_env", True)))
        options["transport"] = httpx.MockTransport(lambda _: httpx.Response(200, json={"id": "e1"}))
        return real_client(**options)  # type: ignore[arg-type]

    monkeypatch.setattr(httpx, "Client", client)
    ResendEmail("re_key").send(*ADDRESSES, "Subject", "Text")
    assert trust_env_asked == [False]


def test_resend_receives_the_report_as_a_plain_text_email() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"id": "e1"})

    ResendEmail("re_key", httpx.MockTransport(handler)).send(*ADDRESSES, "Subject", "Text")
    (request,) = sent
    assert request.headers["Authorization"] == "Bearer re_key"
    assert json.loads(request.content) == {
        "from": "Health <h@example.test>",
        "to": ["me@example.test"],
        "subject": "Subject",
        "text": "Text",
    }


class _ClosingTransport(httpx.MockTransport):
    def __init__(self) -> None:
        super().__init__(lambda request: httpx.Response(200, json={"id": "e1"}))
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


def test_each_email_closes_the_connection_it_opened() -> None:
    # One email a day: no client is left open between two, nor when the API stops.
    transport = _ClosingTransport()
    sender = ResendEmail("re_key", transport)
    sender.send(*ADDRESSES, "Subject", "Text")
    assert transport.closed == 1
    sender.send(*ADDRESSES, "Subject", "Text")
    assert transport.closed == 2


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Outbox:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[str] = []
        self.fail = fail

    def send(self, sender: str, recipient: str, subject: str, text: str) -> None:
        if self.fail:
            raise httpx.ConnectError("down")
        self.sent.append(subject)


def _reporter(
    outbox: Outbox, clock: Clock, time_zone: Callable[[], str] = lambda: "Europe/Paris"
) -> HealthReporter:
    checks = [Check("Database", True, "answers")]
    return HealthReporter(lambda: checks, outbox, *ADDRESSES, time_zone=time_zone, now=clock)


def test_the_report_goes_once_a_day_after_its_time() -> None:
    clock = Clock(datetime(2026, 10, 29, 8, 59, tzinfo=PARIS))
    outbox = Outbox()
    reporter = _reporter(outbox, clock)
    assert not reporter.send_if_due()
    clock.now = datetime(2026, 10, 29, 9, 0, tzinfo=PARIS)
    assert reporter.send_if_due()
    clock.now = datetime(2026, 10, 29, 9, 1, tzinfo=PARIS)
    assert not reporter.send_if_due()
    clock.now = datetime(2026, 10, 30, 7, 0, tzinfo=UTC)  # 08:00 in Paris
    assert not reporter.send_if_due()
    clock.now = datetime(2026, 10, 30, 9, 30, tzinfo=PARIS)
    assert reporter.send_if_due()
    assert len(outbox.sent) == 2


def test_the_report_keeps_to_the_user_s_time_zone() -> None:
    new_york = ZoneInfo("America/New_York")
    clock = Clock(datetime(2026, 10, 29, 9, 0, tzinfo=PARIS))  # 04:00 in New York
    outbox = Outbox()
    reporter = _reporter(outbox, clock, lambda: "America/New_York")
    assert not reporter.send_if_due()
    clock.now = datetime(2026, 10, 29, 9, 0, tzinfo=new_york)
    assert reporter.send_if_due()


def test_the_report_keeps_to_utc_while_the_settings_cannot_be_read(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def unreadable() -> str:
        raise ConnectionError("the database is down")

    clock = Clock(datetime(2026, 10, 29, 9, 0, tzinfo=UTC))
    outbox = Outbox()
    # It still goes: it is what tells the database is down.
    assert _reporter(outbox, clock, unreadable).send_if_due()
    assert "keeps to UTC" in caplog.text and "the database is down" in caplog.text


def test_an_outage_keeps_the_zone_last_read_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    zones: list[str | Exception] = [
        "America/New_York",
        ConnectionError("down"),
        ConnectionError("down"),
    ]

    def time_zone() -> str:
        zone = zones.pop(0) if len(zones) > 1 else zones[0]
        if isinstance(zone, Exception):
            raise zone
        return zone

    new_york = ZoneInfo("America/New_York")
    clock = Clock(datetime(2026, 10, 29, 8, 0, tzinfo=new_york))
    reporter = _reporter(Outbox(), clock, time_zone)
    assert not reporter.send_if_due()  # read: New York, before 09:00
    for _ in range(3):
        assert not reporter.send_if_due()  # the database down: still New York, still before 09:00
    clock.now = datetime(2026, 10, 29, 9, 0, tzinfo=new_york)
    assert reporter.send_if_due()
    assert caplog.text.count("could not be read") == 1


def test_a_failed_send_is_not_repeated_every_minute() -> None:
    clock = Clock(datetime(2026, 10, 29, 9, 0, tzinfo=PARIS))
    outbox = Outbox(fail=True)
    reporter = _reporter(outbox, clock)
    assert not reporter.send_if_due()
    outbox.fail = False
    clock.now = datetime(2026, 10, 29, 9, 1, tzinfo=PARIS)
    assert not reporter.send_if_due()
    assert outbox.sent == []
