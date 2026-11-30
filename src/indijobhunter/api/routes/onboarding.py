"""Onboarding route: the user starts from a profile of their own.

It saves the one profile, without keywords, then the interface takes the user through the rest
(the search criteria, the keywords the AI proposes, the sources); the settings stay as they are
(by default, no daily run and every source on). Once the profile exists it answers `409`: it
never overwrites it.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from indijobhunter.api.models import INVALID, ErrorResponse, Responses
from indijobhunter.api.services import Parameters
from indijobhunter.config.own_profile import own_profile
from indijobhunter.config.parameter_store import ParameterStore
from indijobhunter.config.profile import Identity

router = APIRouter(tags=["onboarding"])

HAS_A_PROFILE: Responses = {
    409: {"model": ErrorResponse, "description": "The profile exists already."}
}


class OwnProfileStart(BaseModel):
    """Who the user is, where the offers are searched and where the user lives, and what they look
    for and avoid when the LinkedIn import guessed it: the rest of a profile of one's own comes
    from the defaults, then from the Search criteria page."""

    identity: Identity = Field(description="Name, title, summary, skills, languages...")
    countries: list[str] = Field(
        description='Codes of the countries where the offers are searched ("FR"; "150" Europe, '
        '"001" all).'
    )
    residence_country: str = Field(description='Code of the country the user lives in ("FR").')
    looking_for: str = Field(
        default="", description="What the user looks for, as imported; empty: asked next."
    )
    avoid: str = Field(default="", description="What the user avoids, as imported; may be empty.")


def _refuse_a_second_profile(parameters: ParameterStore) -> None:
    if parameters.has_profile():
        raise HTTPException(409, "the profile exists already")


@router.post("/onboarding/own-profile", status_code=204, responses=INVALID | HAS_A_PROFILE)
def start_from_an_own_profile(body: OwnProfileStart, parameters: Parameters) -> None:
    """Save a profile from the user's identity, the countries searched, the country they live in
    and what they look for and avoid, on the defaults, without keywords (a later step proposes
    them)."""
    _refuse_a_second_profile(parameters)
    profile = own_profile(
        body.identity, body.countries, body.residence_country, body.looking_for, body.avoid
    )
    parameters.save_profile(profile)
