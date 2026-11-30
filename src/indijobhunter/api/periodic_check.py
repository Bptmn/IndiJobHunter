"""A check the API repeats in a background thread while it is up: the daily runs, the morning
report and the offers' retention each subclass it with the check they repeat."""

import logging
import threading
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

# How long stopping waits for a check going to end; the thread is a daemon, so one still going
# then ends with the process.
STOP_WAIT_SECONDS = 5


def now_utc() -> datetime:
    """The time now; each task reads it in the zone it keeps its days in."""
    return datetime.now(UTC)


class PeriodicCheck:
    """Runs `check()` at start (a restart catches up), then every `check_interval` seconds, until
    stopped. An error in a check is logged, so the next one tries again."""

    thread_name = "periodic-check"

    def __init__(self, check_interval: float) -> None:
        self._check_interval = check_interval
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> object:
        raise NotImplementedError

    def start(self) -> None:
        self._stopped.clear()
        self._thread = threading.Thread(
            target=self._check_until_stopped, name=self.thread_name, daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(timeout=STOP_WAIT_SECONDS)

    def _check_until_stopped(self) -> None:
        while True:
            try:
                self.check()
            except Exception:
                logger.exception("%s: the check failed, the next one tries again", self.thread_name)
            if self._stopped.wait(self._check_interval):
                return
