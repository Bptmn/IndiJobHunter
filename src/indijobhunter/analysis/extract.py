"""Extraction of offer facts: LLM reading, then a deterministic merge of the source's facts, the
place of work the offer sets read as hybrid when nothing states its mode, and the requirements
that can exclude an offer (time zone, remote regions) kept only when quoted from it."""

import re
from typing import Any

from indijobhunter.analysis.prompting import build_messages
from indijobhunter.domain.items import (
    ExtractedOffer,
    MissionDuration,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    duration_of,
    workload_of,
)
from indijobhunter.domain.results import StepCost
from indijobhunter.domain.text import fold_case_and_accents
from indijobhunter.llm.client import LLMClient

# The most of an offer's text the extraction and the score read. An offer is third-party text, of
# any length (a page converted whole, a hostile poster): far above a normal offer, so a rate or a
# duration at the end of a long one is still read, the cut keeps such an offer from costing many
# times a normal one at each step, or from passing a model's context and failing at every run.
MAX_ANALYSED_TEXT_CHARS = 20_000


def _stripped_or_none(value: str | None) -> str | None:
    return value.strip() or None if value else None


def merge_facts(extracted: ExtractedOffer, candidate: OfferCandidate) -> ExtractedOffer:
    """Overlay what the source stated on the LLM extraction: a source's facts prevail.

    The source's key facts usually describe the end client, where the text often presents an
    intermediary (an ESN, a recruiter, a platform): a place named in the text never replaces the
    source's locality. The extraction only fills what the source leaves out, with two exceptions:
    the language, and the period of a pay the text tells (`_merged_pay`). A duration neither
    states is then taken as long, but for a fixed-price project (`_with_duration_assumed`).
    """
    facts = candidate.facts
    updates: dict[str, Any] = {}
    work_mode = extracted.work_mode.model_copy()

    if facts.remote_policy is not None:
        work_mode.remote_policy = facts.remote_policy
    if facts.country is not None:
        work_mode.country = facts.country
    updates.update(_merged_pay(extracted, facts))
    updates["client"] = _stripped_or_none(facts.company) or extracted.client
    if facts.skills:
        merged: dict[str, str] = {}
        for skill in [*extracted.stack, *facts.skills]:
            if skill.strip():
                merged.setdefault(skill.strip().casefold(), skill.strip())
        updates["stack"] = list(merged.values())
    if facts.contract_types:
        updates["contract_types"] = list(dict.fromkeys(facts.contract_types))
    # An exception: a source's language is often its site's (Codeur's is always French),
    # while the text shows the language the offer is written in.
    if facts.language and not extracted.language:
        updates["language"] = facts.language
    locality = _stripped_or_none(facts.locality)
    if locality:
        updates["location_text"] = locality
    # The duration's words and bucket: the source's, else those the text states.
    updates["duration_text"] = _stripped_or_none(facts.duration_text) or extracted.duration_text
    months = extracted.duration_months
    updates["duration"] = facts.duration or (
        duration_of(months) if months is not None and months > 0 else None
    )
    # The days a week: the source's bucket, else that of the days the text states.
    days = extracted.days_a_week
    updates["workload"] = facts.workload or (
        workload_of(days) if days is not None and days > 0 else None
    )

    return _with_duration_assumed(extracted.model_copy(update={**updates, "work_mode": work_mode}))


def _with_duration_assumed(extracted: ExtractedOffer) -> ExtractedOffer:
    """The offer taken as long when neither its source nor its text states a duration, unless it
    is a fixed-price project: a mission that says nothing of its length is, in practice, a long
    one, while a fixed price pays for a scoped piece of work (`docs/decisions.md`, "A mission
    that states no duration"). A short mission named without a figure is not
    assumed long: the extraction gives it a month. The duration stays marked to check."""
    fixed_price = extracted.budget_min is not None or extracted.budget_max is not None
    if extracted.duration is not None or fixed_price:
        return extracted
    return extracted.model_copy(update={"duration": MissionDuration.LONG, "duration_assumed": True})


def _merged_pay(extracted: ExtractedOffer, facts: SourceFacts) -> dict[str, Any]:
    """The offer's pay fields once the source's pay is laid over the text's, as `merge_facts`
    updates them.

    - A rate the source states (daily or hourly) replaces every rate read in the text, the
      monthly pay included, and the text's budget, so a figure the text mentions in passing (a
      first milestone's price) never outweighs the rate the site states.
    - A budget the source states replaces the text's.
    - A monthly pay read in the text makes the offer one paid by the month, not a fixed price:
      its budget is dropped, the source's included. A site that offers only hourly and
      fixed-price jobs (Upwork) lists a monthly pay as a fixed price; its field holds the amount,
      and only the text tells the period (docs/decisions.md, "What a source states prevails over
      the text").
    - An amount the text writes without its currency is in the site's currency.
    """
    updates: dict[str, Any] = {}
    currency = facts.currency or "EUR"
    daily = (facts.daily_rate_min, facts.daily_rate_max)
    hourly = (facts.hourly_rate_min, facts.hourly_rate_max)
    if any(bound is not None for bound in (*daily, *hourly)):
        updates.update(
            daily_rate_min=daily[0],
            daily_rate_max=daily[1],
            daily_rate_currency=currency if any(b is not None for b in daily) else None,
            hourly_rate_min=hourly[0],
            hourly_rate_max=hourly[1],
            hourly_rate_currency=currency if any(b is not None for b in hourly) else None,
            monthly_pay_min=None,
            monthly_pay_max=None,
            monthly_pay_currency=None,
            budget_min=None,
            budget_max=None,
            budget_currency=None,
        )
    elif facts.currency:
        for low, high, code in (
            (extracted.daily_rate_min, extracted.daily_rate_max, "daily_rate_currency"),
            (extracted.hourly_rate_min, extracted.hourly_rate_max, "hourly_rate_currency"),
            (extracted.monthly_pay_min, extracted.monthly_pay_max, "monthly_pay_currency"),
            (extracted.budget_min, extracted.budget_max, "budget_currency"),
        ):
            if (low is not None or high is not None) and getattr(extracted, code) is None:
                updates[code] = facts.currency
    source_rate = "monthly_pay_max" in updates
    if not source_rate and (
        extracted.monthly_pay_min is not None or extracted.monthly_pay_max is not None
    ):
        updates.update(budget_min=None, budget_max=None, budget_currency=None)
    elif facts.budget_min is not None or facts.budget_max is not None:
        updates.update(
            budget_min=facts.budget_min,
            budget_max=facts.budget_max,
            budget_currency=facts.currency,
        )
    return updates


# Words that mention remote work ("full TT" included), searched in folded text: an offer using any
# of them states its mode in its own terms, so the place of work it names says nothing more.
_REMOTE_WORDS = re.compile(
    r"remote|tele\s?-?trava|a distance|distanciel|home.?office|home.?based|work(?:ing)? from home"
    r"|\bwfh\b|anywhere|worldwide|a domicile|depuis chez (?:vous|soi)|\btt\b"
)
_MARKUP_AND_SPACES = re.compile(r"[*_`#>\s]+")


def _folded_for_comparison(text: str) -> str:
    """`text` without case, accents, Markdown marks nor spaces, apostrophes made one: a quote the
    model copied with its own spacing or emphasis still matches."""
    return _MARKUP_AND_SPACES.sub("", fold_case_and_accents(text).replace("\u2019", "'"))


def read_place_of_work_as_hybrid(
    extracted: ExtractedOffer, candidate: OfferCandidate
) -> ExtractedOffer:
    """Hybrid for an offer whose own words set where the work happens ("Localisation : Toulouse",
    "un architecte sur Saint-Ouen") and that never mentions remote work, when neither its source
    nor its text states the mode: such work is at least partly on site, and hybrid is the usual
    case (84 to 87% of the offers that are not full remote on Free-Work and Collective, which
    state the mode).

    The place counts only as the offer's own words, which the model quotes and the code checks:
    copied from the title or the full text, at least two words long. The source's location never
    counts, nor a listing's summary that restates it: sites often state full remote in a field
    the text does not repeat (41% of Free-Work's full-remote offers never mention it). The offer
    stays marked to check, as some of these offers are on site.
    """
    work_mode = extracted.work_mode
    if work_mode.remote_policy != RemotePolicy.UNKNOWN or not candidate.has_full_details:
        return extracted
    quote = (work_mode.place_of_work or "").strip()
    own_words = f"{candidate.title}\n{candidate.text}"
    if len(quote.split()) < 2:
        return extracted
    if _folded_for_comparison(quote) not in _folded_for_comparison(own_words):
        return extracted
    if _REMOTE_WORDS.search(fold_case_and_accents(own_words)):
        return extracted
    hybrid = work_mode.model_copy(
        update={"remote_policy": RemotePolicy.HYBRID, "mode_from_place_of_work": True}
    )
    return extracted.model_copy(update={"work_mode": hybrid})


def keep_quoted_time_zone(extracted: ExtractedOffer, candidate: OfferCandidate) -> ExtractedOffer:
    """The offer without its time-zone requirement unless the model quoted the offer's own words
    for it: the requirement can exclude the offer, so one the text does not state never does."""
    requirement = extracted.time_zone
    if requirement is None:
        return extracted
    own_words = _folded_for_comparison(f"{candidate.title}\n{candidate.text}")
    quote = _folded_for_comparison(requirement.quote)
    if quote and quote in own_words:
        return extracted
    return extracted.model_copy(update={"time_zone": None})


# The source fact that states where candidates must live (Himalayas'): a site's own field, which
# the text often does not repeat. No other fact counts: a client's country is not a limit.
CANDIDATE_LOCATION_FACT = "candidates_based_in"


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", fold_case_and_accents(text))


def _holds(words: list[str], quoted: list[str]) -> bool:
    """Whether `quoted` appears in `words` as whole words, in a row."""
    size = len(quoted)
    return any(words[i : i + size] == quoted for i in range(len(words) - size + 1))


def keep_quoted_remote_regions(
    extracted: ExtractedOffer, candidate: OfferCandidate
) -> ExtractedOffer:
    """The offer without its remote regions unless the model quoted the offer's own words for
    them: the regions can exclude the offer (`analysis/work_mode.py`), so a limit read from a
    company's address ("our Warsaw office") rather than stated never does.

    The quote counts as whole words: at least two from the title or the text ("100% Remote
    (Poland)", "EU only"), as a single word such as "US" is found in any English text ("join
    us"); or any part of where the source says candidates must live (`CANDIDATE_LOCATION_FACT`).
    The source's country and locality never count: they place the client, not the candidate."""
    work_mode = extracted.work_mode
    if not work_mode.remote_regions:
        return extracted
    quoted = _words(work_mode.remote_regions_quote or "")
    in_text = len(quoted) >= 2 and _holds(_words(f"{candidate.title}\n{candidate.text}"), quoted)
    stated = str(candidate.facts.extra.get(CANDIDATE_LOCATION_FACT) or "")
    in_facts = bool(quoted) and _holds(_words(stated), quoted)
    if in_text or in_facts:
        return extracted
    unlimited = work_mode.model_copy(update={"remote_regions": [], "remote_regions_quote": None})
    return extracted.model_copy(update={"work_mode": unlimited})


def facts_for_prompt(facts: SourceFacts) -> str:
    """The source's facts as compact JSON for a prompt, empty fields left out, and those that only
    serve the application (where to apply, the form's questions), which judge nothing."""
    return (
        facts.model_dump_json(
            exclude_none=True,
            exclude_defaults=True,
            exclude={"apply_url", "application_questions"},
        )
        or "{}"
    )


def extract_offer(
    candidate: OfferCandidate, llm: LLMClient, metadata: dict[str, Any]
) -> tuple[ExtractedOffer, StepCost]:
    """The facts of the offer's text read by the LLM, the source's facts laid over them, its
    place of work read as hybrid when nothing states the mode, and its time-zone requirement and
    remote regions kept only when quoted from the offer; with the call's cost."""
    messages = build_messages(
        "extract",
        title=candidate.title,
        text=candidate.text[:MAX_ANALYSED_TEXT_CHARS],
        facts=facts_for_prompt(candidate.facts),
    )
    result = llm.invoke_structured("extract", ExtractedOffer, messages, metadata)
    merged = merge_facts(result.parsed, candidate)
    read = read_place_of_work_as_hybrid(merged, candidate)
    checked = keep_quoted_remote_regions(keep_quoted_time_zone(read, candidate), candidate)
    return checked, result.cost
