"""User routes: the signed-in user's language of the interface and time zone, and starting again
from zero."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from indijobhunter import __version__
from indijobhunter.api.data_reset import DatabaseBusyError
from indijobhunter.api.models import BUSY, CONFLICT, DEMO_REFUSAL, INVALID
from indijobhunter.api.services import Parameters, Services, refuse_on_a_demo
from indijobhunter.config.base import Language

router = APIRouter(tags=["user"])


class User(BaseModel):
    """The signed-in user, for the interface: the language they chose and their time zone, with
    the app's version the menu shows."""

    language: Language | None = Field(
        default=None,
        description="The language of the interface the user chose; None until they choose, and "
        "the interface then saves the browser's.",
    )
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
        "again every hour, with no model key. The interface says so, keeps the language in each "
        "browser and saves no browser's time zone, as every visitor shares the settings.",
    )


class LanguageChoice(BaseModel):
    """The language of the interface; the texts the LLM writes stay in English."""

    language: Language


@router.get("/me", response_model=User)
def read_user(parameters: Parameters, services: Services) -> User:
    """The signed-in user's language of the interface and time zone, the app's version, and
    whether the instance is a demo; a refusal says the session ended."""
    settings = parameters.load_settings()
    return User(
        language=settings.language,
        time_zone=settings.time_zone,
        version=__version__,
        demo=services.demo,
    )


@router.put("/me/language", response_model=LanguageChoice, responses=INVALID)
def choose_language(body: LanguageChoice, parameters: Parameters) -> LanguageChoice:
    """Keep the language of the user's interface with the settings, so it follows them across
    devices; the texts the models write stay in English."""
    parameters.change_settings({"language": body.language})
    return body


@router.delete(
    "/data",
    status_code=204,
    responses=CONFLICT | BUSY | DEMO_REFUSAL,
    dependencies=[Depends(refuse_on_a_demo)],
)
def delete_all_data(services: Services) -> None:
    """Start again from zero: delete everything the app holds about the user, its profile and
    keywords, the settings but the interface's language and the time zone, the offers with their
    decisions, the runs and what they remember. The app's password and keys, in its environment,
    stay; the session too. Refused while a run goes (stop it first) and on a demo, whose data
    every visitor shares, and unavailable, nothing deleted, while another session of the database
    holds a table."""
    try:
        services.runs.delete_all_data_while_idle(services.delete_all_data)
    except DatabaseBusyError as exc:
        raise HTTPException(503, "the database is busy: nothing was deleted, try again") from exc
