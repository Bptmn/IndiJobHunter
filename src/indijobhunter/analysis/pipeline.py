"""Per-offer steps of the run, one function per stage of the graph that analyses an offer.

1. `pre_filter_offer`: deterministic checks on what the source states (no LLM).
2. `rate_offer_relevance`: the light relevance filter on the offer as listed.
3. `qualify_offer`: an offer its source's details say takes no more applications, the language
   filter, the work mode its source states once its details are read, the budget filter, a second
   relevance pass on the full text of an offer first rated on a summary, extraction of the full
   text, the filters that need it (work mode, contract, duration, daily rate, a monthly pay's
   included, budget, time zone, then a fixed price over the work's estimated days), then the
   score, which excludes an offer under `MIN_SCORE_KEPT`.

They are pure: they never touch the store, so LangGraph runs them from parallel branches and the
model benchmark calls them directly. An offer that stops at a step comes back as a
final `QualifiedOffer` (excluded or in error) carrying the costs it already incurred.
"""

from typing import Any

from indijobhunter.analysis.contract import contract_accepted
from indijobhunter.analysis.duration import duration_accepted, stated_duration
from indijobhunter.analysis.effort import (
    estimate_effort,
    fixed_price_in_euros,
    fixed_price_pays_too_little,
    paid_by_rate,
)
from indijobhunter.analysis.extract import extract_offer
from indijobhunter.analysis.offer_language import unaccepted_language
from indijobhunter.analysis.relevance import rate_relevance, rate_relevance_on_full_text
from indijobhunter.analysis.scoring import rate_criteria
from indijobhunter.analysis.time_zone import time_zone_accepted
from indijobhunter.analysis.title_filter import matched_title_exclusion
from indijobhunter.analysis.work_mode import evaluate_work_mode
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import RelevanceConfig
from indijobhunter.domain.items import (
    ContractType,
    ExtractedOffer,
    MissionDuration,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    WorkMode,
)
from indijobhunter.domain.money import HOURS_PER_DAY, in_euros, monthly_pay_per_day
from indijobhunter.domain.output import (
    MIN_SCORE_KEPT,
    FilterStage,
    OfferStatus,
    QualifiedOffer,
    Requirement,
)
from indijobhunter.domain.results import OfferInProgress, StepCost, WorkModeStatus, WorkModeVerdict
from indijobhunter.llm.client import LLMClient, LLMStepError


def _trace_metadata(run_id: str, offer_id: str, candidate: OfferCandidate) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "offer_id": offer_id,
        "source": candidate.source,
    }


def _final_offer(
    candidate: OfferCandidate, offer_id: str, run_id: str, **fields: Any
) -> QualifiedOffer:
    """The `QualifiedOffer` of `candidate`; the run adds the sources merged into it."""
    return QualifiedOffer(
        offer_id=offer_id,
        run_id=run_id,
        title=candidate.title,
        published_at=candidate.published_at,
        sources=[candidate.source],
        urls_by_source={candidate.source: candidate.url} if candidate.url else {},
        signed_in_sources=[candidate.source] if candidate.found_signed_in else [],
        candidate=candidate,
        **fields,
    )


def _declared_work_mode(candidate: OfferCandidate) -> WorkMode | None:
    """The work mode, country and remote regions the source itself declared, or None when it
    states none of them, nor a locality (which places an offer for a profile's home area,
    `analysis/work_mode.py`)."""
    facts = candidate.facts
    stated_mode = facts.remote_policy not in (None, RemotePolicy.UNKNOWN)
    if not (stated_mode or facts.country or facts.locality or facts.remote_regions):
        return None
    return WorkMode(
        remote_policy=facts.remote_policy or RemotePolicy.UNKNOWN,
        country=facts.country,
        remote_regions=facts.remote_regions,
    )


def _work_mode_the_source_excludes(
    candidate: OfferCandidate, profile: Profile
) -> WorkModeVerdict | None:
    """The verdict that excludes the offer on the work mode its source declared, or None."""
    declared = _declared_work_mode(candidate)
    if declared is None:
        return None
    verdict = evaluate_work_mode(declared, profile.work_mode, candidate.facts.locality)
    return verdict if verdict.status == WorkModeStatus.EXCLUDED else None


def pre_filter_offer(
    candidate: OfferCandidate, offer_id: str, profile: Profile, run_id: str
) -> QualifiedOffer | None:
    """The offer excluded by what its source states (title, language of its text, work mode,
    contract, duration, daily rate, and the budget of an offer listed in full), or None.

    Cheap and certain, so it runs before any LLM call. The same language, work-mode, contract,
    duration and daily-rate filters run again in `qualify_offer`, on the full text and on what the
    extraction reads in it, and the budget of an offer listed as a summary once its page is read.
    """
    term = matched_title_exclusion(candidate.title, profile.title_exclusions)
    if term is not None:
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.TITLE,
            title_exclusion=term,
        )
    language = unaccepted_language(candidate.text, profile.identity.languages)
    if language is not None:
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.LANGUAGE,
            offer_language=language,
        )
    verdict = _work_mode_the_source_excludes(candidate, profile)
    if verdict is not None:
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.WORK_MODE,
            work_mode=verdict,
        )
    if contract_accepted(candidate.facts.contract_types, profile.contract_types) is False:
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.CONTRACT,
        )
    if duration_accepted(candidate.facts.duration, profile.durations) is False:
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.DURATION,
        )
    facts = candidate.facts
    if rate_too_low(
        profile.min_daily_rate,
        daily_rate=(facts.daily_rate_min, facts.daily_rate_max),
        daily_currency=facts.currency,
        hourly_rate=(facts.hourly_rate_min, facts.hourly_rate_max),
        hourly_currency=facts.currency,
    ):
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.DAILY_RATE,
        )
    if candidate.has_full_details and source_budget_too_small(facts, profile.min_project_budget):
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.BUDGET,
        )
    return None


def rate_offer_relevance(
    candidate: OfferCandidate,
    offer_id: str,
    profile: Profile,
    relevance_config: RelevanceConfig,
    llm: LLMClient,
    run_id: str,
) -> OfferInProgress | QualifiedOffer:
    """Rate the offer as listed (its full text, or the summary of a source that lists summaries),
    against the run's relevance filter."""
    costs: list[StepCost] = []
    metadata = _trace_metadata(run_id, offer_id, candidate)
    try:
        relevance, cost = rate_relevance(candidate, profile, relevance_config, llm, metadata)
    except LLMStepError as error:
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.ERROR,
            error=str(error),
            costs=list(error.costs),  # the failed step's billed attempts still count
        )
    costs.append(cost)
    if not relevance.passed:
        return _final_offer(
            candidate,
            offer_id,
            run_id,
            status=OfferStatus.EXCLUDED,
            excluded_at=FilterStage.RELEVANCE,
            relevance=relevance,
            costs=costs,
        )
    return OfferInProgress(offer_id=offer_id, candidate=candidate, relevance=relevance, costs=costs)


def budget_too_small(
    min_project_budget: float | None,
    budget_max: float | None,
    currency: str | None,
    *,
    has_rate: bool,
) -> bool:
    """True when a fixed-price project's highest budget, in euros, is at or below the profile's
    minimum.

    An offer paid by a rate (daily, hourly or monthly), with no upper bound to its budget, or
    with a budget in a currency the project does not convert (`domain/money.py`), is never too
    small.
    """
    if min_project_budget is None or budget_max is None or has_rate:
        return False
    budget = in_euros(budget_max, currency)
    return budget is not None and budget <= min_project_budget


def source_budget_too_small(facts: SourceFacts, min_project_budget: float | None) -> bool:
    """`budget_too_small` on the budget the source states, before any LLM step.

    The text is not read yet, so a monthly pay its source lists as a fixed price is held to the
    minimum budget here, as a budget: the cheap check spares the model calls of the many small
    fixed prices some sources list, and a monthly pay under a minimum budget pays a day under a
    usual freelance minimum."""
    rates = (
        facts.daily_rate_min,
        facts.daily_rate_max,
        facts.hourly_rate_min,
        facts.hourly_rate_max,
    )
    return budget_too_small(
        min_project_budget,
        facts.budget_max,
        facts.currency,
        has_rate=any(rate is not None for rate in rates),
    )


def rate_too_low(
    min_daily_rate: float | None,
    *,
    daily_rate: tuple[float | None, float | None] = (None, None),
    daily_currency: str | None = None,
    hourly_rate: tuple[float | None, float | None] = (None, None),
    hourly_currency: str | None = None,
    monthly_pay_a_day: tuple[float | None, float | None] = (None, None),
    monthly_currency: str | None = None,
) -> bool:
    """True when the offer's rate, the top of its range as a daily rate in euros, is below the
    profile's minimum. Each rate is its (lowest, highest) bounds.

    The daily rate is compared when the offer states one; otherwise its hourly rate, over a
    working day (`HOURS_PER_DAY`); otherwise what its monthly pay pays a day
    (`domain/money.py`). Only a known top excludes: an offer that states no rate (most
    do not) or only a floor ("from 450") may still pay the minimum. A single rate is both bounds.
    A rate in euros, dollars or pounds is converted (`domain/money.py`), one in another currency
    never excludes, and a rate given without its currency is taken as euros, the currency of most
    offers.
    """
    if min_daily_rate is None:
        return False
    if any(bound is not None for bound in daily_rate):
        top, currency = daily_rate[1], daily_currency
    elif any(bound is not None for bound in hourly_rate):
        top = None if hourly_rate[1] is None else hourly_rate[1] * HOURS_PER_DAY
        currency = hourly_currency
    elif monthly_pay_a_day[1] is not None:
        top, currency = monthly_pay_a_day[1], monthly_currency
    else:
        return False
    if top is None:
        return False
    rate = in_euros(top, currency)
    return rate is not None and rate < min_daily_rate


def unconfirmed_requirements(
    candidate: OfferCandidate, extracted: ExtractedOffer, profile: Profile
) -> list[Requirement]:
    """The requirements of the profile the offer does not state, neither in its text nor in
    what its source declares: its work mode, when the profile accepts only some, its contract
    type, likewise, and its duration, likewise. A profile that accepts every work mode, contract
    or duration needs none stated. A hybrid read from the place of work the text names is not
    stated: it may be on site; nor is a duration taken as long because none is stated."""
    unconfirmed: list[Requirement] = []
    known_modes = set(RemotePolicy) - {RemotePolicy.UNKNOWN}
    mode = extracted.work_mode.remote_policy
    if mode == RemotePolicy.UNKNOWN or extracted.work_mode.mode_from_place_of_work:
        mode = candidate.facts.remote_policy or RemotePolicy.UNKNOWN
    if mode == RemotePolicy.UNKNOWN and set(profile.work_mode.accepted) != known_modes:
        unconfirmed.append("work_mode")
    stated = extracted.contract_types or candidate.facts.contract_types
    if not stated and set(profile.contract_types) != set(ContractType):
        unconfirmed.append("contract")
    if stated_duration(extracted) is None and set(profile.durations) != set(MissionDuration):
        unconfirmed.append("duration")
    return unconfirmed


def _estimate_and_check_fixed_price(
    candidate: OfferCandidate,
    extracted: ExtractedOffer,
    profile: Profile,
    llm: LLMClient,
    metadata: dict[str, Any],
    fields: dict[str, Any],
) -> bool:
    """True when the offer's fixed price, over the fewest days its work takes, pays under the
    profile's minimum daily rate. The days are estimated, and the estimate and its cost recorded
    in `fields`, only for a fixed price in a known currency under a profile that sets a minimum:
    any other offer costs no call. A failed estimate raises `LLMStepError`, as the other steps."""
    price = fixed_price_in_euros(candidate, extracted)
    if price is None or profile.min_daily_rate is None:
        return False
    estimate, cost = estimate_effort(candidate, llm, metadata)
    fields["costs"].append(cost)
    fields["effort"] = estimate
    return fixed_price_pays_too_little(price, estimate, profile.min_daily_rate)


def _rated_on_a_summary_only(offer: OfferInProgress) -> bool:
    """True when the relevance read only a summary and the full text is known since."""
    return not offer.relevance.read_full_text and offer.candidate.has_full_details


def qualify_offer(
    offer: OfferInProgress,
    profile: Profile,
    llm: LLMClient,
    run_id: str,
    relevance_config: RelevanceConfig,
    *,
    triage_summary: str = "",
) -> QualifiedOffer:
    """Exclude an offer its source says takes no more applications, apply the language,
    source's work-mode and budget filters, rate again on its full text an offer whose relevance
    read only a summary, extract the facts of the offer's text, apply the work-mode, contract,
    duration, daily-rate (a monthly pay's included), budget and time-zone filters on them, then
    the fixed-price filter on the work's estimated days, and score what passes: an offer scored
    under `MIN_SCORE_KEPT` is excluded.

    `relevance_config` is the relevance filter of the run, which the second pass applies too;
    `triage_summary` the summary of the user's recent triage, which the score reads as a hint."""
    candidate = offer.candidate
    metadata = _trace_metadata(run_id, offer.offer_id, candidate)
    costs = list(offer.costs)
    fields: dict[str, Any] = {"relevance": offer.relevance, "costs": costs}
    # An offer its source's details say takes no more applications (Upwork's private or filled
    # jobs): no proposal can reach it, whatever it asks.
    if candidate.facts.closed_to_applications:
        fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.CLOSED)
        return _final_offer(candidate, offer.offer_id, run_id, **fields)
    # A source that lists summaries gives the full text only now, before the costly steps.
    unaccepted = unaccepted_language(candidate.text, profile.identity.languages)
    if unaccepted is not None:
        fields.update(
            status=OfferStatus.EXCLUDED, excluded_at=FilterStage.LANGUAGE, offer_language=unaccepted
        )
        return _final_offer(candidate, offer.offer_id, run_id, **fields)
    # What the source states once its details are read (where Upwork's client wants its
    # freelancers), checked as the pre-filter checked the listing, before any costly step.
    source_verdict = _work_mode_the_source_excludes(candidate, profile)
    if source_verdict is not None:
        fields.update(
            status=OfferStatus.EXCLUDED, excluded_at=FilterStage.WORK_MODE, work_mode=source_verdict
        )
        return _final_offer(candidate, offer.offer_id, run_id, **fields)
    # For an offer listed as a summary, only once its page is read: a site may list a daily-rate
    # project in a budget bracket and show the rate on its page, so a bracket alone never excludes.
    # An offer listed in full was checked by the pre-filter already.
    if candidate.has_full_details and source_budget_too_small(
        candidate.facts, profile.min_project_budget
    ):
        fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.BUDGET)
        return _final_offer(candidate, offer.offer_id, run_id, **fields)
    try:
        if _rated_on_a_summary_only(offer):
            relevance, cost = rate_relevance_on_full_text(
                candidate, profile, relevance_config, llm, metadata
            )
            costs.append(cost)
            fields["relevance"] = relevance
            if not relevance.passed:
                fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.RELEVANCE)
                return _final_offer(candidate, offer.offer_id, run_id, **fields)
        extracted, cost = extract_offer(candidate, llm, metadata)
        costs.append(cost)
        fields["extracted"] = extracted
        # The source's locality, merged into `location_text`, else the place the text names.
        place = extracted.location_text or extracted.work_mode.place_of_work
        work_mode = evaluate_work_mode(extracted.work_mode, profile.work_mode, place)
        fields["work_mode"] = work_mode
        if work_mode.status == WorkModeStatus.EXCLUDED:
            fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.WORK_MODE)
        elif contract_accepted(extracted.contract_types, profile.contract_types) is False:
            fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.CONTRACT)
        elif duration_accepted(stated_duration(extracted), profile.durations) is False:
            fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.DURATION)
        elif rate_too_low(
            profile.min_daily_rate,
            daily_rate=(extracted.daily_rate_min, extracted.daily_rate_max),
            daily_currency=extracted.daily_rate_currency,
            hourly_rate=(extracted.hourly_rate_min, extracted.hourly_rate_max),
            hourly_currency=extracted.hourly_rate_currency,
            monthly_pay_a_day=monthly_pay_per_day(extracted),
            monthly_currency=extracted.monthly_pay_currency,
        ):
            fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.DAILY_RATE)
        # A budget read in the text, or the source's once the text left it a fixed price; for an
        # offer listed as a summary, only once its page is read, as above.
        elif candidate.has_full_details and budget_too_small(
            profile.min_project_budget,
            extracted.budget_max,
            extracted.budget_currency,
            has_rate=paid_by_rate(extracted),
        ):
            fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.BUDGET)
        elif not time_zone_accepted(extracted.time_zone, profile.work_mode.time_zones_checked()):
            fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.TIME_ZONE)
        elif _estimate_and_check_fixed_price(candidate, extracted, profile, llm, metadata, fields):
            fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.FIXED_PRICE_RATE)
        else:
            score, cost = rate_criteria(
                candidate, extracted, profile, llm, metadata, triage_summary=triage_summary
            )
            costs.append(cost)
            fields["score"] = score
            if score.score < MIN_SCORE_KEPT:
                fields.update(status=OfferStatus.EXCLUDED, excluded_at=FilterStage.SCORE)
            else:
                fields.update(
                    status=OfferStatus.QUALIFIED,
                    unconfirmed_requirements=unconfirmed_requirements(
                        candidate, extracted, profile
                    ),
                )
    except LLMStepError as error:
        costs.extend(error.costs)  # the failed step's billed attempts still count
        fields.update(status=OfferStatus.ERROR, error=str(error))
    return _final_offer(candidate, offer.offer_id, run_id, **fields)
