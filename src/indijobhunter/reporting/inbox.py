"""The results in the database, read back for the interface: the offers across runs with the
user's tracking status (the inbox), one offer in full with the draft of an application to it, the
latest run and the history of the runs (docs/database.md). The tracking status is the user's
decision, stored with the offer but apart from the pipeline's `status`, and never written by a
run; a dismissed offer may carry the reason the user gave. The inbox's archive is apart from the
decision too: an offer goes there some days after a run found it, or by hand once the user
applied to it (`is_archived`). Nor does a run write the draft, which the user asks the AI for.
"""

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field, PrivateAttr, StringConstraints

from indijobhunter.analysis.application_draft import MAX_DRAFT_CHARS, DraftAnswer
from indijobhunter.analysis.cv_tailoring import CvContent
from indijobhunter.domain.items import ContractType, MissionDuration, RemotePolicy, Workload
from indijobhunter.domain.money import monthly_pay_per_day
from indijobhunter.domain.output import QualifiedOffer, Requirement, RunSummary
from indijobhunter.domain.text import fold_case_and_accents, word_start_pattern
from indijobhunter.domain.triage import DismissalReason
from indijobhunter.sinks.postgres_results import RunTrigger, StoredRunState

TrackingStatus = Literal["to_review", "interested", "applied", "dismissed"]
# The inbox's tabs: each status's current offers, and the archive, whatever their status.
InboxTab = Literal["to_review", "interested", "applied", "dismissed", "archived"]
INBOX_TABS: tuple[InboxTab, ...] = ("to_review", "interested", "applied", "dismissed", "archived")
# The work modes the inbox filters on; `unknown` when the offer states none.
WORK_MODES: tuple[RemotePolicy, ...] = (
    RemotePolicy.FULL_REMOTE,
    RemotePolicy.HYBRID,
    RemotePolicy.ONSITE,
    RemotePolicy.UNKNOWN,
)
# How far back the publication filter reaches, from the moment the inbox is read.
PublicationPeriod = Literal["24h", "7d", "30d"]
PERIOD_HOURS: dict[PublicationPeriod, int] = {"24h": 24, "7d": 7 * 24, "30d": 30 * 24}
# The contracts the inbox filters on, `unknown` for an offer that states none. An offer that
# proposes only another contract (fixed term, internship) matches none of them.
ContractChoice = Literal["freelance", "permanent", "unknown"]
CONTRACT_CHOICES: tuple[ContractChoice, ...] = ("freelance", "permanent", "unknown")
# The country filter's choice for an offer that names no country.
NO_COUNTRY = "unknown"
# A place code (`domain/places.py`): a country, or the region an offer names instead (Europe,
# the world); or `NO_COUNTRY`.
CountryChoice = Annotated[str, StringConstraints(pattern=r"^(?:[A-Z]{2}|\d{3}|unknown)$")]
# A source's registered name (`sources/base.py`), as the filter asks for it.
SourceChoice = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]+$")]
# How a mission is paid: a rate for the time spent (a daily or an hourly rate), a fixed price (a
# budget for the project), or `unknown` for an offer that states neither.
PayChoice = Literal["rate", "fixed_price", "unknown"]
PAY_CHOICES: tuple[PayChoice, ...] = ("rate", "fixed_price", "unknown")
# How long a mission lasts (`MissionDuration`), or `unknown` for an offer that states no duration.
DurationChoice = Literal["short", "intermediate", "long", "unknown"]
DURATION_CHOICES: tuple[DurationChoice, ...] = ("short", "intermediate", "long", "unknown")
# How much of a week a mission takes (`Workload`), or `unknown` for an offer that states none.
WorkloadChoice = Literal["full_time", "part_time", "unknown"]
WORKLOAD_CHOICES: tuple[WorkloadChoice, ...] = ("full_time", "part_time", "unknown")
FilterName = Literal[
    "period", "work_mode", "country", "contract", "pay", "duration", "workload", "source"
]
# The longest search the inbox takes: a few words, never a text.
MAX_SEARCH_CHARS = 200
MAX_NOTE_CHARS = 2000
# How many offers a list sends at a time: the interface shows the next ones on demand ("Show
# more"), so a page never carries every offer of a status nor of the archive.
INBOX_PAGE_SIZE = 50
# When the offer reached the inbox: the end of the run that found it (`r`, its first run).
_FOUND_AT_SQL = "coalesce(r.finished_at, r.started_at)"
# The user's decision on an offer, each column named after the `Tracking` field it fills.
_TRACKING_SQL = """
  tracking_status as status, tracking_reason as reason, tracking_note as note,
  tracking_updated_at as updated_at, archived_at
"""
# The draft of an application, each column named after the `ApplicationDraft` field it fills.
_DRAFT_SQL = """
  application_draft as text, application_draft_gaps as gaps,
  application_draft_answers as answers, application_draft_updated_at as updated_at
"""
# The CV tailored to an offer, each column named after the `TailoredCv` field it fills.
_CV_SQL = "tailored_cv as content, tailored_cv_updated_at as updated_at"
# An offer is new when the run that found it ended today, in the user's time zone (from
# `%(today_starts_at)s`, `start_of_day`), and the user has neither opened it nor decided on it (a
# decision opens it).
_IS_NEW_SQL = f"""
  o.opened_at is null and {_FOUND_AT_SQL} >= %(today_starts_at)s
"""


def start_of_day(day: date, time_zone: str) -> datetime:
    """The first instant of `day` in `time_zone`: the days are cut in Python, so the database
    never has to know the user's zone by its name."""
    return datetime.combine(day, time.min, tzinfo=ZoneInfo(time_zone))


def start_of_today(time_zone: str) -> datetime:
    return start_of_day(datetime.now(ZoneInfo(time_zone)).date(), time_zone)


class Tracking(BaseModel):
    """The user's decision on an offer; `to_review` until they change it. Only a dismissed offer
    has a reason, and only when the user gave one."""

    status: TrackingStatus = "to_review"
    reason: DismissalReason | None = None
    note: str | None = Field(default=None, max_length=MAX_NOTE_CHARS)
    updated_at: AwareDatetime | None = None
    archived_at: AwareDatetime | None = Field(
        default=None,
        description="When the user archived the offer they applied to; None otherwise (every "
        "other offer goes to the archive on its own, some days after a run found it).",
    )


def is_archived(
    status: TrackingStatus,
    found_at: datetime,
    archived_at: datetime | None,
    archive_after_days: int,
    now: datetime,
) -> bool:
    """Whether the offer is in the inbox's archive: an offer the user applied to once they
    archived it, any other once found more than `archive_after_days` ago (the user's preference).
    Counted from when a run found it, not from its publication, so an offer spends that long in
    its status's tab first, even one found long after its publication or with a delay of a day,
    until its deletion 30 days after its publication. Read at each listing, the archive needs no
    run nor scheduled task, and a change of the preference applies at once."""
    if status == "applied":
        return archived_at is not None
    return found_at < now - timedelta(days=archive_after_days)


def inbox_tab(
    status: TrackingStatus,
    found_at: datetime,
    archived_at: datetime | None,
    archive_after_days: int,
    now: datetime,
) -> InboxTab:
    """The tab the offer is listed in: the archive (`is_archived`), else its status's."""
    if is_archived(status, found_at, archived_at, archive_after_days, now):
        return "archived"
    return status


def read_offer_tabs(
    connection: psycopg.Connection[Any], archive_after_days: int, *, for_update: bool = False
) -> dict[str, InboxTab]:
    """The tab of every offer stored, by its id, whatever its score: the lowest score shown hides
    none here. `for_update` locks the rows for the rest of `connection`'s transaction."""
    rows = connection.execute(
        f"""
        select o.offer_id, o.tracking_status, {_FOUND_AT_SQL}, o.archived_at
        from app.offers o
        join app.runs r on r.run_id = o.first_run_id
        {"for update of o" if for_update else ""}
        """
    ).fetchall()
    now = datetime.now(UTC)
    return {
        offer_id: inbox_tab(status, found_at, archived_at, archive_after_days, now)
        for offer_id, status, found_at, archived_at in rows
    }


def _budget_and_monthly_pay(offer: QualifiedOffer) -> dict[str, Any]:
    """The inbox's budget and monthly pay fields of `offer`.

    The extraction holds the source's budget laid over the text's, and none once the text says
    the pay is monthly (`analysis/extract.py`). An offer stored before the extraction read a
    budget has neither a budget nor a monthly pay there: its source's budget is shown."""
    facts, extracted = offer.candidate.facts, offer.extracted
    monthly = (extracted.monthly_pay_min, extracted.monthly_pay_max) if extracted else (None, None)
    if extracted is not None and any(bound is not None for bound in monthly):
        per_day = monthly_pay_per_day(extracted)
        return {
            "budget_min": None,
            "budget_max": None,
            "monthly_pay_min": monthly[0],
            "monthly_pay_max": monthly[1],
            "monthly_pay_currency": extracted.monthly_pay_currency,
            "monthly_pay_per_day_min": per_day[0],
            "monthly_pay_per_day_max": per_day[1],
        }
    if extracted is not None and (
        extracted.budget_min is not None or extracted.budget_max is not None
    ):
        return {
            "budget_min": extracted.budget_min,
            "budget_max": extracted.budget_max,
            "budget_currency": extracted.budget_currency,
        }
    return {
        "budget_min": facts.budget_min,
        "budget_max": facts.budget_max,
        "budget_currency": facts.currency,
    }


class InboxOffer(BaseModel):
    """One offer as the inbox lists it: what decides at a glance, as stated or extracted."""

    offer_id: str
    title: str
    score: int
    published_at: AwareDatetime
    sources: list[str]
    client: str | None
    daily_rate_min: float | None
    daily_rate_max: float | None
    # ISO 4217 code of the daily rate; None when no rate is stated, or when the extraction gave
    # one without its code.
    daily_rate_currency: str | None = None
    # An hourly rate an offer states instead of a daily one, shown in its place.
    hourly_rate_min: float | None = None
    hourly_rate_max: float | None = None
    hourly_rate_currency: str | None = None
    # A fixed price: the source's budget, else the one the text states; None for an offer paid by
    # the month, which its source may list as a fixed price.
    budget_min: float | None
    budget_max: float | None
    # ISO 4217 code of the budget; None for euros.
    budget_currency: str | None = None
    # A pay per month the text states, and what it pays a day over the working days of a month,
    # the figure the minimum daily rate reads; no figure a day for an employee's salary
    # (`domain/money.py`).
    monthly_pay_min: float | None = None
    monthly_pay_max: float | None = None
    monthly_pay_currency: str | None = None
    monthly_pay_per_day_min: float | None = None
    monthly_pay_per_day_max: float | None = None
    # How long the mission lasts in the site's or the offer's own words, its longest figure in
    # months, and its bucket, stated by its source or read in its text; None when unknown. The
    # interface shows the words in the offer's language only (`formatDuration`). A bucket taken as
    # long because the offer states none is `duration_assumed`.
    duration: str | None
    duration_months: float | None = None
    mission_duration: MissionDuration | None = None
    duration_assumed: bool = False
    # How much of a week the mission takes, stated by its source or read in its text; None when
    # unknown.
    workload: Workload | None = None
    # The language the offer is written in (ISO 639-1), read in its text, else its source's.
    language: str | None = None
    remote_policy: RemotePolicy | None
    # Codes of the countries or regions a remote offer limits candidates to (`domain/places.py`).
    remote_regions: list[str] = Field(default_factory=list)
    # Where the mission or the client is based, apart from the work mode.
    location: str | None = None
    # Code of the country the offer is in, or of the region it names instead (`domain/places.py`);
    # None when it names none.
    country: str | None = None
    # The contracts the offer proposes; empty when it states none.
    contract_types: list[ContractType] = Field(default_factory=list)
    # What the profile requires that the offer does not state, shown to check before applying.
    unconfirmed_requirements: list[Requirement] = Field(default_factory=list)
    tracking: TrackingStatus
    # Found by a run that ended today, in the user's time zone, and neither opened nor decided on
    # yet.
    is_new: bool = False
    # In the archive (`is_archived`): listed in its tab instead of its status's.
    archived: bool = False
    # What a search reads beside the title, the company and the location: the skills its source
    # lists and the offer's text (`of`). Never sent: the text is the detail's. Not the score's
    # reasons, written about the profile, which a skill of the profile would match in nearly every
    # offer.
    _skills_and_text: str = PrivateAttr(default="")
    # All of it folded by `fold_case_and_accents`, at the first search only, then kept: a search
    # reads each offer once per filter counted, and a listed offer is never changed.
    _searched_text: str | None = PrivateAttr(default=None)

    @classmethod
    def of(
        cls,
        offer: QualifiedOffer,
        tracking: TrackingStatus,
        is_new: bool = False,
        archived: bool = False,
    ) -> "InboxOffer":
        assert offer.score is not None, "only scored offers are stored"
        facts, extracted = offer.candidate.facts, offer.extracted
        work_mode = extracted.work_mode if extracted is not None else None
        remote_policy = work_mode.remote_policy if work_mode is not None else None
        if remote_policy in (None, RemotePolicy.UNKNOWN):
            remote_policy = facts.remote_policy
        listed = cls(
            offer_id=offer.offer_id,
            title=offer.title,
            score=offer.score.score,
            published_at=offer.published_at,
            sources=offer.sources,
            client=(extracted.client if extracted else None) or facts.company,
            daily_rate_min=(extracted.daily_rate_min if extracted else None)
            or facts.daily_rate_min,
            daily_rate_max=(extracted.daily_rate_max if extracted else None)
            or facts.daily_rate_max,
            daily_rate_currency=extracted.daily_rate_currency if extracted else None,
            hourly_rate_min=extracted.hourly_rate_min if extracted else None,
            hourly_rate_max=extracted.hourly_rate_max if extracted else None,
            hourly_rate_currency=extracted.hourly_rate_currency if extracted else None,
            **_budget_and_monthly_pay(offer),
            duration=extracted.duration_text if extracted else None,
            duration_months=extracted.duration_months if extracted else None,
            mission_duration=(extracted.duration if extracted else None) or facts.duration,
            duration_assumed=extracted.duration_assumed if extracted else False,
            workload=(extracted.workload if extracted else None) or facts.workload,
            language=(extracted.language if extracted else None) or facts.language,
            remote_policy=remote_policy,
            # Where the text limits candidates, else where the site says the client wants them.
            remote_regions=(work_mode.remote_regions if work_mode else []) or facts.remote_regions,
            location=extracted.location_text if extracted else facts.locality,
            country=(work_mode.country if work_mode else None) or facts.country,
            contract_types=extracted.contract_types if extracted else facts.contract_types,
            unconfirmed_requirements=offer.unconfirmed_requirements,
            tracking=tracking,
            is_new=is_new,
            archived=archived,
        )
        listed._skills_and_text = " ".join([*facts.skills, offer.candidate.text])
        return listed

    def matches(self, words: list[str]) -> bool:
        """Whether every word of a search is in the offer's title, company, location, skills or
        text, each at the start of one of its words, case and accents ignored
        (`word_start_pattern`)."""
        if not words:
            return True
        if self._searched_text is None:
            searched = [self.title, self.client, self.location, self._skills_and_text]
            self._searched_text = fold_case_and_accents(" ".join(filter(None, searched)))
        return all(word_start_pattern(word).search(self._searched_text) for word in words)

    @property
    def work_mode(self) -> RemotePolicy:
        """The work mode the inbox filters on: the one stated, else `unknown`."""
        return self.remote_policy or RemotePolicy.UNKNOWN

    @property
    def country_choice(self) -> str:
        """The country the inbox filters on: the one named, else `NO_COUNTRY`."""
        return self.country or NO_COUNTRY

    def proposes(self, contract: ContractChoice) -> bool:
        """Whether the offer matches this contract choice (`unknown`: it states none)."""
        if contract == "unknown":
            return not self.contract_types
        return ContractType(contract) in self.contract_types

    @property
    def duration_choice(self) -> DurationChoice:
        """The duration the inbox filters on: the one known, else `unknown`."""
        return self.mission_duration.value if self.mission_duration else "unknown"

    @property
    def workload_choice(self) -> WorkloadChoice:
        """The workload the inbox filters on: the one known, else `unknown`."""
        return self.workload.value if self.workload else "unknown"

    def published_within(self, period: PublicationPeriod, now: datetime) -> bool:
        return self.published_at >= now - timedelta(hours=PERIOD_HOURS[period])

    def is_paid(self, pay: PayChoice) -> bool:
        """Whether the offer matches this pay choice (`unknown`: it states no rate nor price)."""
        rate = any(
            bound is not None
            for bound in (
                self.daily_rate_min,
                self.daily_rate_max,
                self.hourly_rate_min,
                self.hourly_rate_max,
                self.monthly_pay_min,
                self.monthly_pay_max,
            )
        )
        fixed_price = self.budget_min is not None or self.budget_max is not None
        if pay == "rate":
            return rate
        if pay == "fixed_price":
            return fixed_price
        return not rate and not fixed_price


class InboxFilters(BaseModel):
    """What the inbox is filtered on. Within one filter the choices add up (an offer matches any
    of them); across filters, each one applies. A filter without a choice keeps every offer. The
    search keeps the offers that hold all of its words (`InboxOffer.matches`); blank, every one."""

    period: PublicationPeriod | None = None
    work_modes: list[RemotePolicy] = Field(default_factory=list)
    countries: list[CountryChoice] = Field(default_factory=list)
    contracts: list[ContractChoice] = Field(default_factory=list)
    pay: list[PayChoice] = Field(default_factory=list)
    durations: list[DurationChoice] = Field(default_factory=list)
    workloads: list[WorkloadChoice] = Field(default_factory=list)
    sources: list[SourceChoice] = Field(default_factory=list)
    search: str = Field(default="", max_length=MAX_SEARCH_CHARS)

    def keep(self, offer: InboxOffer, now: datetime, ignoring: FilterName | None = None) -> bool:
        """Whether the offer passes every filter, except the one `ignoring` names; the search
        always applies, as no choice counts it."""
        if not offer.matches(self.search.split()):
            return False
        if ignoring != "pay" and self.pay and not any(offer.is_paid(pay) for pay in self.pay):
            return False
        if ignoring != "source" and self.sources and not set(offer.sources) & set(self.sources):
            return False
        if (
            ignoring != "duration"
            and self.durations
            and offer.duration_choice not in self.durations
        ):
            return False
        if (
            ignoring != "workload"
            and self.workloads
            and offer.workload_choice not in self.workloads
        ):
            return False
        if ignoring != "period" and self.period and not offer.published_within(self.period, now):
            return False
        if ignoring != "work_mode" and self.work_modes and offer.work_mode not in self.work_modes:
            return False
        if ignoring != "country" and self.countries and offer.country_choice not in self.countries:
            return False
        return (
            ignoring == "contract"
            or not self.contracts
            or any(offer.proposes(contract) for contract in self.contracts)
        )


class CountryCount(BaseModel):
    country: CountryChoice
    count: int


class SourceCount(BaseModel):
    source: str
    count: int


class FilterCounts(BaseModel):
    """For each choice of each filter, how many offers of the statuses asked for it would show:
    those that match it and the choices of the other filters, whatever is chosen in its own. A
    choice with none is not available."""

    period: dict[PublicationPeriod, int]
    work_mode: dict[RemotePolicy, int]
    # The countries of the statuses' offers, whatever the filters, and those chosen: most offers
    # first, `unknown` last, so the list keeps its order while choices change.
    country: list[CountryCount]
    contract: dict[ContractChoice, int]
    pay: dict[PayChoice, int]
    duration: dict[DurationChoice, int]
    workload: dict[WorkloadChoice, int]
    # The sources of the statuses' offers, whatever the filters, and those chosen, most offers
    # first; an offer found on several sources counts for each.
    source: list[SourceCount]


def count_filter_choices(
    offers: list[InboxOffer], filters: InboxFilters, now: datetime
) -> FilterCounts:
    """The counts of every filter choice over `offers` (faceted counts: each filter is counted
    with the others applied and itself left out)."""

    def kept_by_the_others(name: FilterName) -> list[InboxOffer]:
        return [offer for offer in offers if filters.keep(offer, now, ignoring=name)]

    by_period = kept_by_the_others("period")
    modes = Counter(offer.work_mode for offer in kept_by_the_others("work_mode"))
    countries = Counter(offer.country_choice for offer in kept_by_the_others("country"))
    by_contract = kept_by_the_others("contract")
    by_pay = kept_by_the_others("pay")
    durations = Counter(offer.duration_choice for offer in kept_by_the_others("duration"))
    workloads = Counter(offer.workload_choice for offer in kept_by_the_others("workload"))
    sources = Counter(
        source for offer in kept_by_the_others("source") for source in set(offer.sources)
    )
    totals = Counter(offer.country_choice for offer in offers)
    listed = sorted(
        set(totals) | set(filters.countries),
        key=lambda code: (code == NO_COUNTRY, -totals[code], code),
    )
    source_totals = Counter(source for offer in offers for source in set(offer.sources))
    listed_sources = sorted(
        set(source_totals) | set(filters.sources),
        key=lambda source: (-source_totals[source], source),
    )
    return FilterCounts(
        period={
            period: sum(offer.published_within(period, now) for offer in by_period)
            for period in PERIOD_HOURS
        },
        work_mode={mode: modes[mode] for mode in WORK_MODES},
        country=[CountryCount(country=code, count=countries[code]) for code in listed],
        contract={
            contract: sum(offer.proposes(contract) for offer in by_contract)
            for contract in CONTRACT_CHOICES
        },
        pay={pay: sum(offer.is_paid(pay) for offer in by_pay) for pay in PAY_CHOICES},
        duration={duration: durations[duration] for duration in DURATION_CHOICES},
        workload={workload: workloads[workload] for workload in WORKLOAD_CHOICES},
        source=[SourceCount(source=name, count=sources[name]) for name in listed_sources],
    )


class Inbox(BaseModel):
    """A page of the offers asked for (`INBOX_PAGE_SIZE` from `offset`), best score first;
    how many the whole list holds; how many offers each tab holds with the filters applied (each
    status's current offers, and the archived ones); and the counts of the filters' choices."""

    offers: list[InboxOffer]
    total: int = Field(
        description="How many offers the list asked for holds with the filters, every page "
        "together: more pages follow while `offset` plus the page's offers is below it."
    )
    counts: dict[InboxTab, int]
    filter_counts: FilterCounts


def build_inbox(
    offers: list[InboxOffer],
    tracking: list[TrackingStatus],
    filters: InboxFilters,
    now: datetime,
    offset: int = 0,
    archived: bool = False,
) -> Inbox:
    """The inbox of these tracking statuses from all the offers, in their order (best score
    first, then newest): their current offers, or their archived ones, the page that starts at
    `offset`."""

    def asked(offer: InboxOffer) -> bool:
        return offer.tracking in tracking and offer.archived == archived

    kept = [offer for offer in offers if filters.keep(offer, now)]
    counts: dict[InboxTab, int] = dict.fromkeys(INBOX_TABS, 0)
    for offer in kept:
        counts["archived" if offer.archived else offer.tracking] += 1
    listed = [offer for offer in kept if asked(offer)]
    return Inbox(
        offers=listed[offset : offset + INBOX_PAGE_SIZE],
        total=len(listed),
        counts=counts,
        filter_counts=count_filter_choices(
            [offer for offer in offers if asked(offer)], filters, now
        ),
    )


class ApplicationDraft(BaseModel):
    """The draft of the user's application to an offer, as the AI wrote it on their request or
    as they last saved it, with what the offer asks that their profile did not state."""

    text: str = Field(
        min_length=1,
        max_length=MAX_DRAFT_CHARS,
        description="The draft in Markdown, as the interface's editor writes it.",
    )
    gaps: list[str] = Field(
        description="What the offer asks that the profile did not state, as listed when the "
        "draft was written, for the user to add if it is true; empty for a draft written by hand."
    )
    answers: list[DraftAnswer] = Field(
        description="Each question of the site's application form, as the draft was written, "
        "with its answer, empty where the user answers it themselves; empty for an offer whose "
        "site asks none, and for a draft written by hand."
    )
    updated_at: AwareDatetime


class TailoredCv(BaseModel):
    """The CV tailored to an offer, as the AI wrote it on the user's request or as they last saved
    it, held on one page."""

    content: CvContent
    updated_at: AwareDatetime


class OfferDetail(BaseModel):
    offer: QualifiedOffer
    # What decides at a glance, merged as the inbox lists it (extracted, else the source's).
    summary: InboxOffer
    tracking: Tracking
    application_draft: ApplicationDraft | None = Field(
        default=None, description="The draft of an application to the offer; null until asked."
    )
    tailored_cv: TailoredCv | None = Field(
        default=None, description="The CV tailored to the offer; null until asked."
    )
    trace_url: str | None = Field(
        default=None,
        description="When the deployment names its LangSmith project: the offer's LLM calls in "
        "LangSmith.",
    )


class StoredRun(BaseModel):
    run_id: str
    state: StoredRunState
    started_at: AwareDatetime
    finished_at: AwareDatetime | None
    summary: RunSummary | None
    error: str | None = None


def _stored_run(row: tuple[Any, ...]) -> StoredRun:
    """A run read back from `run_id, state, started_at, finished_at, summary, error`."""
    run_id, state, started_at, finished_at, summary, error = row
    return StoredRun(
        run_id=str(run_id),
        state=state,
        started_at=started_at,
        finished_at=finished_at,
        summary=RunSummary.model_validate(summary) if summary is not None else None,
        error=error,
    )


class RunHistoryEntry(BaseModel):
    """One run as the history lists it: how it started and ended, and its totals, with the average
    score of the offers it qualified, which its summary kept when it ended."""

    run_id: str
    trigger: RunTrigger
    state: StoredRunState
    started_at: AwareDatetime
    finished_at: AwareDatetime | None
    summary: RunSummary | None
    error: str | None
    cost_usd: float | None = Field(
        description="What a stopped run cost before it stopped; a completed run's cost is in "
        "its summary."
    )
    sources_to_run_again: list[str] = Field(
        default=[],
        description="The failed sources a run of them again would read: offered on the latest "
        "run that ran, once it completed (`POST /runs/{run_id}/rerun`).",
    )


MAX_HISTORY_RUNS = 100


class OfferNotApplied(Exception):
    """An offer archived by hand, or taken out of the archive, that the user did not apply to."""


class PostgresInbox:
    """The `app` results of one user (a connection per call, as the parameter store)."""

    def __init__(self, conninfo: str) -> None:
        self.conninfo = conninfo

    def _rows(self, query: str, params: dict[str, Any]) -> list[tuple[Any, ...]]:
        with psycopg.connect(self.conninfo) as connection:
            return connection.execute(query, params).fetchall()

    def _models[T: BaseModel](self, model: type[T], query: str, params: dict[str, Any]) -> list[T]:
        """The rows of `query` as `model`s, each column named after the field it fills, so the
        mapping reads in the query rather than in an unpacking that follows its order."""
        with (
            psycopg.connect(self.conninfo) as connection,
            connection.cursor(row_factory=class_row(model)) as cursor,
        ):
            return cursor.execute(query, params).fetchall()

    def list_offers(
        self,
        tracking: list[TrackingStatus],
        filters: InboxFilters,
        *,
        archive_after_days: int,
        time_zone: str,
        archived: bool = False,
        min_score: int = 0,
        offset: int = 0,
    ) -> Inbox:
        """The current offers with these tracking statuses that pass the filters, or their
        archived ones (`is_archived`, after `archive_after_days`), best score first, then newest,
        a page from `offset`, with the list's total and
        the counts of the tabs and of the filters' choices. An offer left to review below
        `min_score` is hidden, from every count too; one the user decided on stays, whatever its
        score. An offer is new when a run found it today in `time_zone`. The facts filtered on are
        read from each offer (extracted, else its source's), so the offers are read whole: it
        keeps 30 days of offers, plus those the user applied to."""
        rows = self._rows(
            f"""
            select o.offer, o.tracking_status, {_FOUND_AT_SQL}, o.archived_at, {_IS_NEW_SQL}
            from app.offers o
            join app.runs r on r.run_id = o.first_run_id
            where (o.tracking_status <> 'to_review' or o.score >= %(min_score)s)
            order by o.score desc, o.published_at desc, o.offer_id
            """,
            {"min_score": min_score, "today_starts_at": start_of_today(time_zone)},
        )
        now = datetime.now(UTC)
        offers = []
        for offer, status, found_at, archived_at, is_new in rows:
            qualified = QualifiedOffer.model_validate(offer)
            in_archive = is_archived(status, found_at, archived_at, archive_after_days, now)
            offers.append(InboxOffer.of(qualified, status, is_new, in_archive))
        return build_inbox(offers, tracking, filters, now, offset, archived)

    def read_offer(
        self, offer_id: str, *, archive_after_days: int, time_zone: str
    ) -> OfferDetail | None:
        """One offer in full, with the user's decision, whether it is archived and new (found
        today in `time_zone`); None when it has no such offer."""
        with (
            psycopg.connect(self.conninfo) as connection,
            connection.cursor(row_factory=dict_row) as cursor,
        ):
            row = cursor.execute(
                f"""
                select o.offer, {_FOUND_AT_SQL} as found_at, {_TRACKING_SQL},
                  {_IS_NEW_SQL} as is_new, application_draft, application_draft_gaps,
                  application_draft_answers, application_draft_updated_at, tailored_cv,
                  tailored_cv_updated_at
                from app.offers o
                join app.runs r on r.run_id = o.first_run_id
                where o.offer_id = %(offer)s
                """,
                {"offer": offer_id, "today_starts_at": start_of_today(time_zone)},
            ).fetchone()
        if row is None:
            return None
        tracking = Tracking.model_validate({name: row[name] for name in Tracking.model_fields})
        qualified = QualifiedOffer.model_validate(row["offer"])
        is_new = row["is_new"]
        in_archive = is_archived(
            tracking.status,
            row["found_at"],
            tracking.archived_at,
            archive_after_days,
            datetime.now(UTC),
        )
        draft = None
        if row["application_draft"] is not None:
            draft = ApplicationDraft(
                text=row["application_draft"],
                gaps=row["application_draft_gaps"],
                answers=row["application_draft_answers"],
                updated_at=row["application_draft_updated_at"],
            )
        cv = None
        if row["tailored_cv"] is not None:
            cv = TailoredCv(content=row["tailored_cv"], updated_at=row["tailored_cv_updated_at"])
        return OfferDetail(
            offer=qualified,
            summary=InboxOffer.of(qualified, tracking.status, is_new, in_archive),
            tracking=tracking,
            application_draft=draft,
            tailored_cv=cv,
        )

    def save_application_draft(
        self, offer_id: str, text: str, gaps: list[str], answers: list[DraftAnswer]
    ) -> ApplicationDraft | None:
        """Keep the draft the AI wrote for the offer, in place of the one it had; None when there
        is no such offer."""
        saved = self._models(
            ApplicationDraft,
            f"""
            update app.offers
            set application_draft = %(text)s, application_draft_gaps = %(gaps)s,
              application_draft_answers = %(answers)s, application_draft_updated_at = now()
            where offer_id = %(offer)s
            returning {_DRAFT_SQL}
            """,
            {
                "offer": offer_id,
                "text": text,
                "gaps": Jsonb(gaps),
                "answers": Jsonb([answer.model_dump(mode="json") for answer in answers]),
            },
        )
        return saved[0] if saved else None

    def change_application_draft(self, offer_id: str, text: str) -> ApplicationDraft | None:
        """Keep the draft's text as the user changed it, its gaps and answers as they were (none
        for a draft the user wrote without the AI); None when there is no such offer."""
        saved = self._models(
            ApplicationDraft,
            f"""
            update app.offers
            set application_draft = %(text)s,
              application_draft_gaps = coalesce(application_draft_gaps, '[]'::jsonb),
              application_draft_answers = coalesce(application_draft_answers, '[]'::jsonb),
              application_draft_updated_at = now()
            where offer_id = %(offer)s
            returning {_DRAFT_SQL}
            """,
            {"offer": offer_id, "text": text},
        )
        return saved[0] if saved else None

    def delete_application_draft(self, offer_id: str) -> bool:
        """Forget the offer's draft, its gaps and answers with it; False when there is no such
        offer."""
        return bool(
            self._rows(
                """
                update app.offers
                set application_draft = null, application_draft_gaps = null,
                  application_draft_answers = null, application_draft_updated_at = null
                where offer_id = %(offer)s
                returning 1
                """,
                {"offer": offer_id},
            )
        )

    def read_tailored_cv(self, offer_id: str) -> TailoredCv | None:
        """The offer's tailored CV; None when it has none, or there is no such offer."""
        saved = self._models(
            TailoredCv,
            f"""
            select {_CV_SQL} from app.offers
            where offer_id = %(offer)s and tailored_cv is not null
            """,
            {"offer": offer_id},
        )
        return saved[0] if saved else None

    def save_tailored_cv(self, offer_id: str, content: CvContent) -> TailoredCv | None:
        """Keep the CV the AI wrote for the offer, or the user changed, in place of the one it
        had; None when there is no such offer."""
        saved = self._models(
            TailoredCv,
            f"""
            update app.offers
            set tailored_cv = %(content)s, tailored_cv_updated_at = now()
            where offer_id = %(offer)s
            returning {_CV_SQL}
            """,
            {"offer": offer_id, "content": Jsonb(content.model_dump(mode="json"))},
        )
        return saved[0] if saved else None

    def delete_tailored_cv(self, offer_id: str) -> bool:
        """Forget the offer's tailored CV; False when there is no such offer."""
        return bool(
            self._rows(
                """
                update app.offers
                set tailored_cv = null, tailored_cv_updated_at = null
                where offer_id = %(offer)s
                returning 1
                """,
                {"offer": offer_id},
            )
        )

    def mark_opened(self, offer_id: str) -> bool:
        """Record that the user opened the offer, the first time only; False when there is no
        such offer."""
        return bool(
            self._rows(
                """
                update app.offers set opened_at = coalesce(opened_at, now())
                where offer_id = %(offer)s
                returning 1
                """,
                {"offer": offer_id},
            )
        )

    def save_tracking(
        self,
        offer_id: str,
        status: TrackingStatus,
        note: str | None,
        reason: DismissalReason | None = None,
    ) -> Tracking | None:
        """Record the user's decision; None when there is no such offer. A reason is
        recorded only with the dismissed status (the database refuses one otherwise). An offer
        decided on counts as opened: it is no longer new. A new status takes the offer out of the
        archive it was put in by hand; a note saved with the same status leaves it there."""
        saved = self._models(
            Tracking,
            f"""
            update app.offers
            set tracking_status = %(status)s, tracking_reason = %(reason)s,
              tracking_note = %(note)s, tracking_updated_at = now(),
              opened_at = coalesce(opened_at, now()),
              archived_at = case when tracking_status = %(status)s then archived_at end
            where offer_id = %(offer)s
            returning {_TRACKING_SQL}
            """,
            {"offer": offer_id, "status": status, "reason": reason, "note": note},
        )
        return saved[0] if saved else None

    def save_archived(self, offer_id: str, archived: bool) -> Tracking | None:
        """Archive the offer the user applied to, or take it out of the archive; None when the
        offer does not exist. Only an offer the user applied to is archived by hand
        (`OfferNotApplied` otherwise): every other one goes there on its own."""
        saved = self._models(
            Tracking,
            f"""
            update app.offers
            set archived_at = case when %(archived)s then coalesce(archived_at, now()) end
            where offer_id = %(offer)s and tracking_status = 'applied'
            returning {_TRACKING_SQL}
            """,
            {"offer": offer_id, "archived": archived},
        )
        if saved:
            return saved[0]
        exists = self._rows(
            "select 1 from app.offers where offer_id = %(offer)s",
            {"offer": offer_id},
        )
        if exists:
            raise OfferNotApplied(offer_id)
        return None

    def run_started_at(self, run_id: str) -> datetime | None:
        """When the run `run_id` started (its LangSmith trace's start); None for a run
        that does not exist, and for one a restart took up, whose second part has a trace
        of its own (the link then searches the project for the offer), or whose failed sources
        ran again, each time in a trace of its own too."""
        rows = self._rows(
            """
            select started_at from app.runs
            where run_id = %(run)s and resumes = 0
              and coalesce(jsonb_array_length(summary -> 'reruns'), 0) = 0
            """,
            {"run": run_id},
        )
        return rows[0][0] if rows else None

    def latest_run(self) -> StoredRun | None:
        """The run with the latest news, whatever its end: the one that ended last, or
        started last while it has no end (a run that ended after a skipped day was recorded comes
        first); None before its first one."""
        rows = self._rows(
            """
            select run_id, state, started_at, finished_at, summary, error
            from app.runs
            order by coalesce(finished_at, started_at) desc
            limit 1
            """,
            {},
        )
        return _stored_run(rows[0]) if rows else None

    def latest_ran_run(self) -> StoredRun | None:
        """The latest run that started, a skipped day aside: the one whose failed sources may run
        again, as no run read them since (`POST /runs/{run_id}/rerun`); None before the first."""
        rows = self._rows(
            """
            select run_id, state, started_at, finished_at, summary, error
            from app.runs
            where state <> 'skipped'
            order by started_at desc
            limit 1
            """,
            {},
        )
        return _stored_run(rows[0]) if rows else None

    def list_run_history(self, limit: int = 30) -> list[RunHistoryEntry]:
        """The runs, newest first."""
        return self._models(
            RunHistoryEntry,
            """
            select run_id::text as run_id, trigger, state, started_at, finished_at, summary,
              error, cost_usd::float8 as cost_usd
            from app.runs
            order by started_at desc
            limit %(limit)s
            """,
            {"limit": limit},
        )

    def has_scheduled_run_on(self, day: date, time_zone: str) -> bool:
        """Whether the daily run of `day` (in `time_zone`, the user's) is recorded, whatever its
        state: going (a restart takes it up), or ended in any way."""
        return bool(
            self._rows(
                """
                select 1
                from app.runs
                where trigger = 'scheduled'
                  and started_at >= %(starts)s and started_at < %(ends)s
                limit 1
                """,
                {
                    "starts": start_of_day(day, time_zone),
                    "ends": start_of_day(day + timedelta(days=1), time_zone),
                },
            )
        )
