"""OpenRouter's catalog of models: what is kept of its answer and of its list of zero-data-retention
endpoints, read at most once a day, the last one served while OpenRouter does not answer; never
through the environment's proxy."""

from typing import Any

import httpx
import pytest

from indijobhunter.llm import openrouter_catalog
from indijobhunter.llm.openrouter_catalog import (
    CATALOG_LIFETIME_SECONDS,
    RETRY_AFTER_FAILURE_SECONDS,
    CatalogModel,
    CatalogUnavailable,
    OpenRouterCatalog,
    fetch_openrouter_catalog,
    models_from_catalog,
)


def _entry(model_id: str, name: str, **fields: Any) -> dict[str, Any]:
    """One model as OpenRouter lists it (the fields the catalog reads)."""
    return {
        "id": model_id,
        "name": name,
        "pricing": {"prompt": "0.0000001", "completion": "0.0000005"},
        "supported_parameters": ["tools", "tool_choice", "structured_outputs"],
        **fields,
    }


ANSWER = {
    "data": [
        _entry("vendor/zeta", "Vendor: Zeta"),
        _entry("vendor/alpha", "Vendor: Alpha", pricing={"prompt": "0.000002", "completion": "0"}),
        # No tool call: a step could not ask it for its answer.
        _entry("vendor/chat-only", "Vendor: Chat", supported_parameters=["temperature"]),
        # Tools, but no forced choice: a provider may answer in text, which fails every attempt.
        _entry("vendor/tools-only", "Vendor: Tools", supported_parameters=["tools"]),
        # A router, priced -1: no price of its own.
        _entry("openrouter/auto", "Auto Router", pricing={"prompt": "-1", "completion": "-1"}),
        _entry("vendor/no-price", "Vendor: No price", pricing=None),
        # Every provider of it may keep the calls: OpenRouter would refuse each one.
        _entry("vendor/keeps-calls", "Vendor: Keeps calls"),
        _entry("vendor/tools-elsewhere", "Vendor: Tools elsewhere"),
        "not a model",
    ]
}

TOOLS = ["tools", "tool_choice"]
# The endpoints that keep nothing, one entry per provider of a model, each with its own parameters.
ZERO_RETENTION = {
    "data": [
        {"model_id": model_id, "provider_name": provider, "supported_parameters": parameters}
        for model_id, provider, parameters in [
            ("vendor/zeta", "One", TOOLS),
            ("vendor/zeta", "Two", ["temperature"]),
            ("vendor/alpha", "One", [*TOOLS, "seed"]),
            ("vendor/chat-only", "One", TOOLS),
            # Tools from other providers only: its one endpoint keeping nothing takes none.
            ("vendor/tools-elsewhere", "One", ["temperature"]),
        ]
    ]
    + [{"provider_name": "no model id", "supported_parameters": TOOLS}, "not an endpoint"]
}


def test_only_the_models_that_take_a_tool_call_have_a_price_and_keep_nothing_are_kept() -> None:
    models = models_from_catalog(ANSWER, ZERO_RETENTION)
    assert [model.id for model in models] == ["vendor/alpha", "vendor/zeta"]
    alpha = models[0]
    assert (alpha.input_price, alpha.output_price) == pytest.approx((2.0, 0.0))  # per million


def test_an_answer_of_another_shape_has_no_model() -> None:
    assert models_from_catalog({"error": "down"}, ZERO_RETENTION) == []
    assert models_from_catalog(["data"], ZERO_RETENTION) == []
    assert models_from_catalog(ANSWER, {"error": "down"}) == []


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_catalog_is_read_once_a_day() -> None:
    reads: list[int] = []

    def fetch() -> list[CatalogModel]:
        reads.append(1)
        return models_from_catalog(ANSWER, ZERO_RETENTION)

    clock = _Clock()
    catalog = OpenRouterCatalog(fetch, clock)
    assert len(catalog.models()) == 2
    clock.now = CATALOG_LIFETIME_SECONDS - 1
    catalog.models()
    assert len(reads) == 1
    clock.now = CATALOG_LIFETIME_SECONDS + 1
    catalog.models()
    assert len(reads) == 2


def test_the_last_catalog_is_served_while_openrouter_does_not_answer_asked_again_an_hour_later(
    caplog: pytest.LogCaptureFixture,
) -> None:
    answers: list[Any] = [
        models_from_catalog(ANSWER, ZERO_RETENTION),
        httpx.ConnectError("down"),
        [],
    ]

    def fetch() -> list[CatalogModel]:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    clock = _Clock()
    catalog = OpenRouterCatalog(fetch, clock)
    first = catalog.models()
    clock.now = CATALOG_LIFETIME_SECONDS + 1
    assert catalog.models() == first
    assert "ConnectError: down" in caplog.text  # the cause, in the logs only
    clock.now += RETRY_AFTER_FAILURE_SECONDS - 1
    assert catalog.models() == first
    assert len(answers) == 1  # not asked again within the hour
    clock.now += 2
    assert catalog.models() == []


def test_no_catalog_read_yet_and_openrouter_down_is_said_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reads: list[int] = []

    def fetch() -> list[CatalogModel]:
        reads.append(1)
        raise httpx.ConnectError("down")

    catalog = OpenRouterCatalog(fetch, _Clock())
    for _ in range(2):
        with pytest.raises(CatalogUnavailable):
            catalog.models()
    assert len(reads) == 1  # the second page waits for the hour, not for OpenRouter
    assert "ConnectError: down" in caplog.text


def test_the_catalog_is_read_directly_never_through_the_environment_s_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    def get(url: str, **options: Any) -> httpx.Response:
        calls.append({"url": url, **options})
        answer = ZERO_RETENTION if url.endswith("/zdr") else ANSWER
        return httpx.Response(200, json=answer, request=httpx.Request("GET", url))

    monkeypatch.setattr(openrouter_catalog.httpx, "get", get)
    assert [model.id for model in fetch_openrouter_catalog()] == ["vendor/alpha", "vendor/zeta"]
    assert [call["url"] for call in calls] == [
        "https://openrouter.ai/api/v1/models",
        "https://openrouter.ai/api/v1/endpoints/zdr",
    ]
    # HTTP_PROXY is a paid proxy, for the sources.
    assert all(call["trust_env"] is False for call in calls)


@pytest.mark.parametrize("empty", ["catalog", "zero retention"])
def test_an_answer_with_no_usable_model_is_an_error(
    empty: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def get(url: str, **options: Any) -> httpx.Response:
        answer = ZERO_RETENTION if url.endswith("/zdr") else ANSWER
        if (empty == "zero retention") == url.endswith("/zdr"):
            answer = {"data": []}
        return httpx.Response(200, json=answer, request=httpx.Request("GET", url))

    monkeypatch.setattr(openrouter_catalog.httpx, "get", get)
    with pytest.raises(ValueError):
        fetch_openrouter_catalog()


def test_a_failed_read_of_the_zero_retention_list_fails_the_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def get(url: str, **options: Any) -> httpx.Response:
        status = 503 if url.endswith("/zdr") else 200
        return httpx.Response(status, json=ANSWER, request=httpx.Request("GET", url))

    monkeypatch.setattr(openrouter_catalog.httpx, "get", get)
    with pytest.raises(httpx.HTTPStatusError):
        fetch_openrouter_catalog()
