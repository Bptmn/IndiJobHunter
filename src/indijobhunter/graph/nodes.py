"""Nodes and routers of the run graph, in run order.

Memory (the LangGraph store) is only read and written by the non-parallel nodes:
`summarize_triage`, `plan_collection`, `pre_filter_offers` and `emit_and_commit`. The branches
started with `Send` (`collect_offers` per source, `analyse_offer` per offer, whose steps are
`rate_relevance`, `fetch_offer_details` and `qualify_offer`) only call sources and LLMs, so
parallel runs never race on the store. Every list built from parallel results is sorted first, so
merges and canonical offers do not depend on thread completion order.

In LangSmith, a run is one trace (graph/build.py), in which the branch of each offer's relevance
and qualification is named after the offer and tagged with its outcome
(docs/models-and-costs.md).
"""

import functools
import logging
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from langgraph.runtime import Runtime
from langgraph.types import Send
from langsmith import get_current_run_tree, traceable

from indijobhunter.analysis import pipeline, triage_summary
from indijobhunter.dedup import (
    FUZZY_THRESHOLD,
    FUZZY_WINDOW_DAYS,
    dedup_keys,
    fuzzy_find,
    listed_by_another_source,
    native_key,
    normalize_text,
    offer_id_for,
    site_key,
)
from indijobhunter.domain.items import OfferCandidate, RawItem
from indijobhunter.domain.output import (
    MAX_LOOKBACK_DAYS,
    SEEN_OFFERS_RETENTION_DAYS,
    Event,
    KeywordYield,
    MergeRule,
    OfferEvent,
    OfferMergedEvent,
    OfferStatus,
    QualifiedOffer,
    RunCompletedEvent,
    RunSummary,
    SourceErrorKind,
    SourceFailedEvent,
    TriageLearning,
    TriageOutcome,
)
from indijobhunter.domain.results import OfferInProgress, OfferToRate
from indijobhunter.domain.triage import TriageSummary
from indijobhunter.graph.progress import SourceProgress, SourceStep
from indijobhunter.graph.state import (
    CollectPayload,
    OfferOutcome,
    OfferPayload,
    OfferState,
    RunContext,
    RunState,
    SourceFailure,
)
from indijobhunter.llm.client import LLMStepError
from indijobhunter.memory import CollectedWith, Memory, SeenOffer
from indijobhunter.sources.base import (
    CollectionStopped,
    FetchResult,
    SearchRequest,
    SearchScope,
    Source,
    SourceError,
    reading_until_the_run_ends,
)

logger = logging.getLogger(__name__)

_RULE_BY_KEY_PREFIX: dict[str, MergeRule] = {
    "site": "site_key",
    "url": "url",
    "native": "native_id",
}
_RECORDED_STATUSES = (OfferStatus.QUALIFIED, OfferStatus.EXCLUDED)


def _memory_of_run(runtime: Runtime[RunContext]) -> Memory:
    assert runtime.store is not None, "the run graph must be compiled with a store"
    context = runtime.context
    return Memory(runtime.store, context.profile_key)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _report_source_progress(
    runtime: Runtime[RunContext],
    node: SourceStep,
    source: str,
    event: Literal["started", "advanced", "finished", "failed"],
    *,
    count: int = 0,
    total: int | None = None,
) -> None:
    """Tell how far `source` has gone in `node`, on LangGraph's `custom` stream (graph/progress.py);
    nothing happens when the run is not streamed that way."""
    runtime.stream_writer(
        SourceProgress(
            node=node, source=source, event=event, count=count, total=total, at=_utc_now()
        )
    )


def _candidate_sort_key(candidate: OfferCandidate) -> tuple[datetime, str]:
    return candidate.published_at, candidate.candidate_id


def _to_rate_sort_key(offer: OfferToRate) -> tuple[datetime, str]:
    return _candidate_sort_key(offer.candidate)


def _rule_for(key: str) -> MergeRule:
    return _RULE_BY_KEY_PREFIX[key.split(":", 1)[0]]


def _same_keywords(left: list[str], right: list[str]) -> bool:
    return {k.casefold() for k in left} == {k.casefold() for k in right}


def _read_with_this_run(
    collected: CollectedWith | None, source: Source, fingerprint: str, keywords: list[str]
) -> bool:
    """Whether `source` last read its whole window with the run's profile and, when it searches
    by keyword, the run's keywords."""
    if collected is None or collected.profile != fingerprint:
        return False
    if not source.supports_keywords:
        return True
    return collected.keywords is not None and _same_keywords(collected.keywords, keywords)


def _judged_for_this_profile(seen: SeenOffer, fingerprint: str) -> bool:
    """Whether memory's verdict on `seen` holds for the run's profile: a qualified offer's always
    (the inbox holds it), an excluded one's only under the profile that excluded it."""
    return seen.excluded_under is None or seen.excluded_under == fingerprint


# 1. Sum up the user's recent triage ------------------------------------------------------


def summarize_triage(state: RunState, runtime: Runtime[RunContext]) -> RunState:  # noqa: ARG001
    """Sum up the offers the user lately kept or dismissed, for the score to read as a hint.

    No summary below `MIN_DECISIONS` telling decisions (a CLI run has none). The last summary,
    in memory, is reused while its decisions, the profile, the prompt and the step's model are the
    same, so a run pays for a new one only when the triage or its model changed; the new one is
    kept by `emit_and_commit`.
    A failed summary leaves the run without one: it is a hint, never a reason to stop the run.
    """
    ctx = runtime.context
    ctx.raise_if_stopped_or_paused()
    decisions = triage_summary.decisions_to_summarize(ctx.recent_triage)

    def triage_learning_of(outcome: TriageOutcome, text: str = "") -> TriageLearning:
        return TriageLearning(
            outcome=outcome, decisions=len(decisions), patterns=triage_summary.count_patterns(text)
        )

    if len(decisions) < triage_summary.MIN_DECISIONS:
        return {"triage_summary": "", "triage_learning": triage_learning_of("too_few")}
    model = ctx.settings.models[triage_summary.STEP]
    fingerprint = triage_summary.triage_fingerprint(decisions, ctx.profile, model)
    last = _memory_of_run(runtime).get_triage_summary()
    if last is not None and last.fingerprint == fingerprint:
        reused = triage_learning_of("reused", last.text)
        return {"triage_summary": last.text, "triage_learning": reused}
    try:
        text, cost = triage_summary.summarize_triage(
            decisions, ctx.profile, ctx.llm, {"run_id": ctx.run_id}
        )
    except LLMStepError as error:
        # Each attempt is logged by the client, by its type only: the error's own message may
        # quote the model's answer, drawn from the user's notes and third-party offers.
        logger.warning("run %s: the triage summary failed, the run goes on without it", ctx.run_id)
        return {
            "triage_summary": "",
            "triage_summary_costs": error.costs,
            "triage_learning": triage_learning_of("failed"),
        }
    return {
        "triage_summary": text,
        "made_triage_summary": TriageSummary(fingerprint=fingerprint, text=text),
        "triage_summary_costs": [cost],
        "triage_learning": triage_learning_of("learned", text),
    }


# 2. Plan the collection -----------------------------------------------------------------


def plan_collection(state: RunState, runtime: Runtime[RunContext]) -> RunState:  # noqa: ARG001
    """Decide where each source restarts: its cursor, or the run's lookback window without one
    (the last day, `DEFAULT_LOOKBACK_DAYS`, unless the run was started to read further back, as
    a first run is, the onboarding's or the inbox's fresh start: `RunContext.lookback_days`).

    The parameters themselves (profile, keywords, sources, settings) come with the run context;
    this node adds what memory knows. A source also reads the lookback window again when the
    profile differs from the one it last read that window with, so the offers a former profile
    excluded come again for `pre_filter_offers` to judge; and a source that searches by keyword,
    when the run's keywords differ from those it last read it with, as offers matching only a new
    keyword may predate its cursor. No source reads further back than `MAX_LOOKBACK_DAYS`, even
    from a cursor left by a run weeks ago: a run after a long pause costs at most a first run of
    that many days. A run of an ended run's failed sources again counts the lookback window from
    that run's start, so a source with nothing read yet reads what that run would have read. A
    run of the window only (`RunContext.window_only`) reads its window from every source,
    whatever its cursor.
    """
    runtime.context.raise_if_stopped_or_paused()
    ctx = runtime.context
    memory = _memory_of_run(runtime)
    fingerprint = ctx.profile.fingerprint()
    window_ends = ctx.rerun_of.started_at if ctx.rerun_of is not None else ctx.started_at
    lookback_since = window_ends - timedelta(days=ctx.lookback_days)
    oldest_since = ctx.started_at - timedelta(days=MAX_LOOKBACK_DAYS)
    plan: dict[str, datetime] = {}
    for name in sorted(ctx.sources):
        cursor = None if ctx.window_only else memory.get_cursor(name)
        since = cursor or lookback_since
        collected = memory.get_collected_with(name)
        if not _read_with_this_run(collected, ctx.sources[name], fingerprint, ctx.search_keywords):
            since = min(since, lookback_since)
        plan[name] = max(since, oldest_since)
    return {"collection_plan": plan}


# 3. Collect the offers of each source ---------------------------------------------------


def send_to_sources(state: RunState) -> list[Send] | Literal["pre_filter_offers"]:
    """One `collect_offers` branch per planned source, or straight on when there is none."""
    plan = state.get("collection_plan", {})
    if not plan:
        return "pre_filter_offers"
    return [
        Send("collect_offers", CollectPayload(source_name=name, since=since))
        for name, since in plan.items()
    ]


def without_library_errors[T, R](call: Callable[[T], R]) -> Callable[[T], R]:
    """`call`, its `SourceError` raised again without the library error it came from, and the
    run's stop without the failure it met.

    LangSmith records the error of a traced call with its whole chain, and a library's message
    may name the proxy's address, its credentials too when `HTTP_PROXY` is malformed: the
    source's own message, written to leave it out, is all a trace keeps (`AGENTS.md`,
    "Architecture rules": the proxy is reached on purpose only). The logs read that message alone
    as well. A stop met during the wait before a retry is raised while the failure is handled,
    so it carries that failure, and the library error under it, as its context: it is raised
    anew, alone."""

    @functools.wraps(call)
    def call_without_library_errors(argument: T) -> R:
        try:
            return call(argument)
        except SourceError as error:
            raise SourceError(error.kind, error.message) from None
        except CollectionStopped:
            raise CollectionStopped() from None

    return call_without_library_errors


def collect_offers(state: CollectPayload, runtime: Runtime[RunContext]) -> RunState:
    """Fetch one source. Any failure is reported for this source and never stops the run."""
    runtime.context.raise_if_stopped_or_paused()
    name = state["source_name"]
    run_id = runtime.context.run_id
    source = runtime.context.sources[name]
    request = SearchRequest(
        since=state["since"],
        keywords=tuple(runtime.context.search_keywords) if source.supports_keywords else (),
        scope=SearchScope.from_profile(runtime.context.profile),
    )
    # One named span per source in LangSmith: its duration and volume, not its items.
    fetch_offers = traceable(
        name=f"source:{name}",
        run_type="retriever",
        process_inputs=lambda _inputs: {"since": str(request.since), "keywords": request.keywords},
        process_outputs=_fetch_result_for_trace,
    )(without_library_errors(source.fetch_offers))
    # A collection is one call, minutes long for some sites: the run tells which sources are
    # still reading.
    _report_source_progress(runtime, "collect_offers", name, "started")
    try:
        with reading_until_the_run_ends(runtime.context.is_ending):
            result = fetch_offers(request)
    except CollectionStopped:
        # The run is stopping or pausing: the source ended at its next request or wait, and the
        # run ends as at the start of a branch.
        runtime.context.raise_if_stopped_or_paused()
        raise
    except SourceError as error:
        logger.warning("run %s: %s failed (%s): %s", run_id, name, error.kind, error.message)
        _report_source_progress(runtime, "collect_offers", name, "failed")
        failure = SourceFailure(source=name, kind=error.kind, message=error.message)
        return {"failures": [failure]}
    except Exception as error:  # a bug in a source must not stop the other sources
        logger.exception("run %s: %s failed unexpectedly", run_id, name)
        _report_source_progress(runtime, "collect_offers", name, "failed")
        failure = SourceFailure(
            source=name, kind=SourceErrorKind.UNEXPECTED_FORMAT, message=repr(error)
        )
        return {"failures": [failure]}
    _report_source_progress(runtime, "collect_offers", name, "finished", count=len(result.items))
    logger.info(
        "run %s: %s collected %d items%s",
        run_id,
        name,
        len(result.items),
        " (stopped before the start of its window)" if result.truncated else "",
    )
    update: RunState = {"raw_items": result.items}
    if result.new_cursor is not None:
        update["cursors"] = {name: result.new_cursor}
    if result.truncated:
        update["truncated_sources"] = [name]
    return update


def _fetch_result_for_trace(result: Any) -> dict[str, Any]:
    """What the source span shows of a collection: its volume, not its offers."""
    if not isinstance(result, FetchResult):
        return {}
    return {
        "items": len(result.items),
        "truncated": result.truncated,
        "new_cursor": str(result.new_cursor),
        "per_keyword": dict(Counter(k for item in result.items for k in item.keywords)),
    }


# 4. Pre-filter in code: duplicates, offers already seen, code filters --------------------


def _candidates_from(items: list[RawItem]) -> list[OfferCandidate]:
    """The collected items as candidates, in a stable order, each item once.

    A paginated feed can return one item on two pages: the first one is kept.
    """
    candidates: list[OfferCandidate] = []
    seen_items: set[tuple[str, str]] = set()
    for item in sorted(items, key=lambda i: (i.published_at, i.source, i.native_id)):
        if (item.source, item.native_id) not in seen_items:
            seen_items.add((item.source, item.native_id))
            candidates.append(OfferCandidate.from_raw_item(item))
    return candidates


def _seen_record(
    offer_id: str,
    candidate: OfferCandidate,
    client: str | None,
    seen_at: datetime,
    excluded_under: str | None = None,
) -> SeenOffer:
    return SeenOffer(
        offer_id=offer_id,
        keys=dedup_keys(candidate),
        title_norm=normalize_text(candidate.title) or "",
        client_norm=normalize_text(client),
        sources=[candidate.source],
        urls=[candidate.url] if candidate.url else [],
        first_seen_at=seen_at,
        last_seen_at=seen_at,
        excluded_under=excluded_under,
    )


def _offer_merged_event(
    ctx: RunContext,
    candidate: OfferCandidate,
    offer_id: str,
    rule: MergeRule,
    similarity: float | None = None,
) -> OfferMergedEvent:
    return OfferMergedEvent(
        type="offer_merged",
        run_id=ctx.run_id,
        profile_key=ctx.profile_key,
        emitted_at=_utc_now(),
        offer_id=offer_id,
        merged_candidate_id=candidate.candidate_id,
        source=candidate.source,
        url=candidate.url,
        rule=rule,
        similarity=similarity,
        found_signed_in=candidate.found_signed_in,
    )


def pre_filter_offers(state: RunState, runtime: Runtime[RunContext]) -> RunState:
    """Keep the new offers worth an LLM call, in code only.

    In order, a candidate is:
    - left aside if memory already knows it under its own id (the same item fetched again),
      and counted as already seen, like an item a feed listed twice in this run;
    - merged into a known offer sharing an exact key (URL key, URL, id), from memory or this run;
      memory's offers count only when their verdict holds for the run's profile: an offer another
      profile excluded is judged again, as if new (the planner has the sources read their window
      again after a profile change, so they bring it back);
      an aggregator's copy of another source's offer comes after that source's own items, so
      the offer is analysed as its site states it (Collective takes Free-Work's offers without
      their work mode or contract);
    - merged into an offer with a similar title and the same company, from any source (an
      aggregator lists one mission twice), seen within `FUZZY_WINDOW_DAYS` or this run (the
      company is the one its source states);
    - excluded by what its source states (title, language of its text, work mode, contract,
      duration, daily rate, and the budget of an offer listed in full);
    - otherwise kept for the relevance filter. `--limit` keeps only the newest ones.
    """
    runtime.context.raise_if_stopped_or_paused()
    ctx = runtime.context
    memory = _memory_of_run(runtime)
    raw_items = state.get("raw_items", [])
    candidates = _candidates_from(raw_items)
    already_seen = len(raw_items) - len(candidates)
    fingerprint = ctx.profile.fingerprint()

    def holds(seen: SeenOffer) -> bool:
        return _judged_for_this_profile(seen, fingerprint)

    recent = memory.recent_seen(ctx.started_at - timedelta(days=FUZZY_WINDOW_DAYS))
    pool = [seen for seen in recent if holds(seen)]
    run_offer_by_key: dict[str, str] = {}
    merges: list[OfferMergedEvent] = []
    excluded: list[QualifiedOffer] = []
    seen_again: list[OfferCandidate] = []
    to_rate: list[OfferToRate] = []
    for candidate in sorted(candidates, key=listed_by_another_source):  # stable: dates stay
        keys = dedup_keys(candidate)
        known = memory.find_by_keys(keys, holds)
        if known is not None:
            seen, key = known
            if native_key(candidate) not in seen.keys:
                merges.append(_offer_merged_event(ctx, candidate, seen.offer_id, _rule_for(key)))
            else:
                already_seen += 1
                seen_again.append(candidate)
            continue
        run_key = next((key for key in keys if key in run_offer_by_key), None)
        if run_key is not None:
            offer_id = run_offer_by_key[run_key]
            merges.append(_offer_merged_event(ctx, candidate, offer_id, _rule_for(run_key)))
            continue
        company = candidate.facts.company
        match = fuzzy_find(candidate.title, company, pool, FUZZY_THRESHOLD)
        if match is not None:
            seen, similarity = match
            merges.append(_offer_merged_event(ctx, candidate, seen.offer_id, "fuzzy", similarity))
            continue

        offer_id = offer_id_for(candidate)
        run_offer_by_key.update(dict.fromkeys(keys, offer_id))
        pool.append(_seen_record(offer_id, candidate, company, ctx.started_at))
        stopped = pipeline.pre_filter_offer(candidate, offer_id, ctx.profile, ctx.run_id)
        if stopped is not None:
            excluded.append(stopped)
        else:
            to_rate.append(OfferToRate(offer_id=offer_id, candidate=candidate))

    if ctx.limit is not None:
        newest = sorted(to_rate, key=_to_rate_sort_key, reverse=True)[: ctx.limit]
        to_rate = sorted(newest, key=_to_rate_sort_key)
    if get_current_run_tree() is not None:  # untraced, nothing is built
        _trace_offers_left_aside(excluded, merges, seen_again, candidates)
    return {
        "candidates": candidates,
        "merges": merges,
        "already_seen_count": already_seen,
        "results": excluded,
        "to_rate": to_rate,
    }


# The run's trace records the state's lists by their length (`graph/build.py`), and only an offer a
# model reads has a branch of its own: the offers left aside here are traced as one line each,
# without their text, so why an offer never reached a model can still be read in LangSmith.
@traceable(name="offers_left_aside", process_inputs=lambda _inputs: {})
def _trace_offers_left_aside(
    excluded: list[QualifiedOffer],
    merges: list[OfferMergedEvent],
    seen_again: list[OfferCandidate],
    candidates: list[OfferCandidate],
) -> dict[str, list[dict[str, Any]]]:
    """The offers `pre_filter_offers` left aside, by why: excluded by a code filter (with the
    title word, the language or the work-mode reasons), merged into a known offer, or already
    read by an earlier run. Each line names the offer by its address and the part of it that
    names the offer (`address_key`), which a search of the span's output finds by eye: these
    offers have no run of their own, so no metadata field to match."""
    by_id = {candidate.candidate_id: candidate for candidate in candidates}

    def merged_offer(merge: OfferMergedEvent) -> dict[str, Any]:
        candidate = by_id.get(merge.merged_candidate_id)
        if candidate is None:
            return {"title": None}
        return {"title": candidate.title, **_where_listed(candidate)}

    return {
        "excluded": [
            {
                "title": offer.title,
                "source": offer.candidate.source,
                **_where_listed(offer.candidate),
                "stage": offer.excluded_at,
                "detail": offer.title_exclusion
                or offer.offer_language
                or (", ".join(offer.work_mode.reasons) if offer.work_mode else None),
            }
            for offer in excluded
        ],
        "merged": [
            {
                **merged_offer(merge),
                "source": merge.source,
                "into": merge.offer_id,
                "rule": merge.rule,
                "similarity": merge.similarity,
            }
            for merge in merges
        ],
        "already_seen": [
            {"title": candidate.title, "source": candidate.source, **_where_listed(candidate)}
            for candidate in seen_again
        ],
    }


# The branches of one offer in LangSmith ---------------------------------------------------

OfferStage = Literal["relevance", "qualification"]
_BRANCH_TITLE_CHARS = 80
# The tag of the run that holds one offer's whole way, so a search lists one line per offer.
OFFER_RUN_TAG = "offer"


def _where_listed(offer: OfferCandidate) -> dict[str, str]:
    """Where the offer is listed: its address, and the part of it that names the offer
    (`address_key`), as the source of that site reads it in any of its addresses for one offer
    (`dedup.site_key`, without its `site:<site>:` prefix: LinkedIn's number, Upwork's digits
    after `~`...). LangSmith's full-text search indexes neither addresses nor numbers alone, and
    an address seen on a site often differs from the one a source records (a slug, a query), so
    the key is what finds an offer from the address its site shows. None of it without an
    address."""
    if not offer.url:
        return {}
    listed = {"url": offer.url}
    if key := site_key(offer.url):
        listed["address_key"] = key.split(":", 2)[2]
    return listed


def name_offer_run(offer_id: str, offer: OfferCandidate) -> None:
    """Name the current run, the one that holds the offer's whole way (`analyse_offer`), after
    the offer, and give it the offer's metadata and the tag `offer`. Untraced, nothing is done."""
    run = get_current_run_tree()
    if run is None:
        return
    run.name = f"offer · {offer.title[:_BRANCH_TITLE_CHARS]}"
    run.add_tags([OFFER_RUN_TAG])
    run.add_metadata({"offer_id": offer_id, "source": offer.source, **_where_listed(offer)})


def record_offer_verdict(verdict: QualifiedOffer | None) -> None:
    """Put the offer's final verdict and score in the metadata of the current run, the offer's
    whole way. Not as a tag: the `outcome:` tags count each stage's outcome, once per stage."""
    run = get_current_run_tree()
    if run is None or verdict is None:
        return
    run.add_metadata({"outcome": _outcome_label(verdict), "score": _score_of(verdict)})


def _outcome_label(offer: QualifiedOffer) -> str:
    """`qualified`, `error`, or `excluded:<stage>`, as the tags and the metadata say it."""
    return offer.status.value + (f":{offer.excluded_at}" if offer.excluded_at else "")


def _score_of(offer: QualifiedOffer) -> int | None:
    return offer.score.score if offer.score else None


def _name_offer_branch(stage: OfferStage, offer_id: str, offer: OfferCandidate) -> None:
    """Name the current branch (its run in the run's trace) after the offer, with its id and
    source, so the branch itself is the offer's stage and holds its LLM steps directly. Where
    the offer is listed goes on its line only (`name_offer_run`): a search by address finds one
    run per offer.

    LangSmith takes a run's name from its last update, sent when the branch ends. Untraced (no
    current run), nothing is done.
    """
    branch = get_current_run_tree()
    if branch is None:
        return
    branch.name = f"{stage} · {offer.title[:_BRANCH_TITLE_CHARS]}"
    branch.add_tags([f"stage:{stage}"])
    branch.add_metadata({"offer_id": offer_id, "source": offer.source})


def _tag_offer_outcome[Outcome: QualifiedOffer | OfferInProgress](outcome: Outcome) -> Outcome:
    """Tag the current branch with the offer's outcome (and score); the offer is unchanged."""
    branch = get_current_run_tree()
    if branch is None:
        return outcome
    if isinstance(outcome, OfferInProgress):
        branch.add_tags(["outcome:relevant"])
        branch.add_metadata({"outcome": "relevant"})
        return outcome
    label = _outcome_label(outcome)
    branch.add_tags([f"outcome:{label}"])
    branch.add_metadata({"outcome": label, "score": _score_of(outcome)})
    return outcome


# 5-7. Each offer's own way: relevance, its detail page, qualification ----------------------
#
# One branch per new offer runs `analyse_offer`, a graph of its own (graph/build.py), so an offer
# never waits for the others: it is rated, completed and qualified as soon as it can be, and the
# offers that need no page are done while a site's pages are still being read.


def _reads_a_page(offer: OfferCandidate, sources: Mapping[str, Source]) -> bool:
    """Whether the offer, once relevant, asks its source for its page: one listed as a summary,
    or any of a source that reads more of every offer (Upwork's places for candidates)."""
    source = sources.get(offer.source)
    return source is not None and (
        not offer.has_full_details or source.reads_details_of_every_offer
    )


def send_offers_to_analyse(
    state: RunState, runtime: Runtime[RunContext]
) -> list[Send] | Literal["emit_and_commit"]:
    """One `analyse_offer` branch per offer kept by the code filters, or straight on. The offers
    that need no page go first, so none waits behind a site's queue of pages."""
    to_rate = state.get("to_rate", [])
    if not to_rate:
        return "emit_and_commit"
    summary = state.get("triage_summary", "")
    sources = runtime.context.sources
    in_order = sorted(to_rate, key=lambda offer: _reads_a_page(offer.candidate, sources))
    return [
        Send(
            "analyse_offer",
            OfferPayload(offer_id=o.offer_id, candidate=o.candidate, triage_summary=summary),
        )
        for o in in_order
    ]


def rate_relevance(state: OfferState, runtime: Runtime[RunContext]) -> OfferOutcome:
    """Rate whether the offer, as listed, matches what the profile looks for."""
    ctx = runtime.context
    ctx.raise_if_stopped_or_paused()
    candidate, offer_id = state["candidate"], state["offer_id"]
    _name_offer_branch("relevance", offer_id, candidate)
    outcome = _tag_offer_outcome(
        pipeline.rate_offer_relevance(
            candidate,
            offer_id,
            ctx.profile,
            ctx.settings.relevance_prefilter,
            ctx.llm,
            ctx.run_id,
        )
    )
    if isinstance(outcome, OfferInProgress):
        return {"relevant": [outcome]}
    return {"results": [outcome]}


def after_relevance(state: OfferState) -> Literal["fetch_offer_details", "__end__"]:
    """On to the detail page when the offer passed the relevance filter; its way ends otherwise."""
    return "fetch_offer_details" if state.get("relevant") else "__end__"  # langgraph's END


def fetch_offer_details(state: OfferState, runtime: Runtime[RunContext]) -> OfferOutcome:
    """Complete the offer with its source's detail page when its source listed only a summary,
    or reads more of every offer (Upwork's places for candidates, and whether the job is private
    or filled).

    A site is never asked for two pages at once: the page waits for its source's lock, and the
    source paces its requests. While the offers go, each source tells how many pages its offers
    asked for so far and how many it went through, which the interface shows. A detail page that
    fails leaves the offer as listed.
    """
    ctx = runtime.context
    offer = state["relevant"][0]
    source = offer.candidate.source
    if not _reads_a_page(offer.candidate, ctx.sources):
        return {"to_qualify": [offer]}

    def tell(event: Literal["started", "advanced"]) -> Callable[[int, int], None]:
        return lambda done, asked: _report_source_progress(
            runtime, "fetch_offer_details", source, event, count=done, total=asked
        )

    # The tally tells each count as it makes it, so a source's figures come in order.
    tally = ctx.page_tallies[source]
    tally.ask(lambda done, asked: tell("started" if asked == 1 else "advanced")(done, asked))
    with ctx.page_locks[source]:
        ctx.raise_if_stopped_or_paused()  # checked once its turn comes: a long queue stops promptly
        completed = _fetch_details_of(ctx, offer.offer_id, offer.candidate)
    # A page passed without a request (a refusal, the budget spent) counts too: the figure says how
    # far the source has gone.
    tally.went_through(tell("advanced"))
    return {"to_qualify": [offer.model_copy(update={"candidate": completed})]}


def _fetch_details_of(ctx: RunContext, offer_id: str, offer: OfferCandidate) -> OfferCandidate:
    """The offer completed by its source's detail page, or unchanged when that fails. Its span
    carries the offer's id, as every span of an offer does, so LangSmith lists them together."""
    source = ctx.sources.get(offer.source)
    if source is None:  # an offer of a source this run does not read
        return offer
    fetch = traceable(
        name=f"source:{offer.source}:details",
        run_type="retriever",
        metadata={"offer_id": offer_id, "source": offer.source},
        process_inputs=lambda _inputs: {"offer": offer.candidate_id},
        process_outputs=lambda completed: {
            "has_full_details": getattr(completed, "has_full_details", None)
        },
    )(without_library_errors(source.fetch_offer_details))
    try:
        with reading_until_the_run_ends(ctx.is_ending):
            return fetch(offer)
    except CollectionStopped:
        ctx.raise_if_stopped_or_paused()  # the page ended with its run's stop or pause
        raise
    except SourceError as error:
        logger.warning(
            "run %s: %s, no details for %s: %s", ctx.run_id, offer.source, offer.candidate_id, error
        )
    except Exception:  # a bug in a source must not stop the offer
        logger.exception(
            "run %s: %s, fetching the details of %s failed",
            ctx.run_id,
            offer.source,
            offer.candidate_id,
        )
    return offer


def qualify_offer(state: OfferState, runtime: Runtime[RunContext]) -> OfferOutcome:
    """An offer its source says is closed to applications, language and budget on the full text,
    the second relevance pass, the extraction, the filters on what it read, then the score."""
    ctx = runtime.context
    ctx.raise_if_stopped_or_paused()
    in_progress = state["to_qualify"][0]
    _name_offer_branch("qualification", in_progress.offer_id, in_progress.candidate)
    offer = _tag_offer_outcome(
        pipeline.qualify_offer(
            in_progress,
            ctx.profile,
            ctx.llm,
            ctx.run_id,
            ctx.settings.relevance_prefilter,
            triage_summary=state["triage_summary"],
        )
    )
    return {"results": [offer]}


# 8. Emit the results, then commit memory -------------------------------------------------


OfferEventType = Literal["offer_qualified", "offer_excluded", "offer_error"]
_STATUS_ORDER = {OfferStatus.QUALIFIED: 0, OfferStatus.EXCLUDED: 1, OfferStatus.ERROR: 2}


def output_order(offer: QualifiedOffer) -> tuple[int, int, datetime, str]:
    """Qualified offers first, best score first; then the excluded ones, then the errors."""
    score = offer.score.score if offer.score else 0
    published_at, candidate_id = _candidate_sort_key(offer.candidate)
    return _STATUS_ORDER[offer.status], -score, published_at, candidate_id


def _offer_event(ctx: RunContext, event_type: OfferEventType, offer: QualifiedOffer) -> OfferEvent:
    return OfferEvent(
        type=event_type,
        run_id=ctx.run_id,
        profile_key=ctx.profile_key,
        emitted_at=_utc_now(),
        offer=offer,
    )


def _keywords_by_source(
    ctx: RunContext,
    state: RunState,
    results: list[QualifiedOffer],
    failed_sources: list[str],
) -> dict[str, dict[str, KeywordYield]]:
    """What each keyword found and qualified, per source that searched with them and did not
    fail, keywords in the order searched. A qualified offer counts for the keywords of its own
    candidate and of the copies merged into it during the run, once per source and keyword."""
    keywords = list(ctx.search_keywords)
    candidates = state.get("candidates", [])
    found = Counter((c.source, k) for c in candidates for k in c.keywords)
    by_candidate_id = {c.candidate_id: c for c in candidates}
    qualified_ids = {r.offer_id for r in results if r.status == OfferStatus.QUALIFIED}
    copies = [(r.offer_id, r.candidate) for r in results if r.offer_id in qualified_ids]
    copies += [
        (merge.offer_id, by_candidate_id[merge.merged_candidate_id])
        for merge in state.get("merges", [])
        if merge.offer_id in qualified_ids and merge.merged_candidate_id in by_candidate_id
    ]
    credited = {(c.source, k, offer_id) for offer_id, c in copies for k in c.keywords}
    qualified = Counter((source, keyword) for source, keyword, _ in credited)
    searching = sorted(
        name
        for name in state.get("collection_plan", {})
        if ctx.sources[name].supports_keywords and name not in failed_sources
    )
    return {
        source: {
            keyword: KeywordYield(
                found=found[source, keyword], qualified=qualified[source, keyword]
            )
            for keyword in keywords
        }
        for source in searching
    }


# The steps where a new offer can stop, in the run's order.
STOPPING_STEPS = ("pre_filter_offers", "rate_relevance", "qualify_offer")


def _stopped_by_step(state: RunState, results: list[QualifiedOffer]) -> dict[str, dict[str, int]]:
    """The offers of `results` that went no further, per step and reason. An offer stopped at the
    pre-filter if it never reached the relevance filter, at the relevance filter if it never
    reached qualification, at qualification otherwise."""
    reached_relevance = {offer.offer_id for offer in state.get("to_rate", [])}
    reached_qualification = {offer.offer_id for offer in state.get("to_qualify", [])}
    stopped: dict[str, Counter[str]] = {step: Counter() for step in STOPPING_STEPS}
    for offer in results:
        if offer.status == OfferStatus.QUALIFIED:
            continue
        reason = offer.excluded_at.value if offer.excluded_at else OfferStatus.ERROR.value
        if offer.offer_id in reached_qualification:
            stopped["qualify_offer"][reason] += 1
        elif offer.offer_id in reached_relevance:
            stopped["rate_relevance"][reason] += 1
        else:
            stopped["pre_filter_offers"][reason] += 1
    return {step: dict(sorted(reasons.items())) for step, reasons in stopped.items()}


def _build_run_summary(
    ctx: RunContext,
    state: RunState,
    results: list[QualifiedOffer],
    failed_sources: list[str],
) -> RunSummary:
    items_by_source = Counter(dict.fromkeys(state.get("collection_plan", {}), 0))
    items_by_source.update(item.source for item in state.get("raw_items", []))
    qualified_by_source = Counter(dict.fromkeys(items_by_source, 0))
    qualified_by_source.update(
        source for r in results if r.status == OfferStatus.QUALIFIED for source in set(r.sources)
    )
    cost_by_step: defaultdict[str, float] = defaultdict(float)
    for cost in (c for r in results for c in r.costs):
        cost_by_step[cost.step] += cost.cost_usd or 0.0
    for cost in state.get("triage_summary_costs", []):
        cost_by_step[cost.step] += cost.cost_usd or 0.0
    scores = [r.score.score for r in results if r.status == OfferStatus.QUALIFIED and r.score]
    return RunSummary(
        run_id=ctx.run_id,
        profile_key=ctx.profile_key,
        started_at=ctx.started_at,
        finished_at=_utc_now(),
        dry_run=ctx.dry_run,
        items_by_source=dict(items_by_source),
        qualified_by_source=dict(qualified_by_source),
        search_keywords=list(ctx.search_keywords),
        keywords_by_source=_keywords_by_source(ctx, state, results, failed_sources),
        offers_by_status=dict(Counter(r.status.value for r in results)),
        average_score=round(sum(scores) / len(scores), 1) if scores else None,
        merged_count=len(state.get("merges", [])),
        already_seen_count=state.get("already_seen_count", 0),
        stopped_by_step=_stopped_by_step(state, results),
        failed_sources=failed_sources,
        truncated_sources=sorted(set(state.get("truncated_sources", [])) - set(failed_sources)),
        cost_by_step=dict(cost_by_step),
        total_cost_usd=sum(cost_by_step.values()),
        triage_learning=state["triage_learning"],
        lookback_days=ctx.lookback_days,
    )


def emit_and_commit(state: RunState, runtime: Runtime[RunContext]) -> RunState:
    """Emit the run's events to every sink, best offers first, then commit memory.

    Sinks come first: if one raises, nothing is committed and the next run redoes the work
    (at-least-once delivery). A dry run commits nothing, nor a run stopped before this step.
    """
    ctx = runtime.context
    ctx.raise_if_stopped_or_paused()
    memory = _memory_of_run(runtime)
    merges = state.get("merges", [])
    failures = state.get("failures", [])

    # The canonical offer lists every source and URL merged into it during this run.
    by_offer_id = {r.offer_id: r for r in state.get("results", [])}
    for merge in merges:
        if merge.offer_id in by_offer_id:
            by_offer_id[merge.offer_id] = by_offer_id[merge.offer_id].with_merged_copy(merge)
    results = sorted(by_offer_id.values(), key=output_order)

    events: list[Event] = []
    for offer in results:
        if offer.status == OfferStatus.EXCLUDED:
            events.append(_offer_event(ctx, "offer_excluded", offer))
        elif offer.status == OfferStatus.ERROR:
            events.append(_offer_event(ctx, "offer_error", offer))
        elif offer.status == OfferStatus.QUALIFIED:
            events.append(_offer_event(ctx, "offer_qualified", offer))
    events.extend(merges)
    events.extend(
        SourceFailedEvent(
            type="source_failed",
            run_id=ctx.run_id,
            profile_key=ctx.profile_key,
            emitted_at=_utc_now(),
            source=failure.source,
            error_kind=failure.kind,
            message=failure.message,
        )
        # Written by parallel branches: sorted, so the events come out in the same order.
        for failure in sorted(failures, key=lambda failure: (failure.source, failure.message))
    )
    failed_sources = sorted({failure.source for failure in failures})
    summary = _build_run_summary(ctx, state, results, failed_sources)
    if ctx.rerun_of is not None:
        # A run of an earlier run's failed sources again completes that run: the outputs keep
        # one run, its totals with this one's added (`RunSummary.with_rerun`).
        summary = ctx.rerun_of.with_rerun(summary)
    events.append(
        RunCompletedEvent(
            type="run_completed",
            run_id=ctx.run_id,
            profile_key=ctx.profile_key,
            emitted_at=summary.finished_at,
            summary=summary,
        )
    )

    for sink in ctx.sinks:
        sink.emit(events, summary)

    if not ctx.dry_run:
        _commit_run_to_memory(ctx, memory, state, results, set(failed_sources))
    return {"summary": summary, "offers": results}


def _commit_run_to_memory(
    ctx: RunContext,
    memory: Memory,
    state: RunState,
    results: list[QualifiedOffer],
    failed_sources: set[str],
) -> None:
    """Write the run's outcome to memory, leaving every offer in error to be retried, then forget
    the offers not seen for `SEEN_OFFERS_RETENTION_DAYS`.

    An offer in error is not recorded as seen and its source's cursor stops just before it,
    so the next run fetches it again. Seen offers are recorded before merged sources are
    attached to them.
    """
    candidates = {c.candidate_id: c for c in state.get("candidates", [])}
    fingerprint = ctx.profile.fingerprint()
    retry_from: dict[str, datetime] = {}
    for errored in (r.candidate for r in results if r.status == OfferStatus.ERROR):
        retry_from[errored.source] = min(
            retry_from.get(errored.source, errored.published_at), errored.published_at
        )

    seen: list[SeenOffer] = []
    for offer in results:
        if offer.status in _RECORDED_STATUSES:
            client = offer.extracted.client if offer.extracted else offer.candidate.facts.company
            excluded_under = fingerprint if offer.status == OfferStatus.EXCLUDED else None
            record = _seen_record(
                offer.offer_id, offer.candidate, client, ctx.started_at, excluded_under
            )
            seen.append(
                record.model_copy(
                    update={"sources": offer.sources, "urls": list(offer.urls_by_source.values())}
                )
            )
    memory.record_seen(*seen)  # one store call for the run's offers
    for merge in state.get("merges", []):
        merged = candidates[merge.merged_candidate_id]
        memory.add_source(
            merge.offer_id, merge.source, merge.url, ctx.started_at, keys=dedup_keys(merged)
        )
    for source, cursor in state.get("cursors", {}).items():
        if source in failed_sources:
            continue
        if source in retry_from:
            cursor = min(cursor, retry_from[source] - timedelta(microseconds=1))
            previous = memory.get_cursor(source)
            if previous is not None:
                cursor = max(cursor, previous)
        memory.set_cursor(source, cursor)

    # A source has read its window with the run's profile, and its keywords, once it read all of
    # it (no failure, no early stop, no offer in error to retry): until then, the next run reads
    # its lookback window again.
    incomplete = failed_sources | set(retry_from) | set(state.get("truncated_sources", []))
    for name in sorted(ctx.sources):
        if name not in incomplete:
            keywords = list(ctx.search_keywords) if ctx.sources[name].supports_keywords else None
            memory.set_collected_with(name, CollectedWith(profile=fingerprint, keywords=keywords))

    if (made := state.get("made_triage_summary")) is not None:
        memory.set_triage_summary(made)

    # Last: an offer not seen for the retention window is forgotten. A source lists again only
    # what it published or updated after its cursor, so a forgotten offer comes back only if its
    # site dates it anew.
    retention = timedelta(days=SEEN_OFFERS_RETENTION_DAYS)
    memory.forget_seen_before(ctx.started_at - retention)
