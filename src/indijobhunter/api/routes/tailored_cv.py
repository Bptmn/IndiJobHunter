"""Tailored CV routes: the CV of one offer, written by the AI from the profile on the user's
request, changed by them, and drawn as a PDF to send or an image of its page to preview.

The CV is kept with its offer (`app.offers`), always as it holds one page: each write fits it
(`reporting/cv_document.py`) and answers what was left out for it. The name and the contact come
from the profile when the CV is drawn, so a change to them shows on every CV.
"""

import re
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from indijobhunter.analysis.cv_tailoring import MAX_CV_NOTE_CHARS, CvContent, tailor_cv
from indijobhunter.api.models import INVALID, LLM_FAILED, NOT_FOUND, Responses
from indijobhunter.api.routes.inbox import InboxStore
from indijobhunter.api.services import Parameters, Services
from indijobhunter.config.profile import Profile
from indijobhunter.reporting.cv_document import FittedCv, draw_pdf, draw_preview, fit_cv
from indijobhunter.reporting.inbox import PostgresInbox, TailoredCv

router = APIRouter(tags=["tailored CV"])

PDF: Responses = {200: {"content": {"application/pdf": {}}, "description": "The CV as a PDF."}}
PNG: Responses = {200: {"content": {"image/png": {}}, "description": "The CV's page."}}
# What a file's name keeps of the user's name: letters, digits, spaces and hyphens.
UNSAFE_IN_A_FILE_NAME = re.compile(r"[^\w -]+")


class TailoredCvRequest(BaseModel):
    """What the user tells the AI for one CV."""

    note: str = Field(
        default="",
        max_length=MAX_CV_NOTE_CHARS,
        description="The user's own words for this CV (a position or a skill to put forward, a "
        "detail to add), kept nowhere; empty: none.",
    )


class TailoredCvChange(BaseModel):
    """The CV as the user changed it."""

    content: CvContent | None = Field(description="The CV's content; null: the CV is forgotten.")


class SavedCv(BaseModel):
    """The CV as kept, on one page, and what was left out of what was written for it to hold."""

    cv: TailoredCv
    left_out: list[str] = Field(
        description="The highlights taken out, and the positions put on one line, for the CV to "
        "hold one page; empty when it held as written."
    )


def _save(inbox: PostgresInbox, offer_id: str, content: CvContent, profile: Profile) -> SavedCv:
    fitted = fit_cv(content, profile)
    saved = inbox.save_tailored_cv(offer_id, fitted.content)
    if saved is None:  # the offer was deleted meanwhile
        raise HTTPException(404, f"no offer {offer_id}")
    return SavedCv(cv=saved, left_out=fitted.left_out)


def _fitted(inbox: PostgresInbox, offer_id: str, profile: Profile) -> FittedCv:
    """The offer's CV fitted to one page again: the profile's contact may have grown since."""
    saved = inbox.read_tailored_cv(offer_id)
    if saved is None:
        raise HTTPException(404, f"no CV for offer {offer_id}")
    return fit_cv(saved.content, profile)


@router.post(
    "/offers/{offer_id}/cv",
    response_model=SavedCv,
    responses=NOT_FOUND | INVALID | LLM_FAILED,
)
def write_cv(
    offer_id: str,
    body: TailoredCvRequest,
    inbox: InboxStore,
    parameters: Parameters,
    services: Services,
) -> SavedCv:
    """Ask the AI for a CV tailored to the offer, in English, from the profile against the
    offer's text, following the user's note (one call), and keep it with the offer, on one page,
    in place of the one it had. The note is kept nowhere; the contact is never sent."""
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
    written = tailor_cv(profile, detail.offer, body.note, llm, {"command": "api:cv_tailoring"})
    return _save(inbox, offer_id, written.content, profile)


@router.put(
    "/offers/{offer_id}/cv",
    response_model=SavedCv | None,
    responses=NOT_FOUND | INVALID,
)
def change_cv(
    offer_id: str, body: TailoredCvChange, inbox: InboxStore, parameters: Parameters
) -> SavedCv | None:
    """Keep the CV as the user changed it, on one page; a null content forgets it and answers
    null."""
    if body.content is None:
        if not inbox.delete_tailored_cv(offer_id):
            raise HTTPException(404, f"no offer {offer_id}")
        return None
    return _save(inbox, offer_id, body.content, parameters.load_profile())


@router.get("/offers/{offer_id}/cv.pdf", response_class=Response, responses=PDF | NOT_FOUND)
def download_cv(offer_id: str, inbox: InboxStore, parameters: Parameters) -> Response:
    """The offer's CV as a PDF, named after the user."""
    profile = parameters.load_profile()
    pdf = draw_pdf(_fitted(inbox, offer_id, profile), profile)
    name = UNSAFE_IN_A_FILE_NAME.sub("", profile.identity.name).strip() or "CV"
    file_name = f"{name} CV.pdf"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/offers/{offer_id}/cv.png", response_class=Response, responses=PNG | NOT_FOUND)
def preview_cv(offer_id: str, inbox: InboxStore, parameters: Parameters) -> Response:
    """The offer's CV page as an image, for the interface to preview it."""
    profile = parameters.load_profile()
    image = draw_preview(_fitted(inbox, offer_id, profile), profile)
    return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})
