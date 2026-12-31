"""Public output contract: the qualified offer, the run summary and the typed events sent to sinks,
each record carrying its format's version (`schema_version`).
"""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    TypeAdapter,
    computed_field,
)

from indijobhunter.domain.items import ExtractedOffer, OfferCandidate
from indijobhunter.domain.results import (
    EffortEstimate,
    RelevanceVerdict,
    ScoreResult,
    StepCost,
    WorkModeVerdict,
)

# How a candidate was recognised as an offer already known: by the site's own key, its canonical
# URL, its source id, or a similar title from the same company.
MergeRule = Literal["site_key", "url", "native_id", "fuzzy"]
# A requirement of the profile an offer may leave unstated: the work mode, the contract type or
# the mission's duration, when the profile accepts only some of them.
Requirement = Literal["work_mode", "contract", "duration"]


# An offer scored under it is excluded: never stored, never shown, yet seen in memory, so it is
# not scored, nor paid for, again while the profile stays the same. Its trace in LangSmith keeps
# it for analysis.
MIN_SCORE_KEPT = 50
# An offer memory has not seen for this many days is forgotten, its dedup keys with it: the inbox
# shows offers of the last 30 days at most, and memory stays the size of that window
# (`memory.py`). The deduplication by title reads that whole window, and a run never reads that
# far back (`MAX_LOOKBACK_DAYS`, below), as an offer read past it would look new (`dedup.py`).
SEEN_OFFERS_RETENTION_DAYS = 30
# A run reads no source further back than this many days, from its cursor as on a first run: it
# bounds what a run collects, and so what it costs (docs/models-and-costs.md, "Costs"),
# and stays well inside memory's window, so an offer read again is still known.
MAX_LOOKBACK_DAYS = 7
# A source with no cursor (its first run, a CLI run) or that reads its window again (a changed
# profile, new keywords) reads the last day, what a daily run reads, unless the run was started
# to read further back (`RunOptions.lookback_days`: a first run, the onboarding's or the inbox's
# fresh start).
DEFAULT_LOOKBACK_DAYS = 1


class OfferStatus(StrEnum):
    QUALIFIED = "qualified"
    EXCLUDED = "excluded"
    ERROR = "error"


class FilterStage(StrEnum):
    """The stage that excluded an offer."""

    # The source says the offer takes no more applications (`SourceFacts.closed_to_applications`).
    CLOSED = "closed"
    TITLE = "title"
    LANGUAGE = "language"
    RELEVANCE = "relevance"
    WORK_MODE = "work_mode"
    CONTRACT = "contract"
    BUDGET = "budget"
    DAILY_RATE = "daily_rate"
    DURATION = "duration"
    TIME_ZONE = "time_zone"
    # A fixed price under the minimum daily rate over the work's estimated days.
    FIXED_PRICE_RATE = "fixed_price_rate"
    SCORE = "score"  # scored under `MIN_SCORE_KEPT`


class QualifiedOffer(BaseModel):
    """Canonical, versioned output record for one offer."""

    schema_version: Literal["1.0"] = "1.0"
    offer_id: str
    run_id: str
    title: str
    published_at: AwareDatetime
    sources: list[str]
    # Where each source lists the offer (an aggregator's copy points to the site it took it
    # from); a source that gives no address is absent.
    urls_by_source: dict[str, str] = Field(default_factory=dict)
    # The sources of `sources` that found it only signed in, with an account of the user's
    # (LinkedIn's signed-in search); a source absent here found it on its public pages, alone or
    # besides, so what a public search finds is never undercounted.
    signed_in_sources: list[str] = Field(default_factory=list)
    candidate: OfferCandidate
    status: OfferStatus
    excluded_at: FilterStage | None = None
    title_exclusion: str | None = None  # the profile term that matched, when excluded at TITLE
    offer_language: str | None = None  # the language detected, when excluded at LANGUAGE
    relevance: RelevanceVerdict | None = None
    extracted: ExtractedOffer | None = None
    work_mode: WorkModeVerdict | None = None
    # The days a fixed-price offer's work takes, estimated when the profile sets a minimum daily
    # rate (`analysis/effort.py`); None for any other offer.
    effort: EffortEstimate | None = None
    score: ScoreResult | None = None
    # What the profile requires that a qualified offer does not state: the filters keep it, as a
    # false exclusion would hide an offer the user may want, and the interface marks it to check.
    unconfirmed_requirements: list[Requirement] = Field(default_factory=list)
    costs: list[StepCost] = Field(default_factory=list)
    error: str | None = None

    @computed_field  # type: ignore[prop-decorator]  # pydantic's documented pattern
    @property
    def total_cost_usd(self) -> float:
        return sum(cost.cost_usd for cost in self.costs if cost.cost_usd is not None)

    def with_merged_copy(self, merge: "OfferMergedEvent") -> "QualifiedOffer":
        """This offer once it also lists a copy merged into it: the copy's source, the address
        where that source lists it (a source already listed keeps its first one), and whether
        that source found it only signed in (a public copy makes it public, a signed-in copy
        never hides a public find). Unchanged when the copy adds nothing."""
        source = merge.source
        listed = source in self.sources
        sources = self.sources if listed else [*self.sources, source]
        urls = self.urls_by_source
        if merge.url is not None and source not in urls:
            urls = {**urls, source: merge.url}
        signed_in = self.signed_in_sources
        if not merge.found_signed_in and source in signed_in:
            signed_in = [name for name in signed_in if name != source]
        elif merge.found_signed_in and not listed:
            signed_in = [*signed_in, source]
        update = {"sources": sources, "urls_by_source": urls, "signed_in_sources": signed_in}
        if all(getattr(self, name) == value for name, value in update.items()):
            return self
        return self.model_copy(update=update)


class SourceErrorKind(StrEnum):
    """Why a source failed, so a run summary tells an expired access from a bug."""

    ACCESS_DENIED = "access_denied"
    UNEXPECTED_FORMAT = "unexpected_format"
    NETWORK = "network"


class KeywordYield(BaseModel):
    """What one keyword brought from one source in a run."""

    found: int  # offers the source returned for it, new or already seen
    qualified: int  # of those, the offers this run qualified, with the copies merged into them


TriageOutcome = Literal["learned", "reused", "too_few", "failed"]


class TriageLearning(BaseModel):
    """What a run learned from the user's recent triage (`summarize_triage`, docs/run-graph.md):
    a new summary (`learned`), the last one again as the triage did not change (`reused`), none
    as too few decisions tell anything yet (`too_few`), or none as the model failed (`failed`)."""

    outcome: TriageOutcome
    decisions: int  # the decisions read, once the misleading ones were set aside
    patterns: int  # the preferences learned: kept and dismissed patterns, mixed themes left out


# How a run of a run's failed sources ended: it completed (its sources read, failed again or
# not), its user stopped it, or it failed on an unexpected error.
RerunOutcome = Literal["completed", "stopped", "interrupted", "failed"]


def _added(left: dict[str, int], right: dict[str, int]) -> dict[str, int]:
    return {key: left.get(key, 0) + right.get(key, 0) for key in {**left, **right}}


class SourceRerun(BaseModel):
    """A run of a run's failed sources again, which completes that run (`RunSummary.reruns`)."""

    sources: list[str]  # the failed sources it read again
    started_at: AwareDatetime
    finished_at: AwareDatetime
    outcome: RerunOutcome
    failed_sources: list[str] = Field(
        default_factory=list, description="Those of its sources that failed again."
    )
    new_offers: int = 0  # the new offers it judged, every status
    qualified: int = 0
    cost_usd: float | None = Field(
        default=None,
        description="What its LLM calls were billed, added to the run's cost; none when it "
        "failed, as a failed run tells nothing of what it spent.",
    )


class RunSummary(BaseModel):
    """Totals of one run: volumes per source and keyword, outcomes, costs, failures. A run of
    its failed sources again adds its own totals to them (`with_rerun`), under the same run."""

    run_id: str
    profile_key: str  # the profile's memory and outputs are under it (RunParameters)
    started_at: AwareDatetime
    finished_at: AwareDatetime
    dry_run: bool
    items_by_source: dict[str, int]
    # Qualified offers per source: an offer found on several sources counts for each.
    qualified_by_source: dict[str, int]
    # Keywords used to search, then, per source that searched with them (and did not fail), per
    # keyword in that order: what it found and qualified. An offer found by several keywords
    # counts for each of them.
    search_keywords: list[str]
    keywords_by_source: dict[str, dict[str, KeywordYield]]
    offers_by_status: dict[str, int]
    # The average score of the offers the run qualified, to one decimal, kept with the run: the
    # offers themselves leave the database 30 days after their publication. None when it
    # qualified none.
    average_score: float | None = None
    merged_count: int
    # Collected offers left aside because they were already read: by an earlier run (memory
    # knows them under their own id) or earlier in this one (a feed listing one twice). Each
    # collected item is already seen, merged into another offer, or one of `offers_by_status`.
    already_seen_count: int
    # New offers that went no further, per step where they stopped (`pre_filter_offers`,
    # `rate_relevance`, `qualify_offer`, in that order), per reason: the filter stage that
    # excluded them, or `error`. What each step kept follows: the new offers (the sum of
    # `offers_by_status`) less those stopped at it and before it.
    stopped_by_step: dict[str, dict[str, int]]
    failed_sources: list[str]
    # Sources that stopped before reading their whole window, keeping what they had read: the
    # site refused the next requests, or its page limit came first.
    truncated_sources: list[str] = Field(default_factory=list)
    # What the run was billed, in dollars, per LLM step (`triage_summary`, `relevance`, `extract`,
    # `score`).
    cost_by_step: dict[str, float]
    total_cost_usd: float
    # What the run learned from the user's recent triage (`summarize_triage`).
    triage_learning: TriageLearning
    # How long each step took, in seconds, from its first branch's start to its last branch's end,
    # as the API's process saw it go and wrote it once the run completed: empty for a run of the
    # CLI and for a run taken up after a restart, whose process saw only the branches left.
    step_seconds: dict[str, int] = Field(default_factory=dict)
    # How many days back a source with no cursor read (`RunOptions.lookback_days`): a run of its
    # failed sources again reads as far, a first run's included.
    lookback_days: int = DEFAULT_LOOKBACK_DAYS
    # The runs of its failed sources again, oldest first, whose totals are added to its own.
    reruns: list[SourceRerun] = Field(default_factory=list)

    def with_rerun(self, rerun: "RunSummary") -> "RunSummary":
        """This run completed by `rerun`, a run of some of its failed sources again under its id:
        its counts and costs added, the sources it read no longer failed unless they failed again,
        and the rerun listed. Its start, end, step durations and triage summary stay this run's:
        the rerun reads sites later, its time is its own (`reruns`)."""
        read_again = set(rerun.items_by_source)
        qualified = self.offers_by_status.get("qualified", 0)
        qualified_again = rerun.offers_by_status.get("qualified", 0)
        scored = [
            (score, count)
            for score, count in (
                (self.average_score, qualified),
                (rerun.average_score, qualified_again),
            )
            if score is not None and count > 0
        ]
        weight = sum(count for _, count in scored)
        average = (
            round(sum(score * count for score, count in scored) / weight, 1) if weight else None
        )
        keywords = self.search_keywords + [
            keyword for keyword in rerun.search_keywords if keyword not in self.search_keywords
        ]
        entry = SourceRerun(
            sources=sorted(read_again),
            started_at=rerun.started_at,
            finished_at=rerun.finished_at,
            outcome="completed",
            failed_sources=rerun.failed_sources,
            new_offers=sum(rerun.offers_by_status.values()),
            qualified=qualified_again,
            cost_usd=rerun.total_cost_usd,
        )
        steps = {*self.stopped_by_step, *rerun.stopped_by_step}
        cost_by_step = {
            step: self.cost_by_step.get(step, 0.0) + rerun.cost_by_step.get(step, 0.0)
            for step in {**self.cost_by_step, **rerun.cost_by_step}
        }
        return self.model_copy(
            update={
                "items_by_source": _added(self.items_by_source, rerun.items_by_source),
                "qualified_by_source": _added(self.qualified_by_source, rerun.qualified_by_source),
                "search_keywords": keywords,
                "keywords_by_source": {**self.keywords_by_source, **rerun.keywords_by_source},
                "offers_by_status": _added(self.offers_by_status, rerun.offers_by_status),
                "average_score": average,
                "merged_count": self.merged_count + rerun.merged_count,
                "already_seen_count": self.already_seen_count + rerun.already_seen_count,
                "stopped_by_step": {
                    step: _added(
                        self.stopped_by_step.get(step, {}), rerun.stopped_by_step.get(step, {})
                    )
                    for step in sorted(steps)
                },
                "failed_sources": sorted(
                    (set(self.failed_sources) - read_again) | set(rerun.failed_sources)
                ),
                "truncated_sources": sorted(
                    (set(self.truncated_sources) - read_again) | set(rerun.truncated_sources)
                ),
                "cost_by_step": cost_by_step,
                "total_cost_usd": self.total_cost_usd + rerun.total_cost_usd,
                "reruns": [*self.reruns, entry],
            }
        )

    def with_rerun_ended(
        self,
        sources: list[str],
        started_at: AwareDatetime,
        finished_at: AwareDatetime,
        outcome: Literal["stopped", "interrupted", "failed"],
        cost_usd: float | None,
    ) -> "RunSummary":
        """This run with a rerun of `sources` that did not complete: its user stopped it, or a
        restart of the API interrupted it, whose LLM calls' cost is added to the run's, or it
        failed. Its sources stay failed; what it committed is nothing (a run commits at its
        end)."""
        entry = SourceRerun(
            sources=sorted(sources),
            started_at=started_at,
            finished_at=finished_at,
            outcome=outcome,
            failed_sources=sorted(sources),
            cost_usd=cost_usd,
        )
        return self.model_copy(
            update={
                "total_cost_usd": self.total_cost_usd + (cost_usd or 0.0),
                "reruns": [*self.reruns, entry],
            }
        )


class RunResult(BaseModel):
    """What a run returns: its summary and its offers, qualified ones first by best score, then
    the excluded ones, then those in error."""

    summary: RunSummary
    offers: list[QualifiedOffer]


class _EventBase(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    run_id: str
    profile_key: str
    emitted_at: AwareDatetime


class OfferEvent(_EventBase):
    type: Literal["offer_qualified", "offer_excluded", "offer_error"]
    offer: QualifiedOffer


class OfferMergedEvent(_EventBase):
    """A candidate recognised as an offer already known (this run or an earlier one)."""

    type: Literal["offer_merged"]
    offer_id: str  # canonical offer the candidate was merged into
    merged_candidate_id: str
    source: str
    url: str | None
    rule: MergeRule
    similarity: float | None = None
    found_signed_in: bool = False  # the merged copy was found signed in (`RawItem`)


class SourceFailedEvent(_EventBase):
    """A source that could not be read; the other sources carried on."""

    type: Literal["source_failed"]
    source: str
    error_kind: SourceErrorKind
    message: str


class RunCompletedEvent(_EventBase):
    type: Literal["run_completed"]
    summary: RunSummary


Event = Annotated[
    OfferEvent | OfferMergedEvent | SourceFailedEvent | RunCompletedEvent,
    Field(discriminator="type"),
]
EVENT_ADAPTER: TypeAdapter[Event] = TypeAdapter(Event)
