"""The profile: who the user is, what they look for and avoid, the offers they exclude."""

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator

from indijobhunter.config.base import StrictModel
from indijobhunter.config.loader import load_yaml_model
from indijobhunter.domain.cities import city_by_id
from indijobhunter.domain.items import (
    HIGHEST_UTC_OFFSET,
    LOWEST_UTC_OFFSET,
    ContractType,
    MissionDuration,
    RemotePolicy,
)
from indijobhunter.domain.places import COUNTRY_NAMES, place_code

# What the user writes about what they look for: a few sentences, not a cover letter.
MAX_LOOKING_FOR_CHARS = 2000
# The identity goes into the relevance and score prompts of every offer of a run: its size is
# capped, so a run cannot cost many times a normal one (docs/security.md). Generous next to a real
# LinkedIn profile.
MAX_NAME_CHARS = 100
MAX_TITLE_CHARS = 150
MAX_SUMMARY_CHARS = 3000
MAX_SKILLS = 60
MAX_SKILL_CHARS = 100
MAX_EXPERIENCES = 20
# An experience's description: what it did, in the user's words, as a LinkedIn position's
# description runs (a tailored CV's highlights come from it alone). Every run's prompts read it,
# so it stays a few paragraphs.
MAX_EXPERIENCE_CHARS = 1500
MAX_ROLE_CHARS = 150
MAX_COMPANY_CHARS = 150
MAX_PLACE_CHARS = 100
# A date as the user writes it on a CV: "2023", "Apr 2023", "Present".
MAX_DATE_CHARS = 20
# What a CV shows beyond the identity (`CvDetails`): a few lines each, never read by a run.
MAX_EMAIL_CHARS = 200
MAX_PHONE_CHARS = 50
MAX_LINKS = 5
MAX_LINK_CHARS = 200
MAX_EDUCATION = 6
MAX_CERTIFICATIONS = 10
MAX_CV_LINE_CHARS = 200
MAX_LANGUAGES = 10
# Places (countries or regions) where one can work: a few, as LinkedIn runs one search per place
# and keyword (Himalayas per country and keyword), which makes most of a run's cost
# (docs/models-and-costs.md, "Costs").
MAX_COUNTRIES = 5
# The farthest a home area reaches, in km: enough for a weekly train ride (Lyon is 390 km from
# Paris), which a hybrid mission with a day on site a week may take.
MAX_RADIUS_KM = 500
# Title words go into the keyword generation's prompt: capped like the identity.
MAX_TITLE_EXCLUSIONS = 50
MAX_TITLE_EXCLUSION_CHARS = 60


def parse_language_codes(languages: Iterable[str]) -> list[str]:
    """Two-letter language codes, each once: "FR" and "fr-FR" are read as "fr"; a name such as
    "French" raises `ValueError`, since it would set every offer aside at the language filter,
    silently."""
    codes: list[str] = []
    for language in languages:
        code = language.strip().lower().replace("_", "-").split("-")[0]
        if not (len(code) == 2 and code.isascii() and code.isalpha()):
            raise ValueError(f"{language!r} is not a two-letter language code")
        if code not in codes:
            codes.append(code)
    return codes


def parse_country_codes(places: Iterable[object]) -> list[str]:
    """The codes of countries or regions (`domain/places.py`), each once: "FR" or "France" is
    "FR", "Europe" is "150"; an unknown place raises `ValueError`."""
    codes = []
    for place in places:
        code = place_code(place) if isinstance(place, str) else None
        if code is None:
            raise ValueError(f"unknown country or region: {place!r}")
        codes.append(code)
    return list(dict.fromkeys(codes))


def parse_country(place: str) -> str:
    """The code of one country, never a region: "France" or "fr" is "FR"; "Europe" or an unknown
    place raises `ValueError`."""
    code = place_code(place)
    if code not in COUNTRY_NAMES:
        raise ValueError(f"not a country: {place!r}")
    return code


class Experience(StrictModel):
    """One position, newest first in the identity: what the prompts read of it and what a CV
    shows. Every field but one may be empty: a role or a description, at least."""

    role: str = Field(default="", max_length=MAX_ROLE_CHARS)
    company: str = Field(default="", max_length=MAX_COMPANY_CHARS)
    location: str = Field(default="", max_length=MAX_PLACE_CHARS)
    start: str = Field(default="", max_length=MAX_DATE_CHARS)
    end: str = Field(default="", max_length=MAX_DATE_CHARS)
    description: str = Field(default="", max_length=MAX_EXPERIENCE_CHARS)

    @field_validator("role", "company", "location", "start", "end", "description")
    @classmethod
    def _text_stripped(cls, text: str) -> str:
        return text.strip()

    @model_validator(mode="after")
    def _role_or_description(self) -> "Experience":
        if not (self.role or self.description):
            raise ValueError("an experience needs a role or a description")
        return self


class CvDetails(StrictModel):
    """What a CV shows beyond the identity. Never read by a run, so a change here leaves memory's
    verdicts as they were (`Profile.fingerprint`): the contact (email, phone, place, links) is
    added to a CV when it is drawn and never reaches a model but for the links, which the
    application draft reads to show where an offer asks for examples of work; education and
    certifications are read only by the step that tailors a CV to an offer, which writes them in
    English."""

    email: str = Field(default="", max_length=MAX_EMAIL_CHARS)
    phone: str = Field(default="", max_length=MAX_PHONE_CHARS)
    location: str = Field(default="", max_length=MAX_PLACE_CHARS)
    links: list[Annotated[str, Field(max_length=MAX_LINK_CHARS)]] = Field(
        default_factory=list, max_length=MAX_LINKS
    )
    education: list[Annotated[str, Field(max_length=MAX_CV_LINE_CHARS)]] = Field(
        default_factory=list, max_length=MAX_EDUCATION
    )
    certifications: list[Annotated[str, Field(max_length=MAX_CV_LINE_CHARS)]] = Field(
        default_factory=list, max_length=MAX_CERTIFICATIONS
    )

    @field_validator("email", "phone", "location")
    @classmethod
    def _text_stripped(cls, text: str) -> str:
        return text.strip()

    @field_validator("links", "education", "certifications")
    @classmethod
    def _lines_kept(cls, lines: list[str]) -> list[str]:
        return [line.strip() for line in lines if line.strip()]


class Identity(StrictModel):
    """Who the user is: what the prompts show of them."""

    name: str = Field(max_length=MAX_NAME_CHARS)
    title: str = Field(max_length=MAX_TITLE_CHARS)
    summary: str = Field(max_length=MAX_SUMMARY_CHARS)
    skills: list[Annotated[str, Field(max_length=MAX_SKILL_CHARS)]] = Field(
        min_length=1, max_length=MAX_SKILLS
    )
    experiences: list[Experience] = Field(default_factory=list, max_length=MAX_EXPERIENCES)
    # ISO 639-1 codes of the languages the user works in: an offer written in another one is
    # excluded, in code.
    languages: list[str] = Field(min_length=1, max_length=MAX_LANGUAGES)

    @field_validator("languages")
    @classmethod
    def _language_codes(cls, languages: list[str]) -> list[str]:
        return parse_language_codes(languages)


class TimeZoneRange(StrictModel):
    """The time zones whose working hours the user can work in, as UTC offsets in hours: from
    UTC-1 to UTC+3 for someone in Paris who can also work UK or Gulf hours."""

    from_utc_offset: int = Field(ge=LOWEST_UTC_OFFSET, le=HIGHEST_UTC_OFFSET)
    to_utc_offset: int = Field(ge=LOWEST_UTC_OFFSET, le=HIGHEST_UTC_OFFSET)

    @model_validator(mode="after")
    def _from_before_to(self) -> "TimeZoneRange":
        if self.from_utc_offset > self.to_utc_offset:
            raise ValueError("from_utc_offset must not be after to_utc_offset")
        return self


class HomeArea(StrictModel):
    """Where the user can go for hybrid or onsite work: a city and how far around it."""

    # GeoNames' id of the city (`domain/cities.py`), which the interface's city search finds from
    # its name: the city one lives in, or the nearest of 15,000 people or more. An id the table
    # does not hold is refused at a run's start (`check_profile_for_a_run`), never on reading the
    # profile: a rebuilt table that lost the city must not make the whole profile unreadable.
    city_id: int
    radius_km: int = Field(ge=1, le=MAX_RADIUS_KM)


class WorkModePolicy(StrictModel):
    """Where the user works: the work modes they accept, the countries where the offers are
    searched, the country they live in and, for hybrid or onsite work, the area around their home.
    An offer in another mode, hybrid or on site outside that area, or remote but reserved to
    residents of countries other than theirs, is excluded, in code.

    The countries, the country one lives in and the time zones serve remote work: a profile that
    refuses full remote is searched in its home city's country (and around the city where a source
    takes a radius: LinkedIn) and judged by its area alone (`countries_searched`,
    `time_zones_checked`)."""

    accepted: list[RemotePolicy] = Field(min_length=1)
    # Codes of the countries where the offers are searched (`domain/places.py`): "FR", or a
    # region for all its countries, Europe ("150") or the world ("001"). Names are read too
    # ("France"). The sources search these places, and an offer that does not say it is remote,
    # located in another country, is excluded; a hybrid or onsite one is judged by `home_area`.
    countries: list[str] = Field(min_length=1, max_length=MAX_COUNTRIES)
    # Code of the country the user lives in ("FR"; a name is read too): a remote offer reserved
    # to residents of other countries or regions ("100% remote (Poland)", "US only") is excluded.
    # A country, never a region: one lives in a single country.
    residence_country: str
    # The time zones the user can work in: an offer that requires working hours of time zones out
    # of reach is excluded, in code (`analysis/time_zone.py`); one that states none is kept. None:
    # any time zone. Checked only with full remote accepted.
    time_zones: TimeZoneRange | None = None
    # The area a hybrid or onsite offer must lie in, its place read from the source or the text
    # (`analysis/work_mode.py`). A run needs it when the profile accepts hybrid or onsite work
    # (`runner.py`); a profile can be saved without it, as the interface saves a mode before the
    # city is chosen.
    home_area: HomeArea | None = None

    @field_validator("countries", mode="before")
    @classmethod
    def _countries_as_codes(cls, values: Any) -> Any:
        if not isinstance(values, list):
            return values  # refused as not a list by the field's own check
        return parse_country_codes(values)

    @field_validator("residence_country", mode="before")
    @classmethod
    def _residence_as_country_code(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value  # refused as not a string by the field's own check
        return parse_country(value)

    @field_validator("accepted")
    @classmethod
    def _known_modes_once(cls, modes: list[RemotePolicy]) -> list[RemotePolicy]:
        if RemotePolicy.UNKNOWN in modes:
            raise ValueError("'unknown' is not a mode to accept: an offer that states none is kept")
        return list(dict.fromkeys(modes))

    @property
    def accepts_remote(self) -> bool:
        return RemotePolicy.FULL_REMOTE in self.accepted

    def countries_searched(self) -> list[str]:
        """The countries the sources search: `countries` while full remote is accepted; otherwise
        the home city's country alone, as an offer elsewhere could be worked neither remote nor on
        site (an area across a border searches its own country only, but on LinkedIn, which
        searches the area itself: `SearchScope.home_area`)."""
        home = city_by_id(self.home_area.city_id) if self.home_area else None
        if self.accepts_remote or home is None:
            return self.countries
        return [home.country]

    def time_zones_checked(self) -> TimeZoneRange | None:
        """The time zones the filter checks: none without full remote, where the hours are those
        of the place one goes to."""
        return self.time_zones if self.accepts_remote else None


class Profile(StrictModel):
    """The profile a run searches and scores for (one YAML file in `profiles/`)."""

    identity: Identity
    # What the user looks for, and what they want to avoid, in their own words: the relevance
    # filter, the score and keyword generation read both; the relevance filter drops an offer that
    # is clearly something to avoid. A run needs `looking_for` (`runner.py`); a profile can be
    # saved without it, as the onboarding saves the identity first.
    looking_for: str = Field(default="", max_length=MAX_LOOKING_FOR_CHARS)
    avoid: str = Field(default="", max_length=MAX_LOOKING_FOR_CHARS)
    # Contract types the user accepts; an offer whose stated contract types are all outside this
    # list is excluded. Sources that can filter by contract type search only these. Freelance by
    # default, the product's positioning: the interface does not offer the others (yet).
    contract_types: list[ContractType] = Field(default=[ContractType.FREELANCE], min_length=1)
    # Mission durations the user accepts: an offer whose duration is known and outside them is
    # excluded, in code; one that states none is kept, marked to check. All three by default.
    durations: list[MissionDuration] = Field(
        default_factory=lambda: list(MissionDuration), min_length=1
    )
    # Words or phrases that exclude an offer when its title contains them, in code, before any
    # LLM call (whole words, case and accents ignored). Of the prompts, only the keyword
    # generation's shows them, so that it proposes others.
    title_exclusions: list[Annotated[str, Field(max_length=MAX_TITLE_EXCLUSION_CHARS)]] = Field(
        default_factory=list, max_length=MAX_TITLE_EXCLUSIONS
    )
    # Fixed-price projects whose highest budget is at or below this amount (euros) are excluded,
    # in code, a budget in dollars or pounds compared in euros (`domain/money.py`), the source's
    # or else the one the text states; an offer with a daily, hourly or monthly pay or no stated
    # budget is kept. None: no minimum.
    min_project_budget: float | None = Field(default=None, gt=0)
    # Offers whose daily rate (the top of its range) is below this amount (euros) are excluded, in
    # code: a rate in dollars or pounds is compared in euros, an hourly rate over an 8-hour day, a
    # monthly pay over 20 working days (`domain/money.py`); an offer that states no rate is kept.
    # None: no minimum.
    min_daily_rate: float | None = Field(default=None, gt=0)
    work_mode: WorkModePolicy
    # What a CV shows beyond the identity: its contact, education and certifications.
    cv: CvDetails = Field(default_factory=CvDetails)

    @field_validator("looking_for", "avoid")
    @classmethod
    def _text_stripped(cls, text: str) -> str:
        return text.strip()

    @field_validator("durations")
    @classmethod
    def _durations_once(cls, durations: list[MissionDuration]) -> list[MissionDuration]:
        return list(dict.fromkeys(durations))

    @field_validator("title_exclusions")
    @classmethod
    def _terms_not_blank(cls, terms: list[str]) -> list[str]:
        if any(not term.strip() for term in terms):
            raise ValueError("title_exclusions must not contain blank terms")
        return [term.strip() for term in terms]

    def fingerprint(self) -> str:
        """What judging an offer depends on in the profile: a hash of all of it, as the filters,
        the relevance and the score read every part. Memory keeps it with each offer a run
        excluded, so that another profile judges that offer again (`graph/nodes.py`). The lists
        that are sets in meaning count in any order: the interface puts a mode or a country
        chosen again at the end of its list, which changes no judgment, and must not make the
        next run judge again what this profile excluded. The CV's details are left out: no run
        reads them."""
        profile = self.model_dump(mode="json", exclude={"cv"})
        identity, work_mode = profile["identity"], profile["work_mode"]
        for unordered in (
            identity["languages"],
            work_mode["accepted"],
            work_mode["countries"],
            profile["contract_types"],
            profile["durations"],
            profile["title_exclusions"],
        ):
            unordered.sort()
        payload = json.dumps(profile, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_profile(path: Path) -> Profile:
    return load_yaml_model(path, Profile)
