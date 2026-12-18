"""Runs routes: start a run of the profile in the background, follow it, stop it, and
the last run.

A run in progress, or finished since the API started, is known to the run manager; the runs
before are in the database, where their results went.
"""

from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from indijobhunter.api.models import CONFLICT, INVALID, NOT_FOUND, ErrorResponse, Responses
from indijobhunter.api.run_manager import (
    LastRun,
    RunStatus,
    offer_sources_to_run_again,
    rerun_options,
)
from indijobhunter.api.services import Parameters, Services, extra_sinks_for
from indijobhunter.config.settings import available_sources
from indijobhunter.domain.output import DEFAULT_LOOKBACK_DAYS, MAX_LOOKBACK_DAYS
from indijobhunter.reporting.inbox import start_of_today
from indijobhunter.runner import RunOptions

router = APIRouter(tags=["runs"])

START_REFUSED = NOT_FOUND | CONFLICT | INVALID
RUN_OVER: Responses = {409: {"model": ErrorResponse, "description": "The run is already over."}}


class RunStart(BaseModel):
    """How far back the run reads: a first run (the onboarding's, or the inbox's fresh start once
    no source has read anything) asks for the days the user chose, any other run reads the last
    day."""

    lookback_days: int = Field(
        default=DEFAULT_LOOKBACK_DAYS,
        ge=1,
        le=MAX_LOOKBACK_DAYS,
        description="How many days back a source with nothing read yet, or reading its window "
        "again after a change of the profile or the keywords, reads in this run; a source "
        "that read since resumes where it stopped.",
    )


@router.post("/runs", status_code=202, response_model=RunStatus, responses=START_REFUSED)
def start_run(
    parameters: Parameters, services: Services, start: RunStart | None = None
) -> RunStatus:
    """Start a run in the background, with the sources the user switched on, the last day read
    back unless the body asks for more. It answers once its graph starts, or with its parameters
    error; a conflict while another run goes."""
    return services.runs.start_run(
        parameters.load_run_parameters(),
        RunOptions(lookback_days=(start or RunStart()).lookback_days),
        extra_sinks=extra_sinks_for(services),
    )


@router.post(
    "/runs/{run_id}/stop",
    status_code=202,
    response_model=RunStatus,
    responses=NOT_FOUND | RUN_OVER | INVALID,
)
def stop_run(run_id: UUID, services: Services) -> RunStatus:
    """Stop a run: it ends at its next step (`stop_requested` until then). The offers it already
    qualified stay in the inbox; the rest of its work is not kept, and the next run reads the same
    offers again. A run this process does not know is not found; one already over is a
    conflict."""
    return services.runs.stop_run(str(run_id))


@router.post(
    "/runs/{run_id}/rerun", status_code=202, response_model=RunStatus, responses=START_REFUSED
)
def rerun_failed_sources(run_id: UUID, parameters: Parameters, services: Services) -> RunStatus:
    """Run again the failed sources of the latest run that ran, those still switched on, under its
    id: the new offers go through every step, and the run's row gets what it found and cost
    (`RunSummary.with_rerun`). Its status is that run's, going while the sources are read. A
    conflict for another run, one that ended before today (the next run reads its failed sources
    from where they failed), one with no failed source left, or while a run goes."""
    run_parameters = parameters.load_run_parameters()
    options = rerun_options(
        str(run_id),
        services.inbox.latest_ran_run(),
        available_sources(run_parameters.settings),
        start_of_today(run_parameters.settings.time_zone_in_force),
    )
    return services.runs.start_run(run_parameters, options, extra_sinks=extra_sinks_for(services))


@router.get("/last-run", response_model=LastRun | None)
def read_last_run(services: Services, parameters: Parameters) -> LastRun | None:
    """The run going, or else the one with the latest news, among those this process knows and
    the one stored with the latest news (`RunManager.last_run`); none before the first run. A
    completed run that is the latest to have run offers its failed sources to run again, on the
    day it ended."""
    last = services.runs.last_run(services.inbox.latest_run)
    if last is None or not last.summary or not last.summary.failed_sources:
        return last
    settings = parameters.load_settings()
    return offer_sources_to_run_again(
        last,
        services.inbox.latest_ran_run,
        available_sources(settings),
        start_of_today(settings.time_zone_in_force),
    )
