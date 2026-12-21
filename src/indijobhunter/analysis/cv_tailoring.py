"""The CV tailored to one offer, written by the LLM from the profile against the offer's own text,
in one call, always in English: the content of a one-page CV (`CvContent`), which a fixed template
draws (`reporting/cv_document.py`), so the model chooses and rephrases while the code keeps the
form and the facts.

One caller, on the user's request only: the API's `POST /offers/{offer_id}/cv`, which keeps the
CV with the offer for the user to change (docs/api.md). A run never writes one. It reads what the
application draft reads (`analysis/application_draft.py`): the profile, the offer's text, its
facts and how the run judged it, all but the profile untrusted.

The model only picks and rewrites; the code decides what the CV states:
- each position keeps the profile's company and place, the model giving its role and dates in
  English and its highlights, most relevant first;
- a highlight whose figures neither the position's own description nor the user's note states
  is dropped, as a figure the model added would be one the user never claimed, and so is a
  sentence of the summary whose figures neither the profile nor the note states;
- a position the model gives no highlight to, or one past `MAX_CV_POSITIONS`, takes one line in
  "Earlier experience", so the page shows every position without listing them all in full;
- the skills are the profile's own, in the model's order.
The contact (email, phone, place, links) is never sent: the template adds it from the profile.
"""

import re
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, Field

from indijobhunter.analysis.application_draft import assessment_view, facts_view
from indijobhunter.analysis.extract import MAX_ANALYSED_TEXT_CHARS
from indijobhunter.analysis.prompting import as_yaml, build_messages
from indijobhunter.config.base import StrictModel
from indijobhunter.config.profile import (
    MAX_CERTIFICATIONS,
    MAX_COMPANY_CHARS,
    MAX_CV_LINE_CHARS,
    MAX_EDUCATION,
    MAX_EXPERIENCES,
    MAX_PLACE_CHARS,
    MAX_ROLE_CHARS,
    MAX_SKILL_CHARS,
    MAX_TITLE_CHARS,
    Experience,
    Profile,
)
from indijobhunter.domain.output import QualifiedOffer
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMClient

STEP = "cv_tailoring"
# What the user may tell the model for one CV: a few sentences.
MAX_CV_NOTE_CHARS = 500
# One page holds a short summary, a few positions in full and a line of skills: the caps keep what
# the model writes, or the user types, near what the page can take, the fitting doing the rest
# (`reporting/cv_document.py`).
MAX_CV_SUMMARY_CHARS = 700
MAX_CV_POSITIONS = 5
MAX_HIGHLIGHTS = 5
MAX_HIGHLIGHT_CHARS = 250
MAX_CV_SKILLS = 20
MAX_CV_LANGUAGES = 10
MAX_DATES_CHARS = 50
MAX_LANGUAGE_CHARS = 60
# A figure of a highlight: digits, as "40%", "3x", "1,200" or "2.5" write them.
FIGURE = re.compile(r"\d+")
# Where a summary's sentence ends.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")

Line = Annotated[str, Field(max_length=MAX_CV_LINE_CHARS)]


class CvPosition(StrictModel):
    """A position shown in full: its line, then its highlights."""

    role: str = Field(min_length=1, max_length=MAX_ROLE_CHARS)
    company: str = Field(default="", max_length=MAX_COMPANY_CHARS)
    location: str = Field(default="", max_length=MAX_PLACE_CHARS)
    dates: str = Field(default="", max_length=MAX_DATES_CHARS)
    highlights: list[Annotated[str, Field(min_length=1, max_length=MAX_HIGHLIGHT_CHARS)]] = Field(
        default_factory=list, max_length=MAX_HIGHLIGHTS
    )


class CvEarlierPosition(StrictModel):
    """A position condensed to one line, in "Earlier experience"."""

    role: str = Field(min_length=1, max_length=MAX_ROLE_CHARS)
    company: str = Field(default="", max_length=MAX_COMPANY_CHARS)
    dates: str = Field(default="", max_length=MAX_DATES_CHARS)


class CvContent(StrictModel):
    """What a tailored CV says, as the AI wrote it or the user last saved it; the name and the
    contact come from the profile when it is drawn."""

    headline: str = Field(default="", max_length=MAX_TITLE_CHARS)
    summary: str = Field(default="", max_length=MAX_CV_SUMMARY_CHARS)
    positions: list[CvPosition] = Field(default_factory=list, max_length=MAX_EXPERIENCES)
    earlier: list[CvEarlierPosition] = Field(default_factory=list, max_length=MAX_EXPERIENCES)
    skills: list[Annotated[str, Field(min_length=1, max_length=MAX_SKILL_CHARS)]] = Field(
        default_factory=list, max_length=MAX_CV_SKILLS
    )
    education: list[Line] = Field(default_factory=list, max_length=MAX_EDUCATION)
    certifications: list[Line] = Field(default_factory=list, max_length=MAX_CERTIFICATIONS)
    languages: list[Annotated[str, Field(min_length=1, max_length=MAX_LANGUAGE_CHARS)]] = Field(
        default_factory=list, max_length=MAX_CV_LANGUAGES
    )


# The model's answer. Its caps are the prompt's, not validation: the code cuts what runs over.


class TailoredPosition(BaseModel):
    """One position of the profile, as the CV shows it."""

    position: int = Field(description="The position's number in the <profile> list, from 1.")
    role: str = Field(description="The position's title, in English.")
    dates: str = Field(
        description='Its start and end in English, as "Apr 2023 – Present" or "2019 – 2021"; '
        "empty when the profile gives none."
    )
    highlights: list[str] = Field(
        description="What the person did in this position that serves this offer, most relevant "
        "first, at most five, each one line in English of at most 25 words; empty to show the "
        "position on one line only."
    )


class CvTailoringOutput(BaseModel):
    """A one-page CV for this offer, in English, drawn only from the profile."""

    headline: str = Field(
        description="The line under the name: the person's title, put the way this offer would "
        "name it, at most ten words."
    )
    summary: str = Field(
        description="Two or three sentences, at most 60 words, on what the person brings to this "
        "offer, in the first person without 'I'."
    )
    positions: list[TailoredPosition] = Field(
        description="Every position of the profile, in its order, each with its number."
    )
    skills: list[str] = Field(
        description="At most 15 of the profile's own skills, exactly as written there, those "
        "this offer asks for first."
    )
    education: list[str] = Field(
        description="Each line of the profile's education, in its order, in English."
    )
    certifications: list[str] = Field(
        description="Each line of the profile's certifications, in its order, in English."
    )
    languages: list[str] = Field(
        description='The profile\'s languages named in English, as "French" or "English".'
    )


@dataclass(frozen=True)
class WrittenCv:
    """The CV as the code kept it from the model's answer, and what the call cost."""

    content: CvContent
    cost: StepCost


def _dates_of(experience: Experience) -> str:
    return " – ".join(date for date in (experience.start, experience.end) if date)


def _profile_view(profile: Profile) -> dict[str, Any]:
    """What the CV may say of the person, each position numbered: the identity, its education and
    certifications, and what they look for. Never the contact, which the template adds."""
    identity = profile.identity
    return {
        "name": identity.name,
        "title": identity.title,
        "summary": identity.summary,
        "skills": identity.skills,
        "languages": identity.languages,
        "positions": [
            {"number": number, **experience.model_dump(exclude={"location"})}
            for number, experience in enumerate(identity.experiences, start=1)
        ],
        "education": profile.cv.education,
        "certifications": profile.cv.certifications,
        "looking_for": profile.looking_for,
    }


def _figures(text: str) -> set[str]:
    return set(FIGURE.findall(text))


def _cut(text: str, max_chars: int) -> str:
    return text.strip()[:max_chars].strip()


def _kept_highlights(highlights: list[str], source: str) -> list[str]:
    """The highlights whose every figure the source states, cut and capped."""
    stated = _figures(source)
    kept = [_cut(highlight, MAX_HIGHLIGHT_CHARS) for highlight in highlights]
    return [line for line in kept if line and _figures(line) <= stated][:MAX_HIGHLIGHTS]


def _kept_summary(summary: str, source: str) -> str:
    """The summary's sentences whose every figure the source states."""
    stated = _figures(source)
    sentences = SENTENCE_END.split(summary.strip())
    return _cut(" ".join(s for s in sentences if _figures(s) <= stated), MAX_CV_SUMMARY_CHARS)


def _lines_or_own(written: list[str], own: list[str]) -> list[str]:
    """The model's English lines when it gave one per line of the profile, else the profile's."""
    lines = [_cut(line, MAX_CV_LINE_CHARS) for line in written]
    return lines if len(lines) == len(own) and all(lines) else list(own)


def build_cv(output: CvTailoringOutput, profile: Profile, note: str) -> CvContent:
    """The CV the model's answer gives, every fact checked against the profile and the user's
    `note` (the module's docstring)."""
    identity = profile.identity
    tailored: dict[int, TailoredPosition] = {}
    for position in output.positions:
        if 1 <= position.position <= len(identity.experiences):
            tailored.setdefault(position.position - 1, position)

    positions: list[CvPosition] = []
    earlier: list[CvEarlierPosition] = []
    for index, experience in enumerate(identity.experiences):
        answer = tailored.get(index)
        role = _cut(answer.role, MAX_ROLE_CHARS) if answer else ""
        role = role or experience.role or "Position"
        dates = _cut(answer.dates, MAX_DATES_CHARS) if answer else ""
        dates = dates or _dates_of(experience)
        source = " ".join((experience.role, experience.description, note))
        highlights = _kept_highlights(answer.highlights, source) if answer else []
        if highlights and len(positions) < MAX_CV_POSITIONS:
            positions.append(
                CvPosition(
                    role=role,
                    company=experience.company,
                    location=experience.location,
                    dates=dates,
                    highlights=highlights,
                )
            )
        else:
            earlier.append(CvEarlierPosition(role=role, company=experience.company, dates=dates))

    own_skills = {skill.casefold(): skill for skill in identity.skills}
    asked = (skill.strip().casefold() for skill in output.skills)
    skills = list(dict.fromkeys(own_skills[skill] for skill in asked if skill in own_skills))
    everything_stated = " ".join(
        [identity.title, identity.summary, note]
        + [f"{e.role} {e.description}" for e in identity.experiences]
    )
    languages = [_cut(language, MAX_LANGUAGE_CHARS) for language in output.languages]
    return CvContent(
        headline=_cut(output.headline, MAX_TITLE_CHARS) or identity.title[:MAX_TITLE_CHARS],
        summary=_kept_summary(output.summary, everything_stated),
        positions=positions,
        earlier=earlier,
        skills=(skills or identity.skills)[:MAX_CV_SKILLS],
        education=_lines_or_own(output.education, profile.cv.education),
        certifications=_lines_or_own(output.certifications, profile.cv.certifications),
        languages=[language for language in languages if language][:MAX_CV_LANGUAGES],
    )


def tailor_cv(
    profile: Profile,
    offer: QualifiedOffer,
    note: str,
    llm: LLMClient,
    metadata: dict[str, Any],
) -> WrittenCv:
    """Ask the model for a CV tailored to `offer` from `profile`, following the user's `note` for
    this CV (empty: none)."""
    messages = build_messages(
        STEP,
        profile=as_yaml(_profile_view(profile)),
        title=offer.candidate.title or offer.title,
        # As far as the extraction and the score read it: the prompt's size stays bounded.
        text=offer.candidate.text[:MAX_ANALYSED_TEXT_CHARS],
        facts=as_yaml(facts_view(offer)),
        assessment=as_yaml(assessment_view(offer)),
        note=note.strip(),
    )
    result = llm.invoke_structured(STEP, CvTailoringOutput, messages, metadata)
    return WrittenCv(content=build_cv(result.parsed, profile, note.strip()), cost=result.cost)
