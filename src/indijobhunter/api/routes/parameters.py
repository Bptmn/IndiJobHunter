"""Parameters routes: the profile, its search keywords (and the AI proposal), the identity read
from a LinkedIn PDF, the settings.

Bodies are validated with the core's models, and every problem comes back with its field, as
`indijobhunter validate` reports it (api/app.py). Nothing here reads the environment: no secret is
returned, and the settings name the sources and their options, never a key.
"""

import base64
import binascii
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, Field

from indijobhunter.analysis.profile_import import (
    MAX_PDF_BYTES,
    ImportedIdentity,
    UnreadablePdf,
    read_pdf_text,
    read_profile_from_linkedin_text,
)
from indijobhunter.analysis.search_keywords import generate_search_keywords
from indijobhunter.api.models import (
    DEMO_REFUSAL,
    INVALID,
    LLM_FAILED,
    NOT_FOUND,
    ErrorResponse,
    Responses,
)
from indijobhunter.api.services import (
    SETTINGS_SOURCE,
    Parameters,
    Services,
    refuse_the_daily_run_on_a_demo,
)
from indijobhunter.config.keywords import KeywordsProposal, SearchKeywordsList
from indijobhunter.config.loader import validate_config_data
from indijobhunter.config.profile import MAX_LOOKING_FOR_CHARS, Profile
from indijobhunter.config.settings import Settings
from indijobhunter.domain.results import StepCost
from indijobhunter.runner import check_source_and_sink_options

router = APIRouter(tags=["parameters"])

UNREADABLE_PDF: Responses = {
    400: {"model": ErrorResponse, "description": "The PDF's text cannot be read."},
    413: {"model": ErrorResponse, "description": "The file is too large."},
}


class SearchKeywords(BaseModel):
    """The profile's search keywords, each searched on every source that searches by keyword."""

    keywords: list[str]


class LinkedinImport(BaseModel):
    """A LinkedIn PDF export to read, and what the user looks for, which the reading serves."""

    pdf_base64: str = Field(description="The PDF file, base64-encoded (2 MB at most).")
    looking_for: str = Field(
        default="",
        max_length=MAX_LOOKING_FOR_CHARS,
        description="What the user looks for and avoids, in their own words; empty: not said.",
    )


class ImportedProfile(BaseModel):
    """The identity a LinkedIn PDF tells, the country it is located in, and a guess of the missions
    the user would want and avoid, not saved: the user checks them, then saves them."""

    identity: ImportedIdentity
    residence_country: str | None = Field(
        description='Code of the country the profile is located in ("FR"), null when it shows '
        "none or a region."
    )
    looking_for: str = Field(
        description='The missions the profile points to, one "- " line each; empty: no guess.'
    )
    avoid: str = Field(
        description='The missions the profile suggests avoiding, one "- " line each; empty: no '
        "guess."
    )
    education: list[str] = Field(description="The education it lists, one line each.")
    certifications: list[str] = Field(description="The certifications it lists, one line each.")
    cost: StepCost


# A body checked in the route: a partial change of the settings, or a profile (below).
JsonObject = Annotated[dict[str, Any], Body()]


@router.get("/profile", response_model=Profile, responses=NOT_FOUND | INVALID)
def read_profile(parameters: Parameters) -> Profile:
    """The profile; `404` before the onboarding saved it."""
    return parameters.load_profile()


@router.put("/profile", response_model=Profile, responses=INVALID)
def replace_profile(body: JsonObject, parameters: Parameters) -> Profile:
    """Create or replace the profile; the body has the shape `GET /profile` returns."""
    # Validated here rather than declared as `Profile`, which would split the schema the interface
    # types itself from into `Profile-Input` and `Profile-Output`.
    profile = validate_config_data(Path("profile"), Profile, body)
    parameters.save_profile(profile)
    return profile


@router.get("/profile/keywords", response_model=SearchKeywords, responses=NOT_FOUND | INVALID)
def read_search_keywords(parameters: Parameters) -> SearchKeywords:
    """The profile's search keywords; `404` before any is saved."""
    keywords = parameters.load_search_keywords()
    if keywords is None:
        raise HTTPException(404, "the profile has no search keywords yet")
    return SearchKeywords(keywords=keywords)


@router.put("/profile/keywords", response_model=SearchKeywords, responses=NOT_FOUND | INVALID)
def replace_search_keywords(body: SearchKeywordsList, parameters: Parameters) -> SearchKeywords:
    """Save the keywords (`{"keywords": [...]}`): distinct, non-blank, 40 characters at most,
    10 at most (`MAX_KEYWORDS`)."""
    parameters.save_search_keywords(body.keywords)
    return SearchKeywords(keywords=body.keywords)


@router.post(
    "/profile/keywords/generate",
    response_model=KeywordsProposal,
    responses=NOT_FOUND | INVALID | LLM_FAILED,
)
def propose_search_keywords(parameters: Parameters, services: Services) -> KeywordsProposal:
    """Ask the LLM for keywords and title words from the profile (one call); neither the keywords
    nor the title words are saved. During the onboarding, the proposal is kept with the profile, in
    place of the last one, until the onboarding ends (`GET /profile/keywords/proposal`)."""
    profile = parameters.load_profile()
    llm = services.build_llm(parameters.load_settings())
    # A failed call answers `502` (api/app.py).
    generated = generate_search_keywords(profile, llm, {"command": "api:keywords"})
    if not generated.keywords:
        raise HTTPException(
            502, f"no usable keyword was generated (cost ${generated.cost.cost_usd or 0.0:.4f})"
        )
    proposal = KeywordsProposal(
        keywords=generated.keywords,
        title_exclusions=generated.title_exclusions,
        looking_for=profile.looking_for,
        avoid=profile.avoid,
    )
    # Read once the call answered: a proposal that lands after the onboarding ended is not kept.
    if parameters.load_onboarding_step() is not None:
        parameters.save_keywords_proposal(proposal)
    return proposal


@router.get(
    "/profile/keywords/proposal",
    response_model=KeywordsProposal | None,
    responses=NOT_FOUND | INVALID,
)
def read_keywords_proposal(parameters: Parameters) -> KeywordsProposal | None:
    """The keywords and title words the AI last proposed during the onboarding, as
    `POST /profile/keywords/generate` answered them; null when none is kept."""
    return parameters.load_keywords_proposal()


TOO_LARGE = f"the file is larger than {MAX_PDF_BYTES // 1_000_000} MB"
# Base64 makes the file a third larger; the text and the JSON add a few kilobytes. A larger body is
# refused with `413` as its bytes arrive, before it is held whole.
MAX_IMPORT_BODY_BYTES = MAX_PDF_BYTES * 4 // 3 + 4 * MAX_LOOKING_FOR_CHARS + 1_000


@router.post(
    "/identity/from-linkedin-pdf",
    response_model=ImportedProfile,
    responses=UNREADABLE_PDF | INVALID | LLM_FAILED,
    max_body_size=MAX_IMPORT_BODY_BYTES,
)
def import_identity_from_linkedin_pdf(
    body: LinkedinImport, parameters: Parameters, services: Services
) -> ImportedProfile:
    """Read the identity a LinkedIn PDF export tells (the file's text, then one LLM call), put to
    the service of what the user looks for, with the country it is located in and a guess of the
    missions the user would want and avoid, for the user to check. Neither the file, the text nor
    what is read is saved."""
    try:
        pdf = base64.b64decode(body.pdf_base64, validate=True)
    except binascii.Error as error:
        raise HTTPException(400, "pdf_base64 is not base64") from error
    if len(pdf) > MAX_PDF_BYTES:
        raise HTTPException(413, TOO_LARGE)
    # The models' key is checked before the file is parsed: without it (a demo instance), an
    # untrusted PDF costs the server nothing.
    llm = services.build_llm(parameters.load_settings())
    try:
        text = read_pdf_text(pdf)
    except UnreadablePdf as error:
        raise HTTPException(400, str(error)) from error
    # A failed call answers `502` (api/app.py).
    read = read_profile_from_linkedin_text(text, body.looking_for, llm, {"command": "api:import"})
    return ImportedProfile(
        identity=read.identity,
        residence_country=read.residence_country,
        looking_for=read.looking_for,
        avoid=read.avoid,
        education=read.education,
        certifications=read.certifications,
        cost=read.cost,
    )


@router.get("/settings", response_model=Settings, responses=INVALID)
def read_settings(parameters: Parameters) -> Settings:
    """The settings that apply: the defaults of the code with what the user changed."""
    return parameters.load_settings()


@router.patch("/settings", response_model=Settings, responses=INVALID | DEMO_REFUSAL)
def change_settings(body: JsonObject, parameters: Parameters, services: Services) -> Settings:
    """Change the settings the body names, laid over those in force as the user's changes are over
    the defaults of the code: a mapping changes key by key, any other value is replaced whole (a
    list too). A value equal to its default is no longer stored, so it follows the code again. The
    result is checked as a run would check its sources before anything is kept; where the runs'
    memory and results go is the CLI's alone (the API's runs keep them in its database), refused
    by the parameters, as is the daily run's first day, `daily_run_due_from`, which the code draws
    when the daily run is switched on or moved. On a demo, refused while it would leave the daily
    run on: a demo has no model key to run with, and every visitor shares its settings."""

    def check_before_keeping(settings: Settings) -> None:
        refuse_the_daily_run_on_a_demo(services, settings)
        check_source_and_sink_options(SETTINGS_SOURCE, settings)

    return parameters.change_settings(body, check=check_before_keeping)
