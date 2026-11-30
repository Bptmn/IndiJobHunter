"""Old offers leave the database: once a day, the API deletes the offers published more than
`OFFER_RETENTION_DAYS` ago (docs/decisions.md, "Only qualified offers are stored").

An offer the user applied to stays, archived or not: it is their follow-up of an application.
Every other one goes, interested included; most are in the inbox's archive by then (`is_archived`,
the user's `archive_after_days` after a run found it, 15 at most), and one found late may leave
straight from its status's tab. Memory keeps the offers as seen, so a source listing one again does
not bring it back.
"""

import logging
from collections.abc import Callable
from datetime import date

import psycopg

from indijobhunter.api.periodic_check import PeriodicCheck, now_utc

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 3600.0
# An offer leaves 30 days after its publication, unless the user applied to it (docs/privacy.md).
# Not a preference: a fixed age, the same on every instance.
OFFER_RETENTION_DAYS = 30


def delete_old_offers(database_url: str, retention_days: int) -> int:
    """Delete the offers past the retention, except those the user applied to; return how many
    went."""
    with psycopg.connect(database_url) as connection:
        cursor = connection.execute(
            """
            delete from app.offers o
            where o.published_at < now() - make_interval(days => %s)
              and o.tracking_status <> 'applied'
            """,
            (retention_days,),
        )
        return cursor.rowcount


class OfferRetention(PeriodicCheck):
    """Deletes old offers once a day, at the API's start then every day after."""

    thread_name = "offer-retention"

    def __init__(
        self,
        delete_offers: Callable[[int], int],
        # The day it last ran, in UTC: when in the day it runs does not matter to the user.
        today: Callable[[], date] = lambda: now_utc().date(),
        check_interval: float = CHECK_INTERVAL_SECONDS,
    ) -> None:
        self._delete_offers = delete_offers
        self._today = today
        self._done_on: date | None = None
        super().__init__(check_interval)

    def check(self) -> int | None:
        return self.delete_if_due()

    def delete_if_due(self) -> int | None:
        """Delete today's old offers if not done yet; tried once a day, so a failure is not
        repeated every hour. None when nothing was due or the deletion failed."""
        today = self._today()
        if self._done_on == today:
            return None
        days = OFFER_RETENTION_DAYS
        self._done_on = today
        try:
            deleted = self._delete_offers(days)
        except Exception:
            logger.exception("the offers older than %d days could not be deleted", days)
            return None
        logger.info("deleted %d offers older than %d days", deleted, days)
        return deleted
