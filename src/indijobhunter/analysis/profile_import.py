"""A profile's identity read from LinkedIn's PDF export (the "import from LinkedIn" option).

LinkedIn's "Save to PDF" gives the profile as a document: its text is read in code (pypdf), then
one LLM call returns the identity's fields for the user to check before saving (the API's
`POST /identity/from-linkedin-pdf`).
Nothing is saved: neither the file nor its text. The file is the user's upload, so it is bounded
in size, pages and text, and its text is treated as untrusted data in the prompt, which tells the
model to leave contact details out; the user checks every field before saving. Beside the
identity come the onboarding's guesses for the user to check: the country of the profile's
location (`work_mode.residence_country`), and the missions the profile points to and those it
suggests avoiding (the profile's `looking_for` and `avoid`), one bullet point per line, and the
education and certifications a CV shows (the profile's `cv`), never its contact.
"""

import io
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from pypdf import PdfReader

from indijobhunter.analysis.prompting import build_messages
from indijobhunter.config.profile import (
    MAX_CERTIFICATIONS,
    MAX_COMPANY_CHARS,
    MAX_CV_LINE_CHARS,
    MAX_DATE_CHARS,
    MAX_EDUCATION,
    MAX_EXPERIENCE_CHARS,
    MAX_LANGUAGES,
    MAX_LOOKING_FOR_CHARS,
    MAX_NAME_CHARS,
    MAX_PLACE_CHARS,
    MAX_ROLE_CHARS,
    MAX_SKILL_CHARS,
    MAX_SUMMARY_CHARS,
    MAX_TITLE_CHARS,
    parse_country,
)
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMClient

STEP = "profile_import"
# LinkedIn's export of a full profile weighs about 100 kB over 2 to 5 pages.
MAX_PDF_BYTES = 2_000_000
MAX_PDF_PAGES = 10
MAX_PROFILE_CHARS = 20_000
MAX_SKILLS = 25
MAX_EXPERIENCES = 10


class UnreadablePdf(ValueError):
    """The file is not a PDF whose text can be read (an image, a protected or broken file)."""


class ImportedExperience(BaseModel):
    """One position as the profile's Experience section tells it."""

    role: str = Field(description="The position's title, as written.")
    company: str = Field(description="The company's name, as written; empty if not shown.")
    location: str = Field(description="The position's place, as written; empty if not shown.")
    start: str = Field(
        description='When it started, as written ("April 2023", "2019"); empty if not shown.'
    )
    end: str = Field(
        description="When it ended, as written, or the word the profile uses for a current "
        'position ("Present", "aujourd’hui"); empty if not shown.'
    )
    description: str = Field(
        description="The position's description as written, keeping its line breaks and its "
        'bullet points as lines starting with "- "; empty if there is none.'
    )


class ImportedIdentity(BaseModel):
    """The identity's fields as the profile tells them; any may be empty for the user to fill."""

    name: str = Field(description="The person's full name, as written.")
    title: str = Field(description="The headline under the name, as written.")
    summary: str = Field(
        description="The About section as written, in its language, keeping its paragraphs and "
        "bullet points."
    )
    skills: list[str] = Field(
        description="Skills, tools and methods: the listed top skills, then those the experiences "
        "name. Short terms, the most important first."
    )
    experiences: list[ImportedExperience] = Field(
        description="One entry per position, newest first."
    )
    languages: list[str] = Field(
        description="ISO 639-1 codes of the languages spoken at a professional level or natively."
    )


class LinkedinReading(ImportedIdentity):
    """The person's professional identity read from their profile, the country of its location,
    and a guess of the missions they would want and avoid."""

    residence_country: str | None = Field(
        default=None,
        description="ISO 3166-1 alpha-2 code of the country of the location under the headline, "
        "or null.",
    )
    wanted_missions: str = Field(
        default="",
        description='The missions the person would want, as 3 to 6 lines starting with "- ", '
        "written in English whatever the profile's language.",
    )
    missions_to_avoid: str = Field(
        default="",
        description="The missions the person would want to avoid, as 2 to 5 lines starting with "
        '"- ", written in English whatever the profile\'s language.',
    )
    education: list[str] = Field(
        default_factory=list,
        description="One line per degree or school of the Education section, newest first, as "
        'written: "Degree, School, years".',
    )
    certifications: list[str] = Field(
        default_factory=list,
        description="One line per certification listed, as written, with its issuer and year "
        "when shown.",
    )


@dataclass(frozen=True)
class ProfileFromLinkedin:
    """What the import proposes, cleaned: the identity, the country the profile is located in
    (None when it shows none), what the person would look for and avoid (bullet points, possibly
    empty), and the call's cost."""

    identity: ImportedIdentity
    residence_country: str | None
    looking_for: str
    avoid: str
    education: list[str]
    certifications: list[str]
    cost: StepCost


def read_pdf_text(data: bytes) -> str:
    """The text of the PDF's pages, whitespace collapsed, cut at `MAX_PROFILE_CHARS`; raises
    `UnreadablePdf` for a file that is not a PDF, too long, protected or without text."""
    if not data.startswith(b"%PDF-"):
        raise UnreadablePdf("the file is not a PDF")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnreadablePdf("the PDF is protected")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise UnreadablePdf(f"the PDF has more than {MAX_PDF_PAGES} pages")
        pages = [page.extract_text() or "" for page in reader.pages]
    except UnreadablePdf:
        raise
    except Exception as error:  # a broken file can fail anywhere in the parser
        raise UnreadablePdf("the PDF cannot be read") from error
    lines = (re.sub(r"[ \t]+", " ", line).strip() for page in pages for line in page.splitlines())
    text = "\n".join(line for line in lines if line)
    if not text:
        raise UnreadablePdf("the PDF holds no text (a scan?)")
    return text[:MAX_PROFILE_CHARS]


def _clean_terms(terms: list[str], limit: int, max_chars: int = MAX_SKILL_CHARS) -> list[str]:
    """Stripped and cut to `max_chars`, without empty items or case-insensitive duplicates,
    capped."""
    kept: list[str] = []
    seen: set[str] = set()
    for term in terms:
        term = term.strip()[:max_chars].strip()
        if term and term.casefold() not in seen:
            seen.add(term.casefold())
            kept.append(term)
    return kept[:limit]


def _clean_experiences(experiences: list[ImportedExperience]) -> list[ImportedExperience]:
    """Each field stripped and cut to what a saved profile accepts, a position with neither a role
    nor a description dropped (a saved profile refuses it), capped."""

    def cut(text: str, max_chars: int) -> str:
        return text.strip()[:max_chars].strip()

    kept = [
        ImportedExperience(
            role=cut(experience.role, MAX_ROLE_CHARS),
            company=cut(experience.company, MAX_COMPANY_CHARS),
            location=cut(experience.location, MAX_PLACE_CHARS),
            start=cut(experience.start, MAX_DATE_CHARS),
            end=cut(experience.end, MAX_DATE_CHARS),
            description=cut(experience.description, MAX_EXPERIENCE_CHARS),
        )
        for experience in experiences
    ]
    return [experience for experience in kept if experience.role or experience.description][
        :MAX_EXPERIENCES
    ]


def _country_or_none(place: str | None) -> str | None:
    try:
        return parse_country(place) if place else None
    except ValueError:
        return None  # a region or an unknown place: the user chooses


def _bullet_points(text: str) -> str:
    """One `- ` line per point, blank lines dropped, cut to what a saved profile accepts at a line
    boundary."""
    # One list marker taken off each line ("- ", "• ", "* ", "1. "), never Markdown's bold.
    marker = re.compile(r"^\s*(?:[-•*]|\d+[.)])(?:\s+|$)")
    texts = (marker.sub("", line, count=1).strip() for line in text.splitlines())
    points = ["- " + line for line in texts if line]
    kept: list[str] = []
    for point in points:
        if len("\n".join([*kept, point])) > MAX_LOOKING_FOR_CHARS:
            break
        kept.append(point)
    return "\n".join(kept)


def read_profile_from_linkedin_text(
    text: str, looking_for: str, llm: LLMClient, metadata: dict[str, Any]
) -> ProfileFromLinkedin:
    """Ask the model for what the profile's text tells, put to the service of what the user looks
    for (empty: nothing said), every field cleaned."""
    messages = build_messages(STEP, profile_text=text, looking_for=looking_for.strip())
    result = llm.invoke_structured(STEP, LinkedinReading, messages, metadata)
    reading = result.parsed
    identity = ImportedIdentity.model_validate(
        reading.model_dump(include=set(ImportedIdentity.model_fields))
    )
    languages = [code.lower() for code in identity.languages if re.fullmatch(r"[A-Za-z]{2}", code)]
    cleaned = identity.model_copy(
        update={
            # Cut to what a saved profile accepts, so the import can always be saved.
            "name": identity.name.strip()[:MAX_NAME_CHARS],
            "title": identity.title.strip()[:MAX_TITLE_CHARS],
            "summary": identity.summary.strip()[:MAX_SUMMARY_CHARS],
            "skills": _clean_terms(identity.skills, MAX_SKILLS),
            "experiences": _clean_experiences(identity.experiences),
            "languages": _clean_terms(languages, MAX_LANGUAGES),
        }
    )
    return ProfileFromLinkedin(
        identity=cleaned,
        residence_country=_country_or_none(reading.residence_country),
        looking_for=_bullet_points(reading.wanted_missions),
        avoid=_bullet_points(reading.missions_to_avoid),
        education=_clean_terms(reading.education, MAX_EDUCATION, MAX_CV_LINE_CHARS),
        certifications=_clean_terms(reading.certifications, MAX_CERTIFICATIONS, MAX_CV_LINE_CHARS),
        cost=result.cost,
    )
