"""Inbox routes: the offers across runs with the user's tracking status, current or
archived, one offer in full, the decision on an offer, the archive of an offer the user applied
to, the draft of an application to an offer, the offers stored by tab and their deletion, and the
history of the runs.

They read the user's results in the database.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from indijobhunter.analysis.application_draft import (
    MAX_DRAFT_CHARS,
    MAX_DRAFT_NOTE_CHARS,
    write_application_draft,
)
from indijobhunter.api.data_reset import DatabaseBusyError
from indijobhunter.api.models import (
    BUSY,
    CONFLICT,
    DEMO_REFUSAL,
    INVALID,
    LLM_FAILED,
    NOT_FOUND,
    ErrorResponse,
    Responses,
)
from indijobhunter.api.offer_deletion import StoredOffers, delete_offers, read_stored_offers
from indijobhunter.api.run_manager import mark_sources_to_run_again
from indijobhunter.api.services import Parameters, Services, refuse_on_a_demo
from indijobhunter.api.trace_links import offer_trace_url
from indijobhunter.config.settings import available_sources
from indijobhunter.domain.items import RemotePolicy
from indijobhunter.domain.triage import DismissalReason
from indijobhunter.reporting.inbox import (
    INBOX_PAGE_SIZE,
    MAX_HISTORY_RUNS,
    MAX_NOTE_CHARS,
    MAX_SEARCH_CHARS,
    ApplicationDraft,
    ContractChoice,
    CountryChoice,
    DurationChoice,
    Inbox,
    InboxFilters,
    InboxTab,
    OfferDetail,
    OfferNotApplied,
    PayChoice,
    PostgresInbox,
    PublicationPeriod,
    RunHistoryEntry,
    SourceChoice,
    Tracking,
    TrackingStatus,
    WorkloadChoice,
    start_of_today,
)

router = APIRouter(tags=["inbox"])

NOT_APPLIED: Responses = {
    409: {"model": ErrorResponse, "description": "The user did not apply to the offer."}
}


async def get_inbox(services: Services) -> PostgresInbox:
    """The user's results, in the database."""
    return services.inbox


InboxStore = Annotated[PostgresInbox, Depends(get_inbox)]


class TrackingUpdate(BaseModel):
    """The user's decision on an offer: its status, why it is dismissed, and a note."""

    status: TrackingStatus
    reason: DismissalReason | None = Field(
        default=None, description="Why the offer is dismissed: only with the dismissed status."
    )
    note: str | None = Field(default=None, max_length=MAX_NOTE_CHARS)

    @model_validator(mode="after")
    def _reason_only_when_dismissed(self) -> "TrackingUpdate":
        if self.reason is not None and self.status != "dismissed":
            raise ValueError("a reason goes only with the dismissed status")
        return self


class ArchiveUpdate(BaseModel):
    """Whether an offer the user applied to goes to the archive, or comes out of it."""

    archived: bool


class ApplicationDraftRequest(BaseModel):
    """What the user tells the AI for one draft of their application."""

    note: str = Field(
        default="",
        max_length=MAX_DRAFT_NOTE_CHARS,
        description="The user's own words for this draft (an experience to put forward, a tone, "
        "a detail to add), kept nowhere; empty: none.",
    )


class ApplicationDraftChange(BaseModel):
    """The draft of an application as the user changed it."""

    text: str = Field(
        max_length=MAX_DRAFT_CHARS,
        description="The draft's text in Markdown; blank: the draft is forgotten.",
    )


@router.get("/offers", response_model=Inbox, responses=INVALID)
def list_offers(
    inbox: InboxStore,
    parameters: Parameters,
    tracking: Annotated[list[TrackingStatus], Query()] = ["to_review"],  # noqa: B006
    archived: Annotated[
        bool,
        Query(
            description="The archived offers of these statuses instead of their current ones: "
            "those found more than the user's `archive_after_days` ago, and those they "
            "applied to and archived."
        ),
    ] = False,
    period: Annotated[
        PublicationPeriod | None,
        Query(description="Only the offers published within the last 24 hours, 7 or 30 days."),
    ] = None,
    work_mode: Annotated[
        list[RemotePolicy],
        Query(description="Only the offers in one of these work modes (`unknown`: none stated)."),
    ] = [],  # noqa: B006
    country: Annotated[
        list[CountryChoice],
        Query(description="Only the offers in one of these countries (`unknown`: none named)."),
    ] = [],  # noqa: B006
    contract: Annotated[
        list[ContractChoice],
        Query(description="Only the offers proposing one of these contracts (`unknown`: none)."),
    ] = [],  # noqa: B006
    pay: Annotated[
        list[PayChoice],
        Query(
            description="Only the offers paid in one of these ways: `rate` (a daily or hourly "
            "rate), `fixed_price` (a budget), `unknown` (neither stated)."
        ),
    ] = [],  # noqa: B006
    duration: Annotated[
        list[DurationChoice],
        Query(
            description="Only the missions of one of these durations: `short` (under 2 months), "
            "`intermediate` (2 to under 6), `long` (6 or more, or none stated by a mission "
            "that is not a fixed-price project), `unknown` (none stated by a fixed-price project)."
        ),
    ] = [],  # noqa: B006
    workload: Annotated[
        list[WorkloadChoice],
        Query(
            description="Only the missions taking one of these parts of a week: `full_time` "
            "(30 hours or more), `part_time` (less), `unknown` (none stated)."
        ),
    ] = [],  # noqa: B006
    source: Annotated[
        list[SourceChoice],
        Query(description="Only the offers found on one of these sources."),
    ] = [],  # noqa: B006
    search: Annotated[
        str,
        Query(
            max_length=MAX_SEARCH_CHARS,
            description="Only the offers holding every word of it, each at the start of a word, "
            "case and accents ignored, in their title, company, location, skills or text; "
            "blank: every offer.",
        ),
    ] = "",
    offset: Annotated[
        int,
        Query(
            ge=0,
            description="Where the page starts in the list: 0 for the first "
            f"{INBOX_PAGE_SIZE} offers, then the number of offers already shown.",
        ),
    ] = 0,
) -> Inbox:
    """The current offers with these tracking statuses that pass the filters and hold the words
    searched, or their archived ones, best score first, then newest, 50 at a time from `offset`
    (`INBOX_PAGE_SIZE`), with how many the whole list holds; how many offers each tab holds with
    the filters and the search applied (each status's current offers, and the archive); and, for
    each filter choice, how many offers of the list asked for it would show. An offer left to
    review and scored below the user's `min_score_shown` is hidden, from the counts too."""
    filters = InboxFilters(
        period=period,
        work_modes=work_mode,
        countries=country,
        contracts=contract,
        pay=pay,
        durations=duration,
        workloads=workload,
        sources=source,
        search=search,
    )
    settings = parameters.load_settings()
    return inbox.list_offers(
        tracking,
        filters,
        archive_after_days=settings.archive_after_days,
        time_zone=settings.time_zone_in_force,
        archived=archived,
        min_score=settings.min_score_shown,
        offset=offset,
    )


@router.get("/offers/{offer_id}", response_model=OfferDetail, responses=NOT_FOUND | INVALID)
def read_offer(
    offer_id: str,
    inbox: InboxStore,
    parameters: Parameters,
    services: Services,
) -> OfferDetail:
    """The whole offer (facts, text, score per criterion), the user's decision on it and whether
    it is archived; when the deployment names its LangSmith project, the link to its LLM calls."""
    settings = parameters.load_settings()
    detail = inbox.read_offer(
        offer_id,
        archive_after_days=settings.archive_after_days,
        time_zone=settings.time_zone_in_force,
    )
    if detail is None:
        raise HTTPException(404, f"no offer {offer_id}")
    if services.langsmith_project_url is not None:
        run_id = detail.offer.run_id
        url = offer_trace_url(
            services.langsmith_project_url, offer_id, run_id, inbox.run_started_at(run_id)
        )
        detail = detail.model_copy(update={"trace_url": url})
    return detail


@router.put("/offers/{offer_id}/opened", status_code=204, responses=NOT_FOUND | INVALID)
def mark_opened(offer_id: str, inbox: InboxStore) -> None:
    """Record that the user opened the offer: it is no longer shown as new."""
    if not inbox.mark_opened(offer_id):
        raise HTTPException(404, f"no offer {offer_id}")


@router.put("/offers/{offer_id}/tracking", response_model=Tracking, responses=NOT_FOUND | INVALID)
def save_tracking(offer_id: str, body: TrackingUpdate, inbox: InboxStore) -> Tracking:
    """Record the tracking status, the dismissal reason and the note of an offer; a later run
    never changes them."""
    tracking = inbox.save_tracking(offer_id, body.status, body.note, body.reason)
    if tracking is None:
        raise HTTPException(404, f"no offer {offer_id}")
    return tracking


@router.put(
    "/offers/{offer_id}/archived",
    response_model=Tracking,
    responses=NOT_FOUND | NOT_APPLIED | INVALID,
)
def save_archived(offer_id: str, body: ArchiveUpdate, inbox: InboxStore) -> Tracking:
    """Archive an offer the user applied to, or take it out of the archive; its status stays.
    Every other offer moves to the archive on its own, `archive_after_days` after a run found it."""
    try:
        tracking = inbox.save_archived(offer_id, body.archived)
    except OfferNotApplied:
        raise HTTPException(409, "only an offer you applied to is archived by hand") from None
    if tracking is None:
        raise HTTPException(404, f"no offer {offer_id}")
    return tracking


@router.post(
    "/offers/{offer_id}/application-draft",
    response_model=ApplicationDraft,
    responses=NOT_FOUND | INVALID | LLM_FAILED,
)
def write_draft(
    offer_id: str,
    body: ApplicationDraftRequest,
    inbox: InboxStore,
    parameters: Parameters,
    services: Services,
) -> ApplicationDraft:
    """Ask the AI for the draft of an application to the offer, from the profile against the
    offer's text, following the user's note, with an answer to each question of the site's
    application form (one call), and keep it with the offer in place of the one it had. The note
    is kept nowhere."""
    settings = parameters.load_settings()
    detail = inbox.read_offer(
        offer_id,
        archive_after_days=settings.archive_after_days,
        time_zone=settings.time_zone_in_force,
    )
    if detail is None:
        raise HTTPException(404, f"no offer {offer_id}")
    profile = parameters.load_profile()
    llm = services.build_llm(settings)
    # A failed call answers `502` (api/app.py).
    written = write_application_draft(
        profile, detail.offer, body.note, llm, {"command": "api:application_draft"}
    )
    if not written.text:
        raise HTTPException(
            502, f"no usable draft was written (cost ${written.cost.cost_usd or 0.0:.4f})"
        )
    saved = inbox.save_application_draft(offer_id, written.text, written.gaps, written.answers)
    if saved is None:  # the offer was deleted while the AI wrote
        raise HTTPException(404, f"no offer {offer_id}")
    return saved


@router.put(
    "/offers/{offer_id}/application-draft",
    response_model=ApplicationDraft | None,
    responses=NOT_FOUND | INVALID,
)
def change_draft(
    offer_id: str, body: ApplicationDraftChange, inbox: InboxStore
) -> ApplicationDraft | None:
    """Keep the draft as the user changed it, or wrote it without the AI, its gaps and answers as
    they were; a blank text forgets the draft and answers null."""
    text = body.text.strip()
    if not text:
        if not inbox.delete_application_draft(offer_id):
            raise HTTPException(404, f"no offer {offer_id}")
        return None
    saved = inbox.change_application_draft(offer_id, text)
    if saved is None:
        raise HTTPException(404, f"no offer {offer_id}")
    return saved


@router.get("/stored-offers", response_model=StoredOffers, responses=INVALID)
def read_stored(inbox: InboxStore, parameters: Parameters) -> StoredOffers:
    """Every offer stored, counted by the tab it is listed in, the lowest score shown hiding
    none, and whether the next run is a first run (no source has read anything yet)."""
    archive_after_days = parameters.load_settings().archive_after_days
    return read_stored_offers(inbox.conninfo, archive_after_days)


@router.delete(
    "/stored-offers",
    response_model=StoredOffers,
    responses=CONFLICT | BUSY | INVALID | DEMO_REFUSAL,
    dependencies=[Depends(refuse_on_a_demo)],
)
def delete_stored(
    inbox: InboxStore,
    parameters: Parameters,
    services: Services,
    tab: Annotated[
        list[InboxTab],
        Query(min_length=1, description="The tabs whose offers go, one at least."),
    ],
) -> StoredOffers:
    """Delete the offers of these tabs with their decisions, what memory knows of them and every
    source's cursor, so the next run reads back the days it is started with; once no offer is
    left, the profile's whole memory. The profile, keywords, settings and the history of the runs
    stay. Answers what is left. Refused while a run goes (stop it first) and on a demo, whose
    offers every visitor shares, and unavailable, nothing deleted, while another session of the
    database holds a table."""
    archive_after_days = parameters.load_settings().archive_after_days
    try:
        return services.runs.delete_while_idle(
            lambda: delete_offers(inbox.conninfo, tab, archive_after_days)
        )
    except DatabaseBusyError as exc:
        raise HTTPException(503, "the database is busy: nothing was deleted, try again") from exc


@router.get("/run-history", response_model=list[RunHistoryEntry], responses=INVALID)
def list_run_history(
    inbox: InboxStore,
    parameters: Parameters,
    services: Services,
    limit: Annotated[int, Query(ge=1, le=MAX_HISTORY_RUNS)] = 30,
) -> list[RunHistoryEntry]:
    """The runs, newest first: trigger, outcome, totals and the average score of the
    offers each one qualified; the latest run that ran, once completed and while no run goes,
    with the failed sources it offers to run again, on the day it ended."""
    settings = parameters.load_settings()
    return mark_sources_to_run_again(
        inbox.list_run_history(limit),
        available_sources(settings),
        run_going=services.runs.is_run_going(),
        today_starts_at=start_of_today(settings.time_zone_in_force),
    )
