"""Run-graph state, `Send` payloads and runtime context.

The state is grouped by the node that writes it. Fields written by parallel branches carry a
reducer (`operator.add`, `merge_dicts`); the others are written once, by a single node. Each new
offer goes its own way through `analyse_offer`, a graph of its own (`OfferState`), whose outcome
the run's state gathers.
"""

import operator
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, TypedDict

from pydantic import BaseModel

from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings
from indijobhunter.domain.items import OfferCandidate, RawItem
from indijobhunter.domain.output import (
    DEFAULT_LOOKBACK_DAYS,
    OfferMergedEvent,
    QualifiedOffer,
    RunSummary,
    SourceErrorKind,
    TriageLearning,
)
from indijobhunter.domain.results import OfferInProgress, OfferToRate, StepCost
from indijobhunter.domain.triage import TriageDecision, TriageSummary
from indijobhunter.llm.client import LLMClient
from indijobhunter.sinks.base import Sink
from indijobhunter.sources.base import Source


class SourceFailure(BaseModel):
    """A source `collect_offers` could not read, reported by `emit_and_commit`."""

    source: str
    kind: SourceErrorKind
    message: str


def merge_dicts[K, V](left: dict[K, V] | None, right: dict[K, V] | None) -> dict[K, V]:
    """Reducer merging the dicts written by parallel branches (right wins on a shared key)."""
    return {**(left or {}), **(right or {})}


class RunState(TypedDict, total=False):
    """State of one run; lists written by parallel branches are merged by reducers."""

    # summarize_triage
    triage_summary: str  # what the score reads; empty without a summary
    made_triage_summary: TriageSummary  # a summary made by this run, kept by emit_and_commit
    triage_summary_costs: list[StepCost]  # its model calls, failed attempts included
    triage_learning: TriageLearning  # what the run learned, for its summary
    # plan_collection
    collection_plan: dict[str, datetime]  # where each source restarts from
    # collect_offers (one branch per source)
    raw_items: Annotated[list[RawItem], operator.add]
    failures: Annotated[list[SourceFailure], operator.add]
    cursors: Annotated[dict[str, datetime], merge_dicts]
    truncated_sources: Annotated[list[str], operator.add]  # sources that stopped before `since`
    # pre_filter_offers
    candidates: list[OfferCandidate]  # every collected offer, once
    merges: list[OfferMergedEvent]
    already_seen_count: int  # collected offers already read, left aside
    to_rate: list[OfferToRate]  # new offers left after deduplication and code filters
    # analyse_offer (one branch per offer, `OfferOutcome`): the offers each of its steps passed on
    relevant: Annotated[list[OfferInProgress], operator.add]  # rate_relevance
    to_qualify: Annotated[list[OfferInProgress], operator.add]  # fetch_offer_details
    # Final offers: excluded by pre_filter_offers, or out of rate_relevance or qualify_offer.
    results: Annotated[list[QualifiedOffer], operator.add]
    # emit_and_commit: the run's result
    summary: RunSummary
    offers: list[QualifiedOffer]  # best first, with the sources merged into them


class CollectPayload(TypedDict):
    source_name: str
    since: datetime


class OfferPayload(TypedDict):
    """What one offer's branch starts from: the offer and the id the pre-filter gave it, and the
    triage summary the score reads."""

    offer_id: str
    candidate: OfferCandidate
    triage_summary: str


class OfferOutcome(TypedDict, total=False):
    """What one offer's branch gives the run: the offer as each step passed it on, its final
    verdict. Each step's update shows these keys while the run goes (the funnel's counts)."""

    relevant: Annotated[list[OfferInProgress], operator.add]  # passed the relevance filter
    to_qualify: Annotated[list[OfferInProgress], operator.add]  # completed, ready to qualify
    results: Annotated[list[QualifiedOffer], operator.add]  # its final verdict


class OfferState(OfferOutcome, OfferPayload):
    """State of one offer's way through `analyse_offer`: relevance, its detail page when its
    source listed only a summary, then qualification; it stops where a step excludes it."""


class RunStoppedError(Exception):
    """The run was asked to stop: it ends where it stands and commits nothing. `cost_usd` is
    what its LLM calls were billed until then (set by the assembly)."""

    def __init__(self, cost_usd: float = 0.0) -> None:
        super().__init__("the run was stopped")
        self.cost_usd = cost_usd


class RunPausedError(Exception):
    """The run was asked to pause, as its process is about to restart: it ends where it stands,
    commits nothing and keeps its checkpoints, from which the next process takes it up.
    `cost_usd` is what it was billed in this process (set by the assembly)."""

    def __init__(self, cost_usd: float = 0.0) -> None:
        super().__init__("the run paused for a restart")
        self.cost_usd = cost_usd


@dataclass
class PageTally:
    """A source's detail pages in a run: those its offers asked for so far, and those it went
    through (opened, or passed once its site refused or its page budget ran out)."""

    asked: int = 0
    done: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def ask(self, tell: Callable[[int, int], None]) -> None:
        """Count one more page to go through, and tell (done, asked) before any other count."""
        with self.lock:
            self.asked += 1
            tell(self.done, self.asked)

    def went_through(self, tell: Callable[[int, int], None]) -> None:
        """Count one more page gone through, and tell (done, asked) before any other count."""
        with self.lock:
            self.done += 1
            tell(self.done, self.asked)


@dataclass
class RunContext:
    """What the assembly gives the core for one run, as LangGraph runtime context: the
    parameters, the modules plugged in, and the run's options."""

    # Parameters: the user's data, already checked. `profile_key` names the profile: its memory
    # and its outputs are under it (`RunParameters.profile_key`).
    profile_key: str
    profile: Profile
    settings: Settings
    search_keywords: list[str]  # empty when no source searches by keyword
    # The run.
    run_id: str
    started_at: datetime
    # Modules: the code plugged in for this run.
    llm: LLMClient
    sources: dict[str, Source]
    sinks: list[Sink]  # may be empty: the run still returns its result
    # Options of the run.
    dry_run: bool = False
    limit: int | None = None  # LLM-analysed offers at most (newest first)
    # How many days back a source with no cursor, or that reads its window again, reads
    # (`RunOptions.lookback_days`).
    lookback_days: int = DEFAULT_LOOKBACK_DAYS
    # Read only the lookback window, cursors ignored (`RunOptions.window_only`).
    window_only: bool = False
    # The summary of the ended run this one completes, reading again its failed sources under
    # its id (`RunOptions.rerun_of`): `emit_and_commit` adds this run's totals to it.
    rerun_of: RunSummary | None = None
    # The user's recent triage (`RunParameters.recent_triage`): empty for a CLI run.
    recent_triage: list[TriageDecision] = field(default_factory=list)
    # Set from another thread to stop the run, or to pause it for a restart of its process: each
    # branch checks them before it starts.
    stop_requested: threading.Event = field(default_factory=threading.Event)
    pause_requested: threading.Event = field(default_factory=threading.Event)
    # The offers go their own ways at once, but a site is asked for one detail page at a time:
    # each source's pages wait for its lock, and its tally counts them for the progress.
    page_locks: dict[str, threading.Lock] = field(init=False)
    page_tallies: dict[str, PageTally] = field(init=False)

    def __post_init__(self) -> None:
        self.page_locks = {name: threading.Lock() for name in self.sources}
        self.page_tallies = {name: PageTally() for name in self.sources}

    def is_ending(self) -> bool:
        """Whether the run was asked to stop or to pause: a source reading for it ends at its next
        request or wait (`sources/base.py`, `reading_until_the_run_ends`)."""
        return self.stop_requested.is_set() or self.pause_requested.is_set()

    def raise_if_stopped_or_paused(self) -> None:
        """End here when the run was asked to stop or to pause: a branch already started (an LLM
        call, a page) ends, the others never start, and nothing is committed. A stop wins over a
        pause: the user's stop is final, a pause is taken up again."""
        if self.stop_requested.is_set():
            raise RunStoppedError()
        if self.pause_requested.is_set():
            raise RunPausedError()
