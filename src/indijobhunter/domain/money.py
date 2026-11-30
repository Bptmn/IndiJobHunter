"""Amounts of money in the currencies the project accepts, brought to euros for the pay filters.

The profile's minimums (daily rate, fixed-price budget) are in euros. Offers state their pay in
euros, US dollars or pounds sterling (a French mission, an Upwork gig, a London contract), so the
filters compare each amount's euro equivalent. Another currency is never converted: an offer paid
in it is shown in its own currency and never excluded on its pay.
"""

# Units of each accepted currency for one euro: the European Central Bank's reference rates of
# 2026-11-12. A threshold filter needs no daily rate; update these when they drift by several
# percent.
UNITS_PER_EURO = {"EUR": 1.0, "USD": 1.1081, "GBP": 0.83595}
# Hours in a working day, to compare an hourly rate with a daily one: a full-time week of 40
# hours, as Upwork counts it, and the usual day of a French daily rate.
HOURS_PER_DAY = 8


def in_euros(amount: float, currency: str | None) -> float | None:
    """`amount` in euros, or None when its currency is not one the project converts.

    No currency means euros, the currency of most offers and of every source that states none.
    """
    rate = UNITS_PER_EURO.get((currency or "").strip().upper() or "EUR")
    return None if rate is None else amount / rate
