"""User routes: the signed-in user's time zone and the app's version, and starting again from
zero."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from indijobhunter import __version__
from indijobhunter.api.data_reset import DatabaseBusyError
from indijobhunter.api.models import BUSY, CONFLICT, DEMO_REFUSAL
from indijobhunter.api.services import Parameters, Services, refuse_on_a_demo

router = APIRouter(tags=["user"])


class User(BaseModel):
    """The signed-in user, for the interface: their time zone, with the app's version the menu
    shows."""

    time_zone: str | None = Field(
        default=None,
        description="The user's time zone, an IANA name; None until it is saved, and the "
        "interface then saves the browser's (`PATCH /settings`).",
    )
    version: str = Field(
        description="The app's version, the API's own, written once in pyproject.toml.",
    )
    demo: bool = Field(
        default=False,
        description="A demo instance: open to anyone without signing in, on synthetic data written "
        "again every hour, with no model key. The interface says so and saves no "
        "browser's time zone, as every visitor shares the settings.",
    )


@router.get("/me", response_model=User)
def read_user(parameters: Parameters, services: Services) -> User:
    """The signed-in user's time zone, the app's version, and whether the instance is a demo; a
    refusal says the session ended."""
    settings = parameters.load_settings()
    return User(
        time_zone=settings.time_zone,
        version=__version__,
        demo=services.demo,
    )


@router.delete(
    "/data",
    status_code=204,
    responses=CONFLICT | BUSY | DEMO_REFUSAL,
    dependencies=[Depends(refuse_on_a_demo)],
)
def delete_all_data(services: Services) -> None:
    """Start again from zero: delete everything the app holds about the user, its profile and
    keywords, the settings but the time zone, the offers with their decisions, the runs and what
    they remember. The app's password and keys, in its environment,
    stay; the session too. Refused while a run goes (stop it first) and on a demo, whose data
    every visitor shares, and unavailable, nothing deleted, while another session of the database
    holds a table."""
    try:
        services.runs.delete_all_data_while_idle(services.delete_all_data)
    except DatabaseBusyError as exc:
        raise HTTPException(503, "the database is busy: nothing was deleted, try again") from exc
