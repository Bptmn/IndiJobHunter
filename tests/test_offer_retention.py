"""The daily deletion of old offers: once a day, 30 days after their publication (the deletion
itself is checked against the database in test_api_inbox)."""

from datetime import date

from indijobhunter.api.offer_retention import OfferRetention


def test_old_offers_are_deleted_once_a_day() -> None:
    calls: list[int] = []
    today = date(2026, 11, 3)

    def delete(days: int) -> int:
        calls.append(days)
        return 4

    retention = OfferRetention(delete, today=lambda: today)
    assert retention.delete_if_due() == 4
    assert retention.delete_if_due() is None  # done for today
    today = date(2026, 11, 4)
    assert retention.delete_if_due() == 4
    assert calls == [30, 30]


def test_a_failed_deletion_waits_for_the_next_day_and_never_stops_the_thread() -> None:
    calls: list[int] = []

    def delete(days: int) -> int:
        calls.append(days)
        raise ConnectionError("database down")

    retention = OfferRetention(delete, today=lambda: date(2026, 11, 3))
    retention._stopped.set()  # one pass of the thread's loop, then it returns
    retention._check_until_stopped()  # the error is logged, not raised
    assert retention.delete_if_due() is None
    assert calls == [30]
