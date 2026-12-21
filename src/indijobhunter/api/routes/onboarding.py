"""Onboarding routes: the user starts from a profile of their own, and the step they are on.

The first saves the one profile, without keywords, then the interface takes the user through the
rest (the search criteria, the keywords the AI proposes, the sources, the first run); the settings
stay as they are (by default, no daily run and every source on). Once the profile exists it
answers `409`: it never overwrites it. The step the user is on is kept with the profile until the
onboarding ends, so a reload or another page brings them back to it.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from indijobhunter.api.models import DEMO_REFUSAL, INVALID, NOT_FOUND, ErrorResponse, Responses
from indijobhunter.api.services import Parameters, refuse_on_a_demo
from indijobhunter.config.onboarding import STEP_AFTER_THE_PROFILE, OnboardingStep
from indijobhunter.config.own_profile import own_profile
from indijobhunter.config.parameter_store import ParameterStore
from indijobhunter.config.profile import CvDetails, Identity

router = APIRouter(tags=["onboarding"])

HAS_A_PROFILE: Responses = {
    409: {"model": ErrorResponse, "description": "The profile exists already."}
}


class Onboarding(BaseModel):
    """Where the onboarding stands."""

    step: OnboardingStep | None = Field(
        description="The step the user is on: `profile` (step 1, also before the profile "
        "exists), `criteria`, `keywords`, `sources`, `first_run` (step 5); null once it ended."
    )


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
    cv: CvDetails = Field(
        default_factory=CvDetails,
        description="What a CV shows beyond the identity: the education and certifications the "
        "import read.",
    )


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
        body.identity, body.countries, body.residence_country, body.looking_for, body.avoid, body.cv
    )
    parameters.save_profile(profile, onboarding_step=STEP_AFTER_THE_PROFILE)


@router.get("/onboarding", response_model=Onboarding, responses=INVALID)
def read_onboarding(parameters: Parameters) -> Onboarding:
    """The step the user is on: `profile` until the profile exists, then the step the interface
    last kept, null once the onboarding ended (a profile saved before steps were kept included)."""
    if not parameters.has_profile():
        return Onboarding(step="profile")
    return Onboarding(step=parameters.load_onboarding_step())


@router.put(
    "/onboarding",
    response_model=Onboarding,
    responses=NOT_FOUND | INVALID | DEMO_REFUSAL,
    dependencies=[Depends(refuse_on_a_demo)],
)
def change_onboarding_step(body: Onboarding, parameters: Parameters) -> Onboarding:
    """Keep the step the user is on (`404` before the profile exists, whose first step the
    interface keeps itself); null ends the onboarding and forgets the keywords the AI proposed
    for it. Refused on a demo, whose visitors share the profile and never go through it."""
    parameters.save_onboarding_step(body.step)
    if body.step is None:
        parameters.save_keywords_proposal(None)
    return body
