"""Offers as they move through the pipeline: a source's `RawItem`, the deduplicated
`OfferCandidate`, and the `ExtractedOffer` the LLM reads from its text.
"""

from enum import StrEnum
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from indijobhunter.domain.places import limit_codes, place_code, place_codes


class RemotePolicy(StrEnum):
    """How much of the mission can be done remotely."""

    FULL_REMOTE = "full_remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"
    UNKNOWN = "unknown"


class ContractType(StrEnum):
    """Contract types an offer can propose and a profile can accept."""

    FREELANCE = "freelance"
    PERMANENT = "permanent"  # CDI
    FIXED_TERM = "fixed_term"  # CDD
    INTERNSHIP = "internship"
    APPRENTICESHIP = "apprenticeship"


class MissionDuration(StrEnum):
    """How long a mission lasts, in three buckets the profile accepts and the inbox filters on."""

    SHORT = "short"  # under 2 months
    INTERMEDIATE = "intermediate"  # 2 months to under 6
    LONG = "long"  # 6 months or more


# Where the buckets meet, in months.
INTERMEDIATE_FROM_MONTHS = 2
LONG_FROM_MONTHS = 6
# For a duration a site states in days.
DAYS_PER_MONTH = 30


def duration_of(months: float) -> MissionDuration:
    """The bucket of a duration in months: 1.5 is short, 2 to 5.9 intermediate, 6 long."""
    if months < INTERMEDIATE_FROM_MONTHS:
        return MissionDuration.SHORT
    if months < LONG_FROM_MONTHS:
        return MissionDuration.INTERMEDIATE
    return MissionDuration.LONG


class Workload(StrEnum):
    """How much of a working week a mission takes, which the inbox filters on."""

    FULL_TIME = "full_time"  # `FULL_TIME_FROM_DAYS_A_WEEK` or more
    PART_TIME = "part_time"


# Full time from 30 hours a week, Upwork's own split ("More than 30 hrs/week"), over 8-hour days
# (`domain/money.py`): four days a week, as a time-and-materials mission ("régie") often takes, is
# full time, three is not.
FULL_TIME_FROM_DAYS_A_WEEK = 30 / 8


def workload_of(days_a_week: float) -> Workload:
    """The workload of a mission taking `days_a_week`: 3.75 days (30 hours) and more is full
    time."""
    return Workload.FULL_TIME if days_a_week >= FULL_TIME_FROM_DAYS_A_WEEK else Workload.PART_TIME


# The questions a site asks when one applies, as many as an application form holds (Free-Work's
# held four at most on 2026-12-22, over 500 postings), each one sentence, with a few short choices.
MAX_APPLICATION_QUESTIONS = 10
MAX_APPLICATION_QUESTION_CHARS = 500
MAX_APPLICATION_CHOICES = 10
MAX_APPLICATION_CHOICE_CHARS = 200


class ApplicationQuestion(BaseModel):
    """A question the site asks the candidate when they apply, with the choices it offers."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_APPLICATION_QUESTION_CHARS)
    # The answers offered, one to pick ("Yes", "No"); empty for a question answered in free text.
    choices: list[str] = Field(default_factory=list, max_length=MAX_APPLICATION_CHOICES)


class SourceFacts(BaseModel):
    """What a source states about an offer, in the project's vocabulary: the common format every
    source fills, whatever its site calls these fields. Every field is optional.

    The analysis reads only these fields, never a site's own values: each source module
    translates its site's fields (a Free-Work `remoteMode` of "partial" becomes `hybrid`).
    """

    model_config = ConfigDict(extra="forbid")

    company: str | None = None
    locality: str | None = None
    # Code of the country the offer is in ("FR", `domain/places.py`), when the site states it.
    country: str | None = None
    remote_policy: RemotePolicy | None = None
    # Codes of the countries or regions the site says a remote offer's candidates must live in, or
    # the client prefers them to (Upwork's, `sources/upwork.py`); empty when the site states
    # none. The work-mode filter excludes a user living elsewhere, as for the remote regions the
    # extraction reads in the text (`analysis/work_mode.py`).
    remote_regions: list[str] = Field(default_factory=list)
    contract_types: list[ContractType] = Field(default_factory=list)
    # ISO 4217 code of every amount below ("USD" for a dollar amount); None for euros, the currency
    # of most sites. The pay filters compare their euro equivalents (`domain/money.py`).
    currency: str | None = None
    # Daily rate bounds, in `currency`.
    daily_rate_min: float | None = None
    daily_rate_max: float | None = None
    # Hourly rate bounds, in `currency`, for a site that states its rates by the hour.
    hourly_rate_min: float | None = None
    hourly_rate_max: float | None = None
    # Budget of a fixed-price project, in `currency` (a bound is None when the source leaves it
    # open).
    budget_min: float | None = None
    budget_max: float | None = None
    skills: list[str] = Field(default_factory=list)
    language: str | None = None  # ISO 639-1
    # How long the mission lasts, when the site states it (`duration_of` for a site's months),
    # and the site's own words for it when it labels one ("1 to 3 months"), which the inbox shows.
    duration: MissionDuration | None = None
    duration_text: str | None = None
    # How much of a week the mission takes, when the site states it (Upwork's hours a week).
    workload: Workload | None = None
    # Other fields worth showing to the extraction, as the source names them (for example a
    # duration or a seniority). A key ending in `_label` is a free label set by the poster,
    # which the offer text overrides.
    extra: dict[str, Any] = Field(default_factory=dict)
    # Whether the site says the offer takes no more applications: open only to the candidates its
    # client invites, or every position already filled (Upwork's details, `sources/upwork.py`).
    # The analysis excludes such an offer before any extraction (`analysis/pipeline.py`).
    closed_to_applications: bool = False
    # Where the candidate applies when it is not the offer's own page (an employer's careers
    # site), as the site links it; None when one applies on the offer's page, or the site does
    # not say. And the questions the site's application form asks, which the application draft
    # answers. Neither is shown to the run's LLM steps (`analysis/extract.py`).
    apply_url: str | None = None
    application_questions: list[ApplicationQuestion] = Field(
        default_factory=list, max_length=MAX_APPLICATION_QUESTIONS
    )

    @field_validator("apply_url")
    @classmethod
    def _web_address(cls, value: str | None) -> str | None:
        # An address of the site's answer, untrusted: only an `https` one is kept, the one kind
        # the interface links.
        return value if value and value[:8].lower() == "https://" else None

    @field_validator("country", mode="before")
    @classmethod
    def _country_as_code(cls, value: object) -> object:
        return place_code(value) if isinstance(value, str) else value

    @field_validator("remote_regions", mode="before")
    @classmethod
    def _regions_as_codes(cls, values: object) -> object:
        if isinstance(values, list):
            return limit_codes([value for value in values if isinstance(value, str)])
        return values

    @field_validator("currency")
    @classmethod
    def _currency_code(cls, value: str | None) -> str | None:
        code = value.strip().upper() if value else ""
        if code and not (len(code) == 3 and code.isascii() and code.isalpha()):
            # A symbol ("$", "€") would silently keep every offer of the source from the pay
            # filters: refused at once.
            raise ValueError(f"currency must be an ISO 4217 code such as USD, not {value!r}")
        return code or None


class RawItem(BaseModel):
    """What a source emits, before any analysis."""

    model_config = ConfigDict(extra="forbid")  # a stale field fails loudly, never silently

    source: str
    native_id: str
    url: str | None = None
    published_at: AwareDatetime
    title: str | None = None
    text: str = ""
    facts: SourceFacts = Field(default_factory=SourceFacts)
    # False when the source listed only a summary (a result card): its detail page, fetched with
    # `Source.fetch_offer_details` once the offer passed the relevance filter, has the rest.
    has_full_details: bool = True
    # The searched keywords that found the item, in the order searched, for a source that
    # searches by keyword; empty for the others. The run counts what each keyword yields.
    keywords: list[str] = Field(default_factory=list)
    # True when the source found it only signed in, with an account of the user's
    # (LinkedIn's signed-in search); False when its public pages list it. Kept with the stored
    # offer, so what the public search finds can be measured without the signed-in finds.
    found_signed_in: bool = False


class OfferCandidate(BaseModel):
    """One offer, ready for analysis."""

    model_config = ConfigDict(extra="forbid")  # a stale field fails loudly, never silently

    candidate_id: str  # "{source}:{native_id}"
    source: str
    native_id: str
    url: str | None
    published_at: AwareDatetime
    title: str
    text: str
    facts: SourceFacts = Field(default_factory=SourceFacts)
    has_full_details: bool = True  # see `RawItem.has_full_details`
    keywords: list[str] = Field(default_factory=list)  # see `RawItem.keywords`
    found_signed_in: bool = False  # see `RawItem.found_signed_in`

    @classmethod
    def from_raw_item(cls, item: RawItem) -> "OfferCandidate":
        """The candidate of one source item, identified as `{source}:{native_id}`."""
        return cls(
            candidate_id=f"{item.source}:{item.native_id}",
            source=item.source,
            native_id=item.native_id,
            url=item.url,
            published_at=item.published_at,
            title=item.title or "",
            text=item.text,
            facts=item.facts,
            has_full_details=item.has_full_details,
            keywords=item.keywords,
            found_signed_in=item.found_signed_in,
        )


# The class docstrings of the extraction's schema are sent to the model with the fields'
# descriptions (`.claude/rules/llm.md`): they say what to fill, the notes for the code are comments.
#
# Places are codes (`domain/places.py`): a name the model gives is read as its code, and one that
# names no place is dropped.
class WorkMode(BaseModel):
    """Where the work happens: the mode, whatever the number of onsite days, the country, and
    the regions a remote offer limits candidates to."""

    remote_policy: RemotePolicy
    # Code of the country where the work or the client is ("FR"); None when unknown.
    country: str | None = Field(
        default=None,
        description="ISO 3166-1 alpha-2 code of the country where the work is, or null.",
    )
    # Codes of the countries or regions a remote offer limits candidates to, where they must live
    # ("Remote, EU only" gives Europe, "150"); empty when the offer states no such limit. Kept
    # only when the extraction quotes the offer's words for it (`analysis/extract.py`), as it
    # excludes the offers reserved to residents of other countries.
    remote_regions: list[str] = Field(
        default_factory=list,
        description='ISO 3166-1 alpha-2 codes, "150" for Europe, "001" for the whole world.',
    )
    remote_regions_quote: str | None = Field(
        default=None,
        description="The offer's phrase that limits where candidates must live, copied exactly.",
    )
    # The offer's own words that set where the work happens ("Localisation : Toulouse"), as the
    # extraction quotes them; the code reads them as hybrid when nothing else states the mode
    # (`analysis/extract.py`).
    place_of_work: str | None = Field(
        default=None,
        description="Words of the title or text that set where the work happens, copied exactly.",
    )
    # True when `remote_policy` is that hybrid, read from the place of work, not a mode the offer
    # or its source states: the offer is still marked to check (`unconfirmed_requirements`).
    mode_from_place_of_work: SkipJsonSchema[bool] = False  # set by code, never asked of the model

    @field_validator("country", mode="before")
    @classmethod
    def _country_as_code(cls, value: object) -> object:
        return place_code(value) if isinstance(value, str) else value

    @field_validator("remote_regions", mode="before")
    @classmethod
    def _regions_as_codes(cls, values: object) -> object:
        if isinstance(values, list):
            return place_codes([value for value in values if isinstance(value, str)])
        return values


# The UTC offsets of the world's time zones, in hours.
LOWEST_UTC_OFFSET = -12
HIGHEST_UTC_OFFSET = 14


# Code compares it with the profile's time zones (`analysis/time_zone.py`).
class TimeZoneRequirement(BaseModel):
    """The working hours the offer asks for: the time zones they are in, as a range of UTC
    offsets, and the hours of overlap with those zones' working day it requires, when it gives a
    number."""

    utc_offset_min: float = Field(
        description="Lowest UTC offset, in hours, of the time zones the offer names."
    )
    utc_offset_max: float = Field(
        description="Highest UTC offset, in hours, of the time zones the offer names."
    )
    overlap_hours: float | None = Field(
        default=None,
        description="Hours of overlap with those zones' working day the offer requires, or null.",
    )
    quote: str = Field(description="The offer's words that set it, copied exactly.")

    @field_validator("utc_offset_min", "utc_offset_max")
    @classmethod
    def _within_the_world(cls, offset: float) -> float:
        return min(max(offset, LOWEST_UTC_OFFSET), HIGHEST_UTC_OFFSET)

    @model_validator(mode="after")
    def _lowest_first(self) -> "TimeZoneRequirement":
        if self.utc_offset_min > self.utc_offset_max:
            self.utc_offset_min, self.utc_offset_max = self.utc_offset_max, self.utc_offset_min
        if self.overlap_hours is not None and self.overlap_hours <= 0:
            self.overlap_hours = None
        return self


# What the extraction step reads from an offer's text, then the source's facts laid over it
# (`analysis/extract.py`): a fact the source states prevails, and the text only fills what the
# source leaves out.
class ExtractedOffer(BaseModel):
    """The facts of one offer, read from its title, text and the facts its site states."""

    client: str | None = None
    budget_text: str | None = None
    duration_text: str | None = None
    duration_months: float | None = Field(
        default=None,
        description=(
            "The mission's duration in months, the longest figure the offer states, 1 for a "
            "short mission it names without a figure, or null."
        ),
    )
    # The bucket of the duration: the source's when it states one, else that of `duration_months`
    # (`analysis/extract.py`); None when neither is known.
    duration: SkipJsonSchema[MissionDuration | None] = None  # set by code, never asked of the model
    # True when neither the source nor the text states a duration and the offer is no fixed-price
    # project: such a mission is taken as long, which the inbox sorts on, but no filter excludes on
    # it and it stays marked to check (`analysis/extract.py`, `analysis/duration.py`).
    duration_assumed: SkipJsonSchema[bool] = False
    days_a_week: float | None = Field(
        default=None,
        description="The days a week the work takes, when the offer states it, or null.",
    )
    # The bucket of the days a week: the source's when it states one, else that of `days_a_week`
    # (`analysis/extract.py`); None when neither is known.
    workload: SkipJsonSchema[Workload | None] = None  # set by code, never asked of the model
    language: str | None = None  # ISO 639-1
    location_text: str | None = None
    daily_rate_min: float | None = None  # in `daily_rate_currency`
    daily_rate_max: float | None = None
    # ISO 4217 code of the daily rate ("EUR", "GBP"...); None when no rate is stated, or when the
    # extraction gives one without its code.
    daily_rate_currency: str | None = None
    # An hourly rate, as some offers state it instead of a daily one: shown as stated, and
    # compared with the minimum daily rate over a working day (`domain/money.py`).
    hourly_rate_min: float | None = None  # in `hourly_rate_currency`
    hourly_rate_max: float | None = None
    hourly_rate_currency: str | None = None  # ISO 4217
    # A fixed price for the work, read in the text when the source states none; the source's
    # budget once merged (`merge_facts`), and None when the offer is paid by the month.
    budget_min: float | None = Field(
        default=None, description="The lowest or only price of the fixed-price work, or null."
    )
    budget_max: float | None = Field(
        default=None, description="The highest or only price of the fixed-price work, or null."
    )
    budget_currency: str | None = Field(
        default=None, description="The ISO 4217 code of that price, or null."
    )
    # A pay per month, which the minimum daily rate reads over `WORKING_DAYS_PER_MONTH`
    # (`domain/money.py`); None when the source states a daily or hourly rate, which prevails.
    monthly_pay_min: float | None = Field(
        default=None, description="The lowest or only pay per month, or null."
    )
    monthly_pay_max: float | None = Field(
        default=None, description="The highest or only pay per month, or null."
    )
    monthly_pay_currency: str | None = Field(
        default=None, description="The ISO 4217 code of that monthly pay, or null."
    )
    stack: list[str] = Field(default_factory=list)
    contract_types: list[ContractType] = Field(default_factory=list)  # empty: not stated
    work_mode: WorkMode
    # The working hours the offer requires; None when it states none, as most do.
    time_zone: TimeZoneRequirement | None = None
