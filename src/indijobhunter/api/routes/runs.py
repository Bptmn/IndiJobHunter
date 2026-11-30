"""Runs routes: start a run of the profile in the background, follow it, stop it, and
the last run.

A run in progress, or finished since the API started, is known to the run manager; the runs
before are in the database, where their results went.
"""

from uuid import UUID

from fastapi import APIRouter

from indijobhunter.api.models import CONFLICT, INVALID, NOT_FOUND, ErrorResponse, Responses
from indijobhunter.api.run_manager import LastRun, RunStatus
from indijobhunter.api.services import Parameters, Services, extra_sinks_for
from indijobhunter.runner import RunOptions

router = APIRouter(tags=["runs"])

START_REFUSED = NOT_FOUND | CONFLICT | INVALID
RUN_OVER: Responses = {409: {"model": ErrorResponse, "description": "The run is already over."}}


@router.post("/runs", status_code=202, response_model=RunStatus, responses=START_REFUSED)
def start_run(parameters: Parameters, services: Services) -> RunStatus:
    """Start a run in the background, with the sources the user switched on. It answers once its
    graph starts, or with its parameters error; a conflict while another run goes."""
    return services.runs.start_run(
        parameters.load_run_parameters(),
        RunOptions(),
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


@router.get("/last-run", response_model=LastRun | None)
def read_last_run(services: Services) -> LastRun | None:
    """The run going, or else the one with the latest news, among those this process knows and
    the one stored with the latest news (`RunManager.last_run`); none before the first run."""
    return services.runs.last_run(services.inbox.latest_run)
