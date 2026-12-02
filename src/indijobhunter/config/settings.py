"""The settings: the sources and how much each reads, a model per LLM step, the relevance
threshold, and the user's own choices (the daily run, the lowest score shown, the archive, the
language, the time zone); for the CLI, where its memory and its outputs go too.

Every setting has one default in the code: `defaults/settings.yaml` for which sources are on and
the models, each source's options model for its options (`sources/<name>.py`), the fields below
for the rest. What is stored is only what differs from them (`overrides_of`): the CLI's
`settings.yaml`, and for the API a row of its database, which the interface edits; both are read
over the defaults (`settings_from`), so a default changed in the code reaches every install that
kept it.
"""

from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, available_timezones

import yaml
from pydantic import Field, ValidationError, field_validator
from pydantic_core import InitErrorDetails

from indijobhunter.config.base import DEFAULT_LANGUAGE, Language, StrictModel
from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.loader import read_yaml_mapping, validate_config_data
from indijobhunter.domain.output import MIN_SCORE_KEPT

DEFAULTS_FILE = Path(__file__).parent / "defaults" / "settings.yaml"
# Until the interface saves the browser's time zone: what a server keeps its clock in.
DEFAULT_TIME_ZONE = "UTC"
# The IANA time zones Python knows (the system's and the tzdata package's), read once; the
# database is never given one by name (`reporting/inbox.py`, `start_of_day`).
known_time_zones = cache(available_timezones)
# The inbox's archive takes an offer this many days after a run found it at the latest; the user
# may choose fewer. Offers are deleted 30 days after their publication (`api/offer_retention.py`).
MAX_ARCHIVE_AFTER_DAYS = 15

# The settings only the CLI reads: the API keeps its runs' results in its database, with its own
# output added to each run (`api/services.py`), so it neither changes nor stores them.
CLI_ONLY_SETTINGS = ("output_dir", "sinks")
# The settings the code sets itself, never a change sent to it: the first day of the daily run,
# drawn from when it is switched on or moved (`with_daily_run_due_from`).
SET_BY_THE_CODE_SETTINGS = ("daily_run_due_from",)

REQUIRED_STEPS = (
    "triage_summary",
    "relevance",
    "extract",
    "effort",
    "score",
    "search_keywords",
    "profile_import",
)


class ModelSpec(StrictModel):
    """One OpenRouter model, by its id, and how it is asked for structured output (called at
    temperature 0, with a timeout and, at every step but the triage summary, an output cap:
    `llm/client.py`)."""

    model: str = Field(min_length=1)
    # Tool calling works for most models; some (anthropic/claude-sonnet-5.5) reject a forced tool
    # choice and need a JSON-schema format.
    structured_output: Literal["function_calling", "json_schema"] = "function_calling"


class StepModelConfig(ModelSpec):
    """The model of one LLM step, and the model tried once it failed twice (`llm/client.py`)."""

    fallback: ModelSpec | None = None


class RelevanceConfig(StrictModel):
    """The light relevance filter: an offer rated below `threshold` (0 to 10) is excluded."""

    threshold: int = Field(default=5, ge=0, le=10)


class Settings(StrictModel):
    """The settings, as they apply: the defaults of the code with what the user changed
    (`settings_from`). `output_dir` and `sinks` are the CLI's: the API keeps its runs' results in
    its database whatever they say."""

    output_dir: Path = Path("output")
    sources: dict[str, dict[str, Any]] = Field(
        description="Each source's options by name; `enabled: false` switches one off."
    )
    relevance_prefilter: RelevanceConfig = Field(default_factory=RelevanceConfig)
    models: dict[str, StepModelConfig]
    sinks: list[str] = Field(default_factory=lambda: ["json_files", "console"])
    min_score_shown: int = Field(
        default=MIN_SCORE_KEPT,
        ge=MIN_SCORE_KEPT,
        le=100,
        description="The inbox hides qualified offers scored below it; they stay stored. An offer "
        "scored under 50 is never stored, so it starts there.",
    )
    archive_after_days: int = Field(
        default=MAX_ARCHIVE_AFTER_DAYS,
        ge=1,
        le=MAX_ARCHIVE_AFTER_DAYS,
        description="The inbox moves an offer found more than this many days ago to its "
        "archive, whatever its status, except an offer the user applied to, which they archive "
        "by hand.",
    )
    daily_run_enabled: bool = Field(
        default=False,
        description="Whether the API starts the daily run; runs on demand stay. Off until the "
        "user switches it on, as a run spends their model credit.",
    )
    daily_run_time: time = Field(
        default=time(7, 0), description="Time of the daily run, in the user's time zone."
    )
    daily_run_due_from: date | None = Field(
        default=None,
        description="The first day the daily run may take place, in the user's time zone, set "
        "by the API when the daily run is switched on or its time moved: the next day once that "
        "day's time has passed, so a change never starts a run at once. None: any day.",
    )
    language: Language | None = Field(
        default=None,
        description="The language of the interface; the texts the LLM writes stay in English. "
        "None until the user chooses: English then.",
    )

    time_zone: str | None = Field(
        default=None,
        max_length=64,
        description="The user's time zone, an IANA name (`Europe/Paris`): the daily run's time, "
        "the morning report's and the inbox's offers new today follow it. None until the "
        "interface saves the browser's: UTC then.",
    )

    @property
    def language_in_force(self) -> Language:
        return self.language or DEFAULT_LANGUAGE

    @property
    def time_zone_in_force(self) -> str:
        return self.time_zone or DEFAULT_TIME_ZONE

    @field_validator("daily_run_time")
    @classmethod
    def _time_without_offset(cls, value: time) -> time:
        # The scheduler compares it with the user's wall clock: an offset would never compare.
        if value.tzinfo is not None:
            raise ValueError("a time of day in the user's time zone, without an offset")
        return value

    @field_validator("time_zone")
    @classmethod
    def _known_time_zone(cls, value: str | None) -> str | None:
        if value is not None and value not in known_time_zones():
            raise ValueError("an IANA time zone, such as Europe/Paris")
        return value

    @field_validator("sources")
    @classmethod
    def _sources_not_empty(cls, sources: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        if not sources:
            raise ValueError("at least one source is required")
        return sources

    @field_validator("sources")
    @classmethod
    def _switches_are_booleans(
        cls, sources: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        # "false" would read as off for a run and as on for the interface.
        wrong = [
            InitErrorDetails(type="bool_type", loc=(name, "enabled"), input=options["enabled"])
            for name, options in sources.items()
            if "enabled" in options and not isinstance(options["enabled"], bool)
        ]
        if wrong:
            raise ValidationError.from_exception_data("Settings", wrong)
        return sources

    @field_validator("models")
    @classmethod
    def _exactly_the_steps(cls, models: dict[str, StepModelConfig]) -> dict[str, StepModelConfig]:
        missing = [step for step in REQUIRED_STEPS if step not in models]
        unknown = [step for step in models if step not in REQUIRED_STEPS]
        if missing or unknown:
            # One error per step so each points at `models.<step>`.
            raise ValidationError.from_exception_data(
                "Settings",
                [InitErrorDetails(type="missing", loc=(step,), input=models) for step in missing]
                + [
                    InitErrorDetails(type="extra_forbidden", loc=(step,), input=models[step])
                    for step in unknown
                ],
            )
        return models


@cache
def _defaults_data() -> dict[str, Any]:
    data = yaml.safe_load(DEFAULTS_FILE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


# The fields that describe one model: they travel together, so a model chosen over the default
# never takes the default model's output format.
_MODEL_FIELDS = ("model", "structured_output")


def _merged(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """`base` with `changes` laid over it, a mapping merged key by key, any other value replaced."""
    merged = dict(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merged(merged[key], value)
        else:
            merged[key] = value
    return merged


def _merged_model(base: Any, change: Any) -> Any:
    """A step's model (or its fallback) with `change` laid over it: a change that names its
    `model` replaces the whole description of the model."""
    if not (isinstance(base, dict) and isinstance(change, dict)):
        return change
    kept = {k: v for k, v in base.items() if k not in _MODEL_FIELDS} if "model" in change else base
    merged = {**kept, **{k: v for k, v in change.items() if k != "fallback"}}
    if "fallback" in change:
        merged["fallback"] = _merged_model(base.get("fallback"), change["fallback"])
    return merged


def _with_changes(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """The settings' data `base` with `changes` laid over it, the models block by block."""
    laid = _merged(base, {k: v for k, v in changes.items() if k != "models"})
    models = changes.get("models")
    if isinstance(models, dict) and isinstance(base.get("models"), dict):
        merged_models = dict(base["models"])
        for step, change in models.items():
            merged_models[step] = _merged_model(merged_models.get(step), change)
        laid["models"] = merged_models
    elif "models" in changes:
        laid["models"] = models
    return laid


# What `_differences` answers for a value equal to its default (None may be a change).
_SAME = object()


def _differences(value: Any, default: Any) -> Any:
    """What of `value` differs from `default`, a mapping compared key by key; `_SAME` when
    nothing does."""
    if isinstance(value, dict) and isinstance(default, dict):
        changed = {}
        for key, item in value.items():
            difference = item if key not in default else _differences(item, default[key])
            if difference is not _SAME:
                changed[key] = difference
        return changed or _SAME
    return _SAME if value == default else value


def _model_differences(value: Any, default: Any) -> Any:
    """What of a step's model differs from the default's: the whole description of a model as
    soon as one of its fields differs, so it is read back as it was chosen."""
    if not (isinstance(value, dict) and isinstance(default, dict)):
        return _SAME if value == default else value
    changed: dict[str, Any] = {}
    if any(value.get(field) != default.get(field) for field in _MODEL_FIELDS):
        changed.update({field: value[field] for field in _MODEL_FIELDS if field in value})
    if "fallback" in value or "fallback" in default:
        fallback = _model_differences(value.get("fallback"), default.get("fallback"))
        if fallback is not _SAME:
            changed["fallback"] = fallback
    return changed or _SAME


def settings_from(overrides: dict[str, Any], source: Path = Path("settings")) -> Settings:
    """The settings that apply: the defaults of the code with `overrides` laid over them; a
    problem raises `ConfigError` of `source`, located by its field's path."""
    return validate_config_data(source, Settings, _with_changes(_defaults_data(), overrides))


def settings_with_changes(
    settings: Settings,
    changes: dict[str, Any],
    source: Path = Path("settings"),
    *,
    now: datetime | None = None,
) -> Settings:
    """`settings` with `changes` laid over them, as the overrides are over the defaults, and the
    daily run's first day drawn from them (`with_daily_run_due_from`, at `now`, the clock's
    unless given). A change that names a setting the code sets itself is refused whole."""
    if drawn := sorted(set(changes) & set(SET_BY_THE_CODE_SETTINGS)):
        issues = [
            ConfigIssue(field=name, message="drawn from the daily run's changes, never sent")
            for name in drawn
        ]
        raise ConfigError(source, issues)
    data = _with_changes(settings.model_dump(mode="json"), changes)
    changed = validate_config_data(source, Settings, data)
    return with_daily_run_due_from(settings, changed, now or datetime.now(UTC))


def with_daily_run_due_from(before: Settings, after: Settings, now: datetime) -> Settings:
    """`after` with the first day its daily run may take place when the change switched it on or
    moved it (its time, or the time zone that time is in): today while that time is still to
    come in the user's time zone, else tomorrow. A change then never starts a run at once (the
    scheduler would start a day's run whose time has passed, as it does after a restart); a day
    missed later, the app off at its time, is still caught up. Switched off, it has no first
    day."""
    if not after.daily_run_enabled:
        return after.model_copy(update={"daily_run_due_from": None})
    switched_on = not before.daily_run_enabled
    moved = (after.daily_run_time, after.time_zone_in_force) != (
        before.daily_run_time,
        before.time_zone_in_force,
    )
    if not (switched_on or moved):
        return after
    local = now.astimezone(ZoneInfo(after.time_zone_in_force))
    first_day = local.date() if local.time() < after.daily_run_time else local.date() + timedelta(1)
    return after.model_copy(update={"daily_run_due_from": first_day})


def default_settings() -> Settings:
    return settings_from({})


def overrides_of(
    settings: Settings, option_defaults: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """What of `settings` differs from the defaults: all that is stored of them. The sources'
    `option_defaults` are their modules' (`sources.base.option_defaults`, which the stores pass,
    as this module cannot import the sources): an option equal to its module's default is not
    stored either, so it follows the module."""
    value = settings.model_dump(mode="json")
    default = default_settings().model_dump(mode="json")
    for name, options in (option_defaults or {}).items():
        if name in default["sources"]:
            default["sources"][name] = {**options, **default["sources"][name]}
    rest = _differences(
        {k: v for k, v in value.items() if k != "models"},
        {k: v for k, v in default.items() if k != "models"},
    )
    overrides: dict[str, Any] = {} if rest is _SAME else rest
    models = {
        step: difference
        for step, model in value["models"].items()
        if (difference := _model_differences(model, default["models"].get(step))) is not _SAME
    }
    if models:
        overrides["models"] = models
    return overrides


def available_sources(settings: Settings) -> list[str]:
    """The sources the settings switch on."""
    return [name for name, options in settings.sources.items() if options.get("enabled", True)]


def load_settings(path: Path) -> Settings:
    """The settings of a CLI's file, laid over the defaults; a missing or invalid file raises
    `ConfigError`."""
    return settings_from(read_yaml_mapping(path), path)
