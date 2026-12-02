"""The fixed-price filter: a model estimates the working days a fixed-price offer's work asks for,
and code compares the price spread over them with the profile's minimum daily rate.

A fixed price says nothing of the work it pays for: $3,000 is fair for a week and not for three
months. A site's expected duration is a calendar window, not an effort (docs/decisions.md, "Pay
in euros, dollars and pounds"), so the days come from the work the offer describes. The model
is given neither the price (though the text may state it), the profile nor the minimum: it
estimates, code decides. The estimate's lowest count of days is the one divided into the price,
so an offer is excluded only when even the quickest delivery would pay under the minimum; an
offer the model cannot count is kept.
"""

from typing import Any

from indijobhunter.analysis.extract import MAX_ANALYSED_TEXT_CHARS
from indijobhunter.analysis.prompting import build_messages
from indijobhunter.domain.items import ExtractedOffer, OfferCandidate
from indijobhunter.domain.money import in_euros
from indijobhunter.domain.results import EffortEstimate, StepCost
from indijobhunter.llm.client import LLMClient


def paid_by_rate(extracted: ExtractedOffer) -> bool:
    """True when the extraction, the source's facts laid over it, knows a daily, hourly or
    monthly pay: such an offer is no fixed price, held to neither the budget nor the estimate of
    its days."""
    return any(
        bound is not None
        for bound in (
            extracted.daily_rate_min,
            extracted.daily_rate_max,
            extracted.hourly_rate_min,
            extracted.hourly_rate_max,
            extracted.monthly_pay_min,
            extracted.monthly_pay_max,
        )
    )


def fixed_price_in_euros(candidate: OfferCandidate, extracted: ExtractedOffer) -> float | None:
    """The top of the offer's fixed price, in euros: its source's budget, else the one its text
    states, when the offer is known in full and neither the source nor the text states a daily,
    hourly or monthly pay (a rate decides on its own); None otherwise, or in a currency the
    project does not convert (`domain/money.py`).

    A budget a site lists with a summary is no fixed price until its page is read: Codeur lists a
    daily-rate project in a budget bracket and shows the rate on its page, so a summary whose page
    could not be read is left alone, as the minimum budget leaves it. The extraction's pay
    already holds the source's, and no budget once the text says the pay is monthly
    (`merge_facts`)."""
    if not candidate.has_full_details or extracted.budget_max is None or paid_by_rate(extracted):
        return None
    return in_euros(extracted.budget_max, extracted.budget_currency)


def estimate_effort(
    candidate: OfferCandidate, llm: LLMClient, metadata: dict[str, Any]
) -> tuple[EffortEstimate, StepCost]:
    """The working days the offer's work asks for, as the model counts them from its title and
    text, with the call's cost. The source's facts are left out: they hold the price and the
    site's expected duration, which would anchor the count."""
    messages = build_messages(
        "effort", title=candidate.title, text=candidate.text[:MAX_ANALYSED_TEXT_CHARS]
    )
    result = llm.invoke_structured("effort", EffortEstimate, messages, metadata)
    return result.parsed, result.cost


def fewest_days(estimate: EffortEstimate) -> float | None:
    """The lowest count of days the estimate gives (a single figure is both bounds), or None."""
    counts = [days for days in (estimate.effort_days_min, estimate.effort_days_max) if days]
    return min(counts) if counts else None


def fixed_price_pays_too_little(
    price_in_euros: float, estimate: EffortEstimate, min_daily_rate: float
) -> bool:
    """True when the price spread over the fewest days the work takes is below the minimum daily
    rate; never when the days are unknown."""
    days = fewest_days(estimate)
    return days is not None and price_in_euros / days < min_daily_rate
