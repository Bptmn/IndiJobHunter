"""Amounts of money in the currencies the project accepts, brought to euros for the pay filters.

The profile's minimums (daily rate, fixed-price budget) are in euros. Offers state their pay in
euros, US dollars or pounds sterling (a French mission, an Upwork gig, a London contract), so the
filters compare each amount's euro equivalent. Another currency is never converted: an offer paid
in it is shown in its own currency and never excluded on its pay.
"""

from indijobhunter.domain.items import ContractType, ExtractedOffer

# Units of each accepted currency for one euro: the European Central Bank's reference rates of
# 2026-11-12. A threshold filter needs no daily rate; update these when they drift by several
# percent.
UNITS_PER_EURO = {"EUR": 1.0, "USD": 1.1081, "GBP": 0.83595}
# Hours in a working day, to compare an hourly rate with a daily one: a full-time week of 40
# hours, as Upwork counts it, and the usual day of a French daily rate.
HOURS_PER_DAY = 8
# Working days in a month, to compare a monthly pay with a daily rate: the usual reckoning of a
# freelance month, about 21.7 weekdays less public holidays and days off.
WORKING_DAYS_PER_MONTH = 20


def in_euros(amount: float, currency: str | None) -> float | None:
    """`amount` in euros, or None when its currency is not one the project converts.

    No currency means euros, the currency of most offers and of every source that states none.
    """
    rate = UNITS_PER_EURO.get((currency or "").strip().upper() or "EUR")
    return None if rate is None else amount / rate


def monthly_pay_per_day(extracted: ExtractedOffer) -> tuple[float | None, float | None]:
    """What the offer's monthly pay pays a day, its bounds over `WORKING_DAYS_PER_MONTH`, in its
    own currency; none when the offer states no monthly pay, or when it is an employee's salary.

    A salary is no daily rate: a gross salary pays the leave, contributions and days between
    missions that a freelance's rate must cover, so dividing it by the working days of a month
    would exclude most salaried jobs under a freelance minimum. A monthly pay counts when the
    offer proposes a freelance contract, or states none (docs/decisions.md, "Pay in euros,
    dollars and pounds")."""
    contracts = extracted.contract_types
    if contracts and ContractType.FREELANCE not in contracts:
        return (None, None)
    low, high = extracted.monthly_pay_min, extracted.monthly_pay_max
    return (
        None if low is None else low / WORKING_DAYS_PER_MONTH,
        None if high is None else high / WORKING_DAYS_PER_MONTH,
    )
