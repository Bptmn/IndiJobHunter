"""OpenRouter's catalog of models, from which the Settings page offers each step's model, so a
model is chosen from a list rather than typed.

`GET https://openrouter.ai/api/v1/models` is public (no key) and lists every text model with its
prices and the parameters it accepts. Only the models that accept tools and `tool_choice` (both
among their parameters) are kept, as a step asks for its answer as a tool call, naming the tool
(`ModelSpec.structured_output`): OpenRouter may send a call to a provider that ignores a parameter
it lacks, and a model that answers in text instead fails every attempt. Accepting `tool_choice` does
not promise a named choice is honoured (Claude Sonnet 5.5 rejects it): such a model takes
`json_schema`, set outside the Settings page. Only the models that a provider keeping nothing serves
with a tool call are kept too, from OpenRouter's public list of its zero-data-retention endpoints
(each with its own parameters, where the catalog joins every provider's), as every call goes to
such a provider alone (`llm/client.py`) and a model without one fails every attempt. The
catalog is read at most once a day per process,
from the API's own address, never through `HTTP_PROXY` (a paid proxy); after a failed read, the last
one read is served and OpenRouter is asked again an hour later. Its texts come from outside: they
are checked here and shown as text only.
"""

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

CATALOG_URL = "https://openrouter.ai/api/v1/models"
# The providers' endpoints that keep nothing of a call (zero data retention), with their model's id.
ZERO_RETENTION_URL = "https://openrouter.ai/api/v1/endpoints/zdr"
# OpenRouter adds a model now and then, and its prices rarely move: a day is fresh enough.
CATALOG_LIFETIME_SECONDS = 24 * 60 * 60
# After a failed read, so a page opened while OpenRouter is down does not wait on it each time.
RETRY_AFTER_FAILURE_SECONDS = 60 * 60
FETCH_TIMEOUT_SECONDS = 15.0
# The parameters a step's call uses: the schema as a tool, then the tool named as the answer.
TOOL_CALL_PARAMETERS = frozenset({"tools", "tool_choice"})
# How much of a failure's first line the log keeps.
_LOGGED_ERROR_CHARS = 200
# OpenRouter gives its prices in dollars per token.
_TOKENS_PER_PRICE_UNIT = 1_000_000


class CatalogModel(BaseModel):
    """One model a step can use, as OpenRouter lists it."""

    id: str = Field(
        min_length=1,
        max_length=200,
        description="The model's OpenRouter id, as the settings name it (`openai/gpt-6-luna`).",
    )
    name: str = Field(
        min_length=1, max_length=200, description="Its name on OpenRouter (`OpenAI: GPT-6 Luna`)."
    )
    input_price: float = Field(ge=0, description="Dollars per million input tokens.")
    output_price: float = Field(ge=0, description="Dollars per million output tokens.")


class CatalogUnavailable(Exception):
    """OpenRouter's catalog could not be read, and none was read before."""


def models_from_catalog(payload: Any, zero_retention: Any) -> list[CatalogModel]:
    """The models of OpenRouter's catalog that accept tools and `tool_choice`, have a price and
    are served with both by a provider that keeps nothing (in ``zero_retention``, OpenRouter's list
    of such endpoints), by name; an entry of another shape is left out."""
    served = _zero_retention_model_ids(zero_retention)
    models = [
        model
        for entry in _entries(payload)
        if (model := _catalog_model(entry)) is not None and model.id in served
    ]
    return sorted(models, key=lambda model: model.name.casefold())


def _entries(payload: Any) -> list[Any]:
    entries = payload.get("data") if isinstance(payload, dict) else None
    return entries if isinstance(entries, list) else []


def _zero_retention_model_ids(payload: Any) -> frozenset[str]:
    """The models one of whose zero-data-retention endpoints takes a tool call: another endpoint
    of the model may, but a call with `zdr` never reaches it."""
    return frozenset(
        model_id
        for entry in _entries(payload)
        if _takes_a_tool_call(entry) and isinstance(model_id := entry.get("model_id"), str)
    )


def _takes_a_tool_call(entry: Any) -> bool:
    parameters = entry.get("supported_parameters") if isinstance(entry, dict) else None
    # Membership, not a set: an entry from outside may hold values a set cannot take.
    return isinstance(parameters, list) and all(name in parameters for name in TOOL_CALL_PARAMETERS)


def _catalog_model(entry: Any) -> CatalogModel | None:
    if not _takes_a_tool_call(entry):
        return None
    pricing: Any = entry.get("pricing")
    try:
        # A router (openrouter/auto) has no price of its own, given as -1: the check refuses it.
        return CatalogModel(
            id=entry["id"],
            name=entry.get("name") or entry["id"],
            input_price=_per_million_tokens(pricing["prompt"]),
            output_price=_per_million_tokens(pricing["completion"]),
        )
    except (KeyError, TypeError, ValueError, ValidationError):
        return None


def _per_million_tokens(price_per_token: Any) -> float:
    # Rounded, as a float product leaves 0.09999999999999999 for 0.1.
    return round(float(price_per_token) * _TOKENS_PER_PRICE_UNIT, 6)


def fetch_openrouter_catalog() -> list[CatalogModel]:
    """Read OpenRouter's catalog and its zero-data-retention endpoints now; answers with no usable
    model are an error."""
    models = models_from_catalog(_read_json(CATALOG_URL), _read_json(ZERO_RETENTION_URL))
    if not models:
        raise ValueError(
            "OpenRouter's catalog lists no model that takes a tool call from a provider keeping"
            " nothing"
        )
    return models


def _read_json(url: str) -> Any:
    response = httpx.get(url, timeout=FETCH_TIMEOUT_SECONDS, trust_env=False)
    response.raise_for_status()
    return response.json()


class OpenRouterCatalog:
    """OpenRouter's catalog, read at most once a day and kept in memory; after a failed read,
    the last one read is served and OpenRouter asked again an hour later."""

    def __init__(
        self,
        fetch: Callable[[], list[CatalogModel]] = fetch_openrouter_catalog,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._clock = clock
        # Two pages opened at once read OpenRouter once.
        self._lock = threading.Lock()
        self._models: list[CatalogModel] | None = None
        self._next_read_at: float | None = None
        self._last_failure = ""

    def models(self) -> list[CatalogModel]:
        with self._lock:
            if self._next_read_at is None or self._clock() >= self._next_read_at:
                self._read()
            if self._models is None:
                raise CatalogUnavailable(self._last_failure)
            return self._models

    def _read(self) -> None:
        try:
            self._models = self._fetch()
            self._next_read_at = self._clock() + CATALOG_LIFETIME_SECONDS
        except (httpx.HTTPError, ValueError) as error:
            self._next_read_at = self._clock() + RETRY_AFTER_FAILURE_SECONDS
            lines = str(error).strip().splitlines()
            self._last_failure = (
                f"{type(error).__name__}: {lines[0][:_LOGGED_ERROR_CHARS] if lines else ''}"
            )
            served = "the last one served" if self._models is not None else "none to serve"
            logger.warning(
                "OpenRouter's catalog could not be read (%s), %s, asked again in an hour",
                self._last_failure,
                served,
            )
