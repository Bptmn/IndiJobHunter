"""Model benchmark: which model to use for each LLM step, for what quality and cost.

Two parts:
1. `collect_sample`: read the sources with a profile and keywords, keep the new offers the code
   filters let through (the only ones a model ever sees), draw a sample spread over the sources
   by their volume, and complete each one from its detail page. No LLM is called.
2. `benchmark_models`: a reference model answers each step once, then every candidate model
   answers the same calls, and its answers are compared with the reference's. Relevance is
   rated on the offers as listed; extraction and score on the detailed offers the reference
   found relevant, the score reading the reference's extraction, so each step is measured
   alone. Every call is billed against a budget: once it is spent, the remaining calls are
   skipped and counted as such.

The reference is a strong model, not a human label: agreement measures how far a cheaper model
strays from it, and the disagreements are what a person should read.
"""

import math
import random
import threading
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from indijobhunter.analysis.extract import extract_offer
from indijobhunter.analysis.pipeline import pre_filter_offer
from indijobhunter.analysis.relevance import rate_relevance
from indijobhunter.analysis.scoring import rate_criteria
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import RelevanceConfig, Settings, StepModelConfig
from indijobhunter.dedup import dedup_keys, offer_id_for
from indijobhunter.domain.items import ExtractedOffer, OfferCandidate, TimeZoneRequirement
from indijobhunter.domain.results import RelevanceVerdict, ScoreResult, StepCost
from indijobhunter.llm.client import LLMClient, LLMStepError, RoutedLLMClient
from indijobhunter.sources.base import SearchRequest, SearchScope, Source, SourceError

STEPS = ("relevance", "extract", "score")
RATE_TOLERANCE = 0.05  # two daily rates within 5% of each other are the same rate


class SampleOffer(BaseModel):
    """One offer of the sample: as its source lists it, and completed from its detail page."""

    listed: OfferCandidate
    detailed: OfferCandidate


# 1. The sample ---------------------------------------------------------------------------------


def collect_sample(
    sources: list[Source],
    profile: Profile,
    keywords: list[str],
    since: datetime,
    max_offers: int,
    seed: int = 0,
) -> tuple[list[SampleOffer], dict[str, int]]:
    """The sample, and how many offers each source had after the code filters.

    A source that fails is left out (its count is 0). Duplicates across sources are kept once,
    by their exact keys.
    """
    by_source: dict[str, list[OfferCandidate]] = {}
    seen_keys: set[str] = set()
    for source in sources:
        request = SearchRequest(
            since=since,
            keywords=tuple(keywords) if source.supports_keywords else (),
            scope=SearchScope.from_profile(profile),
        )
        try:
            items = source.fetch_offers(request).items
        except SourceError:
            items = []
        kept: list[OfferCandidate] = []
        for item in sorted(items, key=lambda i: (i.published_at, i.native_id)):
            candidate = OfferCandidate.from_raw_item(item)
            keys = dedup_keys(candidate)
            if seen_keys.intersection(keys):
                continue
            seen_keys.update(keys)
            if pre_filter_offer(candidate, offer_id_for(candidate), profile, "benchmark") is None:
                kept.append(candidate)
        by_source[source.name] = kept
    available = {name: len(offers) for name, offers in by_source.items()}
    drawn = draw_by_volume(by_source, max_offers, random.Random(seed))
    details = {source.name: source for source in sources}
    sample = [
        SampleOffer(listed=candidate, detailed=_with_details(details[candidate.source], candidate))
        for candidate in drawn
    ]
    return sample, available


def draw_by_volume[T](by_source: dict[str, list[T]], total: int, rng: random.Random) -> list[T]:
    """At most `total` items, each source's share following its volume (at least one each)."""
    volume = sum(len(items) for items in by_source.values())
    if volume <= total:
        return [item for items in by_source.values() for item in items]
    quotas = {
        name: max(1, round(total * len(items) / volume)) if items else 0
        for name, items in by_source.items()
    }
    while sum(quotas.values()) > total:  # rounding up may overshoot by a few
        largest = max(quotas, key=lambda name: quotas[name])
        quotas[largest] -= 1
    return [item for name, items in by_source.items() for item in rng.sample(items, quotas[name])]


def _with_details(source: Source, candidate: OfferCandidate) -> OfferCandidate:
    if candidate.has_full_details:
        return candidate
    try:
        return source.fetch_offer_details(candidate)
    except SourceError:
        return candidate


def save_sample(sample: list[SampleOffer], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(offer.model_dump_json() + "\n" for offer in sample), "utf-8")


def load_sample(path: Path) -> list[SampleOffer]:
    return [
        SampleOffer.model_validate_json(line)
        for line in path.read_text("utf-8").splitlines()
        if line.strip()
    ]


# 2. Calls under a budget ----------------------------------------------------------------------


class Budget:
    """Dollars the benchmark may spend; shared by the parallel calls."""

    def __init__(self, limit_usd: float) -> None:
        self.limit_usd = limit_usd
        self.spent_usd = 0.0
        self._lock = threading.Lock()

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return self.spent_usd >= self.limit_usd

    def charge(self, costs: Iterable[StepCost]) -> None:
        with self._lock:
            self.spent_usd += sum(c.cost_usd or 0.0 for c in costs)


@dataclass
class CallOutcome[T]:
    """One model's answer to one call: its value, or why there is none, and what it cost."""

    value: T | None = None
    error: str | None = None
    skipped: bool = False  # the budget was spent before the call
    costs: list[StepCost] = field(default_factory=list)


def call_all[T](
    calls: list[Callable[[], tuple[T, StepCost]]], budget: Budget, max_workers: int
) -> list[CallOutcome[T]]:
    """Run the calls in parallel, in order; once the budget is spent, the rest are skipped."""

    def run(call: Callable[[], tuple[T, StepCost]]) -> CallOutcome[T]:
        if budget.exhausted:
            return CallOutcome(skipped=True)
        try:
            value, cost = call()
        except LLMStepError as error:
            budget.charge(error.costs)
            return CallOutcome(error=str(error), costs=list(error.costs))
        budget.charge([cost])
        return CallOutcome(value=value, costs=[cost])

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        return list(pool.map(run, calls))


def client_for(step: str, model: str, json_schema: bool = False) -> LLMClient:
    """A client calling `model` (an OpenRouter id) for `step`, without fallback; `json_schema`
    for a model that rejects a forced tool call (see `ModelSpec.structured_output`)."""
    spec = StepModelConfig(
        model=model,
        structured_output="json_schema" if json_schema else "function_calling",
    )
    return RoutedLLMClient({step: spec})


# 3. Comparisons with the reference ------------------------------------------------------------


class ModelResult(BaseModel):
    """How one model did on one step, compared with the reference."""

    step: str
    model: str
    calls: int
    answered: int
    errors: int
    skipped: int
    cost_usd: float
    input_tokens: int
    output_tokens: int
    # Step-specific measures (see `relevance_measures`, `extraction_measures`, `score_measures`).
    measures: dict[str, float | None]

    @property
    def cost_per_call_usd(self) -> float | None:
        return self.cost_usd / self.answered if self.answered else None


def _summary(
    step: str, model: str, outcomes: list[CallOutcome[Any]], measures: dict[str, float | None]
) -> ModelResult:
    costs = [c for o in outcomes for c in o.costs]
    return ModelResult(
        step=step,
        model=model,
        calls=len(outcomes),
        answered=sum(o.value is not None for o in outcomes),
        errors=sum(o.error is not None for o in outcomes),
        skipped=sum(o.skipped for o in outcomes),
        cost_usd=sum(c.cost_usd or 0.0 for c in costs),
        input_tokens=sum(c.input_tokens for c in costs),
        output_tokens=sum(c.output_tokens for c in costs),
        measures=measures,
    )


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def relevance_measures(
    reference: list[RelevanceVerdict | None], candidate: list[RelevanceVerdict | None]
) -> dict[str, float | None]:
    """Agreement on keep or drop, offers the reference keeps that the model drops (the costly
    mistake: a good mission never shown), offers it keeps that the reference drops, and the mean
    gap between ratings. Only offers both answered count."""
    pairs = [(r, c) for r, c in zip(reference, candidate, strict=True) if r and c]
    kept_by_reference = sum(r.passed for r, _ in pairs)
    dropped_by_reference = len(pairs) - kept_by_reference
    false_drops = sum(r.passed and not c.passed for r, c in pairs)
    false_keeps = sum(c.passed and not r.passed for r, c in pairs)
    return {
        "agreement": _ratio(sum(r.passed == c.passed for r, c in pairs), len(pairs)),
        "false_drops": float(false_drops),
        "false_drop_rate": _ratio(false_drops, kept_by_reference),
        "false_keep_rate": _ratio(false_keeps, dropped_by_reference),
        "rating_gap": _mean([abs(r.rating - c.rating) for r, c in pairs]),
    }


def _same_rate(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return left is right
    return abs(left - right) <= RATE_TOLERANCE * max(left, right)


def _same_time_zone(left: TimeZoneRequirement | None, right: TimeZoneRequirement | None) -> bool:
    """The same zones asked for: the filter compares the offsets, not the quote."""
    if left is None or right is None:
        return left is right
    return (left.utc_offset_min, left.utc_offset_max) == (
        right.utc_offset_min,
        right.utc_offset_max,
    )


EXTRACTED_FIELDS: dict[str, Callable[[ExtractedOffer, ExtractedOffer], bool]] = {
    # The facts the qualification's code filters exclude on (`analysis/pipeline.py`), each as the
    # filter reads it, then the language (an exclusion of the profile).
    "remote_policy": lambda r, c: r.work_mode.remote_policy == c.work_mode.remote_policy,
    "remote_regions": lambda r, c: (
        set(r.work_mode.remote_regions) == set(c.work_mode.remote_regions)
    ),
    "contract_types": lambda r, c: set(r.contract_types) == set(c.contract_types),
    "duration": lambda r, c: r.duration == c.duration,  # the bucket, after the source's facts
    "daily_rate_min": lambda r, c: _same_rate(r.daily_rate_min, c.daily_rate_min),
    "daily_rate_max": lambda r, c: _same_rate(r.daily_rate_max, c.daily_rate_max),
    "hourly_rate_min": lambda r, c: _same_rate(r.hourly_rate_min, c.hourly_rate_min),
    "hourly_rate_max": lambda r, c: _same_rate(r.hourly_rate_max, c.hourly_rate_max),
    "monthly_pay_max": lambda r, c: _same_rate(r.monthly_pay_max, c.monthly_pay_max),
    "budget_max": lambda r, c: _same_rate(r.budget_max, c.budget_max),
    "time_zone": lambda r, c: _same_time_zone(r.time_zone, c.time_zone),
    "language": lambda r, c: (r.language or "").casefold() == (c.language or "").casefold(),
}


def extraction_measures(
    reference: list[ExtractedOffer | None], candidate: list[ExtractedOffer | None]
) -> dict[str, float | None]:
    """Share of offers where each decisive field matches the reference, and their mean."""
    pairs = [(r, c) for r, c in zip(reference, candidate, strict=True) if r and c]
    measures = {
        name: _ratio(sum(same(r, c) for r, c in pairs), len(pairs))
        for name, same in EXTRACTED_FIELDS.items()
    }
    measures["fields_matched"] = _mean([v for v in measures.values() if v is not None])
    return measures


def score_measures(
    reference: list[ScoreResult | None], candidate: list[ScoreResult | None]
) -> dict[str, float | None]:
    """Rank correlation of the scores with the reference's (Spearman) and mean score gap."""
    pairs = [(r, c) for r, c in zip(reference, candidate, strict=True) if r and c]
    return {
        "spearman": spearman([r.score for r, _ in pairs], [c.score for _, c in pairs]),
        "score_gap": _mean([abs(r.score - c.score) for r, c in pairs]),
    }


def _mean(values: list[float] | list[int]) -> float | None:
    return sum(values) / len(values) if values else None


def _ranks(values: list[float] | list[int]) -> list[float]:
    """Ranks from 1, ties sharing their mean rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for position in range(start, end + 1):
            ranks[order[position]] = (start + end) / 2 + 1
        start = end + 1
    return ranks


def spearman(left: list[float] | list[int], right: list[float] | list[int]) -> float | None:
    """Spearman's rank correlation; None under 3 pairs or when one side does not vary."""
    if len(left) < 3:
        return None
    a, b = _ranks(left), _ranks(right)
    mean_a, mean_b = sum(a) / len(a), sum(b) / len(b)
    covariance = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b, strict=True))
    spread = math.sqrt(sum((x - mean_a) ** 2 for x in a) * sum((y - mean_b) ** 2 for y in b))
    return covariance / spread if spread else None


# 4. The benchmark -----------------------------------------------------------------------------


class BenchmarkReport(BaseModel):
    reference: str
    offers: int
    relevant_offers: int  # kept by the reference and drawn for extraction and score
    budget_usd: float
    spent_usd: float
    results: list[ModelResult]


def benchmark_models(
    sample: list[SampleOffer],
    profile: Profile,
    relevance: RelevanceConfig,
    reference: str,
    candidates: dict[str, list[str]],
    budget: Budget,
    max_workers: int = 8,
    client: Callable[[str, str], LLMClient] = client_for,
    max_relevant: int = 40,
) -> BenchmarkReport:
    """Run the reference, then each candidate model, on each step (see the module docstring).

    Extraction and score run on at most `max_relevant` of the offers the reference keeps,
    spread over the sources, so the reference's costlier calls leave budget for the candidates.
    """
    metadata = {"command": "benchmark-models"}
    results: list[ModelResult] = []

    def relevance_calls(model: str) -> list[CallOutcome[RelevanceVerdict]]:
        llm = client("relevance", model)
        return call_all(
            [
                partial(
                    rate_relevance,
                    o.listed,
                    profile,
                    relevance,
                    llm,
                    metadata,
                )
                for o in sample
            ],
            budget,
            max_workers,
        )

    reference_relevance = relevance_calls(reference)
    reference_verdicts = [o.value for o in reference_relevance]
    results.append(_summary("relevance", reference, reference_relevance, {}))
    kept: dict[str, list[SampleOffer]] = {}
    for offer, verdict in zip(sample, reference_verdicts, strict=True):
        if verdict and verdict.passed:
            kept.setdefault(offer.listed.source, []).append(offer)
    relevant = draw_by_volume(kept, max_relevant, random.Random(0))

    def extract_calls(model: str) -> list[CallOutcome[ExtractedOffer]]:
        llm = client("extract", model)
        return call_all(
            [partial(extract_offer, o.detailed, llm, metadata) for o in relevant],
            budget,
            max_workers,
        )

    reference_extraction = extract_calls(reference)
    reference_extracted = [o.value for o in reference_extraction]
    results.append(_summary("extract", reference, reference_extraction, {}))

    # The score reads the reference's extraction, so a weak extractor does not blur it.
    scorable = [
        (offer, extracted)
        for offer, extracted in zip(relevant, reference_extracted, strict=True)
        if extracted is not None
    ]

    def score_calls(model: str) -> list[CallOutcome[ScoreResult]]:
        llm = client("score", model)
        return call_all(
            [partial(rate_criteria, o.detailed, e, profile, llm, metadata) for o, e in scorable],
            budget,
            max_workers,
        )

    reference_scoring = score_calls(reference)
    reference_scores = [o.value for o in reference_scoring]
    results.append(_summary("score", reference, reference_scoring, {}))

    for model in candidates.get("relevance", []):
        rated = relevance_calls(model)
        measures = relevance_measures(reference_verdicts, [o.value for o in rated])
        results.append(_summary("relevance", model, rated, measures))
    for model in candidates.get("extract", []):
        read = extract_calls(model)
        measures = extraction_measures(reference_extracted, [o.value for o in read])
        results.append(_summary("extract", model, read, measures))
    for model in candidates.get("score", []):
        scored = score_calls(model)
        measures = score_measures(reference_scores, [o.value for o in scored])
        results.append(_summary("score", model, scored, measures))

    return BenchmarkReport(
        reference=reference,
        offers=len(sample),
        relevant_offers=len(relevant),
        budget_usd=budget.limit_usd,
        spent_usd=budget.spent_usd,
        results=results,
    )


def offers_per_source(sample: list[SampleOffer]) -> dict[str, int]:
    return dict(Counter(offer.listed.source for offer in sample))


def format_report(report: BenchmarkReport) -> str:
    """The report as Markdown tables, one per step, the reference first."""
    lines = [
        f"Reference: {report.reference}; {report.offers} offers, {report.relevant_offers} kept "
        f"by the reference; spent ${report.spent_usd:.4f} of ${report.budget_usd:.2f}.",
    ]
    for step in STEPS:
        rows = [r for r in report.results if r.step == step]
        if not rows:
            continue
        keys = sorted({key for r in rows for key in r.measures})
        lines += ["", f"### {step}", ""]
        header = ["model", "answered", "errors", "skipped", "$/call", "in tok/call", *keys]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "---|" * len(header))
        for r in rows:
            per_call = r.cost_per_call_usd
            tokens = r.input_tokens / r.answered if r.answered else None
            cells = [
                r.model,
                str(r.answered),
                str(r.errors),
                str(r.skipped),
                f"{per_call:.6f}" if per_call is not None else "-",
                f"{tokens:.0f}" if tokens is not None else "-",
                *[_cell(r.measures.get(key)) for key in keys],
            ]
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _cell(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def settings_relevance(settings: Settings, threshold: int | None) -> RelevanceConfig:
    """The relevance filter of the settings, with another threshold when given."""
    if threshold is None:
        return settings.relevance_prefilter
    return settings.relevance_prefilter.model_copy(update={"threshold": threshold})
