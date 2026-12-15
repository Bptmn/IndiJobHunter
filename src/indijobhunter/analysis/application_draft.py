"""The draft of an application to one offer, written by the LLM from the profile against the
offer's own text, in one call: the message the user sends the client, in Markdown that the
interface's editor shows formatted (paragraphs, a little bold, a short list), and what the offer
asks that the profile does not state (the gaps), for the user to add themselves if it is true.

One caller, on the user's request only: the API's `POST /offers/{offer_id}/application-draft`,
which keeps the draft with the offer for the user to change (docs/api.md). A run never writes one.

The draft draws only on what the profile and the user's note state: the prompt forbids inventing
an experience, a figure or a skill, and lists instead what the offer asks that neither states. The
offer's text, its facts and the score's explanations (written by a model that read the offer) are
untrusted, kept in the human part of the prompt. The language is the offer's own, as the
extraction read it, decided here rather than by the model.
"""

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from indijobhunter.analysis.extract import MAX_ANALYSED_TEXT_CHARS
from indijobhunter.analysis.prompting import as_yaml, build_messages
from indijobhunter.config.profile import Profile
from indijobhunter.domain.output import QualifiedOffer
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMClient

STEP = "application_draft"
# The longest draft kept, generated or changed by the user: the prompt asks for 250 words at most,
# some 1,700 characters, so the cap leaves the user room to write more of their own.
MAX_DRAFT_CHARS = 5000
# What the user may tell the model for one draft: a few sentences, not a draft of their own.
MAX_DRAFT_NOTE_CHARS = 500
# The gaps kept, each one short sentence: a longer list would read as a second letter.
MAX_DRAFT_GAPS = 5
MAX_GAP_CHARS = 300
# Each criterion's explanation, as the score wrote it: a sentence; the cap bounds what a long one
# adds to the prompt.
MAX_EXPLANATION_CHARS = 400
# An ISO 639-1 code, the shape the extraction is asked for.
LANGUAGE_CODE = re.compile(r"[a-z]{2}")


class ApplicationDraftOutput(BaseModel):
    """The draft of one application, and what the offer asks that the person does not state."""

    draft: str = Field(
        max_length=MAX_DRAFT_CHARS,
        description="The message to the client in Markdown, about 120 to 200 words, in short "
        "paragraphs with at most a little bold and one short bulleted list, signed with the "
        "person's name, in the language the user message gives.",
    )
    gaps: list[str] = Field(
        description="What the offer asks for that neither the profile nor the note states, at "
        'most five, each one short sentence in English addressing the person as "you"; empty '
        "when there is none."
    )


@dataclass(frozen=True)
class WrittenDraft:
    """The draft as the model wrote it, its gaps cleaned, and what the call cost."""

    text: str
    gaps: list[str]
    cost: StepCost


def clean_gaps(raw: list[str]) -> list[str]:
    """Strip, drop empty and over-long items, dedupe case-insensitively, then cap the list."""
    kept: list[str] = []
    seen: set[str] = set()
    for item in raw:
        gap = item.strip()
        if not gap or len(gap) > MAX_GAP_CHARS or gap.casefold() in seen:
            continue
        seen.add(gap.casefold())
        kept.append(gap)
    return kept[:MAX_DRAFT_GAPS]


def _profile_view(profile: Profile) -> dict[str, Any]:
    """What the draft may say of the person: their identity (the name signs it) and what they look
    for. Not what they avoid, which has no place in a message to a client, nor the eliminatory
    criteria: a rate or a work mode in the first message is theirs to bring up."""
    data = profile.model_dump(mode="json")
    return {"identity": data["identity"], "looking_for": data["looking_for"]}


def _facts_view(offer: QualifiedOffer) -> dict[str, Any]:
    """The facts read from the offer that tell the client's need: who, where, how long, with
    what. Not its pay, which the draft never states."""
    extracted = offer.extracted
    facts = offer.candidate.facts
    return {
        "client": (extracted.client if extracted else None) or facts.company,
        "location": (extracted.location_text if extracted else None) or facts.locality,
        "work_mode": extracted.work_mode.remote_policy.value if extracted else None,
        "duration": extracted.duration_text if extracted else None,
        "stack": extracted.stack if extracted else facts.skills,
    }


def _assessment_view(offer: QualifiedOffer) -> dict[str, Any]:
    """How the offer fits the person, as the run's relevance and score told it."""
    score = offer.score
    return {
        "relevance": offer.relevance.reason if offer.relevance else None,
        "fit": score.justification if score else None,
        "criteria": [criterion.explanation[:MAX_EXPLANATION_CHARS] for criterion in score.criteria]
        if score
        else [],
    }


def _language_of(offer: QualifiedOffer) -> str:
    """The language to write in: the offer's own, as the extraction read it."""
    code = offer.extracted.language if offer.extracted else None
    # The code comes from the offer's text through the extraction, and this line stands outside the
    # tags of untrusted data: only a code's shape reaches it.
    if code and LANGUAGE_CODE.fullmatch(code):
        return f'the language whose ISO 639-1 code is "{code}"'
    return "the language the offer is written in"


def write_application_draft(
    profile: Profile,
    offer: QualifiedOffer,
    note: str,
    llm: LLMClient,
    metadata: dict[str, Any],
) -> WrittenDraft:
    """Ask the model for the draft of an application to `offer` from `profile`, following the
    user's `note` for this draft (empty: none)."""
    messages = build_messages(
        STEP,
        profile=as_yaml(_profile_view(profile)),
        title=offer.candidate.title or offer.title,
        # As far as the extraction and the score read it: the prompt's size stays bounded.
        text=offer.candidate.text[:MAX_ANALYSED_TEXT_CHARS],
        facts=as_yaml(_facts_view(offer)),
        assessment=as_yaml(_assessment_view(offer)),
        note=note.strip(),
        language=_language_of(offer),
    )
    result = llm.invoke_structured(STEP, ApplicationDraftOutput, messages, metadata)
    output = result.parsed
    return WrittenDraft(text=output.draft.strip(), gaps=clean_gaps(output.gaps), cost=result.cost)
