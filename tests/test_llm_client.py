import ast
import logging
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.output_parsers import BaseOutputParser
from langchain_core.runnables import Runnable, RunnableLambda, RunnableSequence
from langsmith import Client, traceable, tracing_context
from openrouter.errors import OpenRouterError
from pydantic import BaseModel, ValidationError

from indijobhunter.config.settings import REQUIRED_STEPS, ModelSpec, StepModelConfig
from indijobhunter.llm.client import (
    APP_TITLE,
    APP_URL,
    MAX_OUTPUT_TOKENS_BY_STEP,
    AccountRefusal,
    LLMStepError,
    RoutedLLMClient,
    build_chat_model,
)
from indijobhunter.llm.costs import step_cost_from_message


class Verdict(BaseModel):
    ok: bool


MESSAGES = [HumanMessage("hello")]


def _raw(cost: float | None = None) -> AIMessage:
    return AIMessage(
        "",
        response_metadata={"cost": cost} if cost is not None else {},
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
    )


def _success(cost: float | None = None) -> dict[str, Any]:
    return {"raw": _raw(cost), "parsed": Verdict(ok=True), "parsing_error": None}


class _BoundModel(Runnable[Any, Any]):
    """The model bound to the schema: answers each call with the next scripted outcome's message
    (or raises it), and keeps the outcome for the parser."""

    def __init__(
        self,
        script: list[Any],
        log: list[dict[str, Any]],
        kwargs_log: list[dict[str, Any]] | None = None,
    ) -> None:
        self._script = script
        self._log = log
        self._kwargs_log = kwargs_log if kwargs_log is not None else []
        self.last_outcome: dict[str, Any] = {}

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        self._log.append(config or {})
        self._kwargs_log.append(kwargs)
        outcome = self._script.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        self.last_outcome = outcome
        return outcome["raw"]


class _Parser(BaseOutputParser[Any]):
    """The parser of the structured output: the scripted outcome's parsed value, or its error."""

    bound: Any

    def parse(self, text: str) -> Any:  # pragma: no cover - the client calls `invoke` only
        raise NotImplementedError

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        outcome = self.bound.last_outcome
        if outcome.get("parsing_error") is not None:
            raise outcome["parsing_error"]
        return outcome.get("parsed")


def _structured(
    script: list[Any], log: list[dict[str, Any]], kwargs_log: list[dict[str, Any]] | None = None
) -> RunnableSequence:
    """What `with_structured_output` returns: the bound model, then its parser."""
    bound = _BoundModel(script, log, kwargs_log)
    return RunnableSequence(bound, _Parser(bound=bound))


class _Model:
    def __init__(
        self,
        script: list[Any],
        log: list[dict[str, Any]],
        kwargs_log: list[dict[str, Any]] | None = None,
    ) -> None:
        self._structured = _structured(script, log, kwargs_log)
        self.schemas: list[Any] = []
        self.methods: list[str] = []

    def with_structured_output(
        self, schema: Any, method: str = "function_calling"
    ) -> RunnableSequence:
        self.schemas.append(schema)
        self.methods.append(method)
        return self._structured


class _Builder:
    """Fake builder: one scripted model per model name, counting builds."""

    def __init__(self, scripts: dict[str, list[Any]]) -> None:
        self.scripts = scripts
        self.built: list[ModelSpec] = []
        self.invoke_configs: list[dict[str, Any]] = []
        self.invoke_kwargs: list[dict[str, Any]] = []

    def __call__(self, spec: ModelSpec) -> _Model:
        self.built.append(spec)
        return _Model(self.scripts[spec.model], self.invoke_configs, self.invoke_kwargs)


def _config(fallback: bool = True) -> dict[str, StepModelConfig]:
    return {
        "score": StepModelConfig(
            model="main/model", fallback=ModelSpec(model="backup/model") if fallback else None
        )
    }


def test_returns_parsed_and_openrouter_cost() -> None:
    builder = _Builder({"main/model": [_success(cost=0.0021)]})
    result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.parsed == Verdict(ok=True)
    assert result.cost.cost_usd == 0.0021
    assert result.cost.input_tokens == 100
    assert result.cost.output_tokens == 20
    assert (result.cost.step, result.cost.model) == ("score", "main/model")


def test_cost_is_none_without_a_reported_cost() -> None:
    cost = step_cost_from_message("score", ModelSpec(model="m"), _raw())
    assert cost.cost_usd is None
    assert cost.input_tokens == 100


def test_cost_without_usage_metadata_counts_zero_tokens() -> None:
    cost = step_cost_from_message("score", ModelSpec(model="m"), AIMessage(""))
    assert (cost.input_tokens, cost.output_tokens, cost.cost_usd) == (0, 0, None)


def test_structured_output_method_comes_from_each_spec() -> None:
    models: dict[str, _Model] = {}

    def builder(spec: ModelSpec) -> _Model:
        script = [RuntimeError("rejected")] * 2 if spec.model == "main/model" else [_success()]
        models[spec.model] = _Model(script, [])
        return models[spec.model]

    config = {
        "score": StepModelConfig(
            model="main/model",
            structured_output="json_schema",
            fallback=ModelSpec(model="backup/model"),
        )
    }
    RoutedLLMClient(config, builder).invoke_structured("score", Verdict, MESSAGES)
    assert models["main/model"].methods == ["json_schema", "json_schema"]
    assert models["backup/model"].methods == ["function_calling"]


def test_retry_then_fallback() -> None:
    parsing_failure = {"raw": _raw(), "parsed": None, "parsing_error": ValueError("bad json")}
    builder = _Builder(
        {
            "main/model": [parsing_failure, RuntimeError("boom")],
            "backup/model": [_success(cost=0.5)],
        }
    )
    result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.parsed.ok is True
    assert result.cost.model == "backup/model"
    # parsing-failure attempt returned a message without cost: only the successful one is priced
    assert result.cost.cost_usd == 0.5
    assert [spec.model for spec in builder.built] == ["main/model", "backup/model"]
    assert len(builder.invoke_configs) == 3


def test_every_step_has_an_output_cap() -> None:
    assert set(MAX_OUTPUT_TOKENS_BY_STEP) == set(REQUIRED_STEPS)


def test_every_attempt_is_capped_at_its_steps_output_tokens() -> None:
    builder = _Builder({"main/model": [RuntimeError("boom")] * 2, "backup/model": [_success()]})
    RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    cap = MAX_OUTPUT_TOKENS_BY_STEP["score"]
    assert builder.invoke_kwargs == [{"max_tokens": cap}] * 3  # the fallback's too


def test_an_uncapped_step_sends_no_cap_and_says_who_cut_its_answer(caplog) -> None:
    # The triage summary, what the score learns from the user's triage, is never cut by the app.
    assert MAX_OUTPUT_TOKENS_BY_STEP["triage_summary"] is None
    builder = _Builder({"main/model": [_cut(parsed=None), _success()]})
    config = {"triage_summary": StepModelConfig(model="main/model")}
    with caplog.at_level(logging.WARNING):
        RoutedLLMClient(config, builder).invoke_structured("triage_summary", Verdict, MESSAGES)
    assert builder.invoke_kwargs == [{}, {}]
    assert "answer cut at the model's own output limit" in caplog.text


def _cut(parsed: Any) -> dict[str, Any]:
    """An answer the output cap cut, as OpenRouter marks it."""
    raw = _raw()
    raw.response_metadata["finish_reason"] = "length"
    return {"raw": raw, "parsed": parsed, "parsing_error": None}


def test_a_cut_answer_fails_its_attempt_even_when_it_parses(caplog) -> None:
    # LangChain's JSON parser closes an unfinished string: a cut answer may still parse.
    builder = _Builder({"main/model": [_cut(parsed=Verdict(ok=False)), _success(cost=0.1)]})
    with caplog.at_level(logging.WARNING):
        result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.parsed == Verdict(ok=True)  # the second attempt's
    cap = MAX_OUTPUT_TOKENS_BY_STEP["score"]
    assert f"attempt 1 of 3 on main/model failed: ValueError: answer cut at the step's {cap}" in (
        caplog.text
    )


def _openrouter_answer(arguments: str, finish_reason: str, method: str) -> dict[str, Any]:
    """OpenRouter's answer to a chat call, as its SDK hands it to ChatOpenRouter."""
    message: dict[str, Any] = {"role": "assistant", "content": ""}
    if method == "json_schema":
        message["content"] = arguments
    else:
        message["tool_calls"] = [
            {
                "id": "c1",
                "type": "function",
                "function": {"name": "Verdict", "arguments": arguments},
            }
        ]
    return {
        "id": "gen-1",
        "model": "a/b",
        "choices": [{"message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18, "cost": 0.01},
    }


def _real_model_answering(
    answer: dict[str, Any], sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> Any:
    """The builder of production's chat model, its SDK call answered with `answer`."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")

    def builder(spec: ModelSpec) -> Any:
        model = build_chat_model(spec)

        def send(messages: Any, **params: Any) -> dict[str, Any]:
            sent.append(params)
            return answer

        model.client.chat.send = send
        return model

    return builder


@pytest.mark.parametrize("method", ["function_calling", "json_schema"])
def test_the_real_chat_model_sends_the_cap_with_each_call(
    method: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []
    answer = _openrouter_answer('{"ok": true}', "stop", method)
    config = {"extract": StepModelConfig(model="a/b", structured_output=method)}
    llm = RoutedLLMClient(config, _real_model_answering(answer, sent, monkeypatch))
    assert llm.invoke_structured("extract", Verdict, MESSAGES).parsed == Verdict(ok=True)
    assert [params["max_tokens"] for params in sent] == [MAX_OUTPUT_TOKENS_BY_STEP["extract"]]


@pytest.mark.parametrize("method", ["function_calling", "json_schema"])
def test_the_real_chat_model_fails_an_answer_its_cap_cut(
    method: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []
    cut = _openrouter_answer('{"ok": true, "note": "because because because', "length", method)
    config = {"score": StepModelConfig(model="a/b", structured_output=method)}
    llm = RoutedLLMClient(config, _real_model_answering(cut, sent, monkeypatch))
    with pytest.raises(LLMStepError, match="answer cut at the step's") as failure:
        llm.invoke_structured("score", Verdict, MESSAGES)
    assert len(sent) == 2
    assert [cost.cost_usd for cost in failure.value.costs] == [0.01, 0.01]  # billed, counted


def test_retry_on_main_model_succeeds_without_fallback() -> None:
    builder = _Builder({"main/model": [RuntimeError("blip"), _success(cost=0.1)]})
    result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.cost.model == "main/model"
    assert [spec.model for spec in builder.built] == ["main/model"]


def test_parsed_none_without_error_counts_as_failure() -> None:
    empty = {"raw": _raw(), "parsed": None, "parsing_error": None}
    builder = _Builder({"main/model": [empty, empty]})
    with pytest.raises(LLMStepError):
        RoutedLLMClient(_config(fallback=False), builder).invoke_structured(
            "score", Verdict, MESSAGES
        )


def test_raises_step_error_when_all_fail() -> None:
    last = RuntimeError("backup down")
    builder = _Builder(
        {"main/model": [RuntimeError("a"), RuntimeError("b")], "backup/model": [last]}
    )
    with pytest.raises(LLMStepError) as excinfo:
        RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert excinfo.value.step == "score"
    assert excinfo.value.cause is last
    assert "score" in str(excinfo.value)
    assert len(builder.invoke_configs) == 3


def test_each_failed_attempt_is_logged_as_a_line_of_its_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    builder = _Builder({"main/model": [RuntimeError("timed out"), _success()]})
    metadata = {"run_id": "r-1", "offer_id": "o-1", "source": "free_work"}
    with caplog.at_level("WARNING", logger="indijobhunter.llm.client"):
        RoutedLLMClient(_config(), builder).invoke_structured(
            "score", Verdict, MESSAGES, metadata=metadata
        )
    assert [record.getMessage() for record in caplog.records] == [
        "run r-1: LLM step score for offer o-1, attempt 1 of 3 on main/model failed: "
        "RuntimeError: timed out"
    ]


def test_a_failed_attempt_never_logs_what_the_model_answered(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A parser's or a schema's error quotes the answer: an imported identity, offer text.
    answer = 'Function Verdict arguments:\n\n{"name": "Sam Lee", "note": "line one\nline two"}'
    with pytest.raises(ValidationError) as invalid:
        Verdict.model_validate({"ok": "Sam Lee"})
    builder = _Builder(
        {
            "main/model": [
                {"raw": _raw(), "parsed": None, "parsing_error": OutputParserException(answer)},
                RuntimeError("busy\nretry later"),
            ],
            "backup/model": [{"raw": _raw(), "parsed": None, "parsing_error": invalid.value}],
        }
    )
    with caplog.at_level("WARNING", logger="indijobhunter.llm.client"), pytest.raises(LLMStepError):
        RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    logged = [record.getMessage() for record in caplog.records]
    assert logged == [
        "LLM step score, attempt 1 of 3 on main/model failed: OutputParserException",
        "LLM step score, attempt 2 of 3 on main/model failed: RuntimeError: busy",
        "LLM step score, attempt 3 of 3 on backup/model failed: ValidationError",
    ]
    assert not any("Sam Lee" in line or "\n" in line for line in logged)


def test_step_error_carries_the_cost_of_billed_attempts() -> None:
    billed = {"raw": _raw(cost=0.25), "parsed": None, "parsing_error": ValueError("bad")}
    builder = _Builder(
        {
            "main/model": [billed, RuntimeError("no message, no cost")],
            "backup/model": [{**billed, "raw": _raw(cost=0.5)}],
        }
    )
    with pytest.raises(LLMStepError) as excinfo:
        RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    # Only attempts that returned a message are billed: the main model's first, the fallback's.
    assert [(c.model, c.cost_usd) for c in excinfo.value.costs] == [
        ("main/model", 0.25),
        ("backup/model", 0.5),
    ]


def test_step_error_costs_default_to_empty() -> None:
    assert LLMStepError("score", ValueError("x")).costs == []


def test_step_error_without_fallback_makes_two_attempts() -> None:
    builder = _Builder({"main/model": [RuntimeError("a"), RuntimeError("b")]})
    with pytest.raises(LLMStepError):
        RoutedLLMClient(_config(fallback=False), builder).invoke_structured(
            "score", Verdict, MESSAGES
        )
    assert len(builder.invoke_configs) == 2


def _refused(status: int) -> OpenRouterError:
    """OpenRouter's error for a call it refused with ``status``."""
    return OpenRouterError("refused", httpx.Response(status))


def test_a_refused_key_is_not_tried_again() -> None:
    # The fallback goes through OpenRouter too, with the same key.
    builder = _Builder({"main/model": [_refused(401)], "backup/model": [_success()]})
    with pytest.raises(LLMStepError) as excinfo:
        RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert excinfo.value.account_refusal is AccountRefusal.KEY_REFUSED
    assert len(builder.invoke_configs) == 1


def test_too_little_credit_still_tries_the_fallback() -> None:
    # OpenRouter refuses a call its credit left does not cover, which a cheaper model may fit.
    builder = _Builder({"main/model": [_refused(402), _refused(402)], "backup/model": [_success()]})
    result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.cost.model == "backup/model"


def test_a_step_refused_for_its_credit_says_so() -> None:
    builder = _Builder(
        {"main/model": [_refused(402), _refused(402)], "backup/model": [_refused(402)]}
    )
    with pytest.raises(LLMStepError) as excinfo:
        RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert excinfo.value.account_refusal is AccountRefusal.CREDITS_EXHAUSTED


def test_a_provider_error_of_another_status_is_retried() -> None:
    builder = _Builder(
        {"main/model": [_refused(500), _refused(429)], "backup/model": [_refused(503)]}
    )
    with pytest.raises(LLMStepError) as excinfo:
        RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert excinfo.value.account_refusal is None
    assert len(builder.invoke_configs) == 3


def test_passes_run_name_and_metadata() -> None:
    builder = _Builder({"main/model": [_success()]})
    RoutedLLMClient(_config(), builder).invoke_structured(
        "score", Verdict, MESSAGES, metadata={"offer_id": "x"}
    )
    config = builder.invoke_configs[0]
    assert config["run_name"] == "main/model"  # the call, named after its model, under its step
    assert config["metadata"] == {"offer_id": "x"}
    assert config["tags"] == ["step:score"]


def test_metadata_defaults_to_empty_dict() -> None:
    builder = _Builder({"main/model": [_success()]})
    RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert builder.invoke_configs[0]["metadata"] == {}


def test_models_are_cached_per_spec_across_steps() -> None:
    main = StepModelConfig(model="main/model")
    models = {"relevance": main, "score": main.model_copy()}
    builder = _Builder({"main/model": [_success(), _success()]})
    client = RoutedLLMClient(models, builder)
    client.invoke_structured("relevance", Verdict, MESSAGES)
    client.invoke_structured("score", Verdict, MESSAGES)
    assert len(builder.built) == 1


def test_unknown_step() -> None:
    client = RoutedLLMClient(_config(), _Builder({}))
    with pytest.raises(KeyError, match="score"):
        client.invoke_structured("nope", Verdict, MESSAGES)


def test_cost_sums_failed_and_successful_attempts() -> None:
    failed = {"raw": _raw(cost=0.25), "parsed": None, "parsing_error": ValueError("bad")}
    builder = _Builder(
        {
            "main/model": [failed, RuntimeError("no message, no cost")],
            "backup/model": [_success(cost=0.5)],
        }
    )
    cost = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES).cost
    assert cost.model == "backup/model"
    assert cost.cost_usd == pytest.approx(0.75)
    assert cost.input_tokens == 200
    assert cost.output_tokens == 40


def test_summed_cost_is_none_when_no_attempt_has_a_cost() -> None:
    failed = {"raw": _raw(), "parsed": None, "parsing_error": ValueError("bad")}
    builder = _Builder({"main/model": [failed, _success()]})
    cost = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES).cost
    assert cost.cost_usd is None
    assert cost.input_tokens == 200


def test_concurrent_calls_build_each_spec_once() -> None:
    builds: list[ModelSpec] = []

    def slow_builder(spec: ModelSpec) -> _Model:
        builds.append(spec)
        time.sleep(0.05)
        return _Model([_success() for _ in range(8)], [])

    # The scripted model is shared across threads: list.pop is atomic under the GIL.
    client = RoutedLLMClient(_config(), slow_builder)
    errors: list[Exception] = []

    def call() -> None:
        try:
            client.invoke_structured("score", Verdict, MESSAGES)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=call) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(builds) == 1


def test_build_chat_model_has_a_timeout_no_sdk_retries_and_temperature_0(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    model = build_chat_model(ModelSpec(model="a/b"))
    assert model.request_timeout == 60000
    assert model.max_retries == 0
    assert model.temperature == 0
    assert model.app_title == APP_TITLE  # OpenRouter's activity page names the app, not LangChain


def test_a_model_call_never_goes_through_a_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """`HTTP_PROXY` is the sources' paid fallback: whatever proxy the environment names, the
    model's clients ignore it, and still name the app."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://proxy.test:8080")
    model = build_chat_model(ModelSpec(model="a/b"))
    configuration = model.client.sdk_configuration
    assert configuration.timeout_ms == 60000  # a silent call still ends
    for http in (configuration.client, configuration.async_client):
        assert http.trust_env is False
        assert http.headers["X-Title"] == APP_TITLE
        assert http.headers["HTTP-Referer"] == APP_URL


def test_every_call_goes_only_to_providers_that_keep_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    model = build_chat_model(ModelSpec(model="a/b"))
    assert model.openrouter_provider == {"data_collection": "deny", "zdr": True}
    # What ChatOpenRouter sends with each request, not only what it holds.
    assert model._default_params["provider"] == {"data_collection": "deny", "zdr": True}


def test_a_json_schema_model_goes_only_to_providers_that_honour_the_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    model = build_chat_model(ModelSpec(model="a/b", structured_output="json_schema"))
    assert model.openrouter_provider == {
        "data_collection": "deny",
        "zdr": True,
        "require_parameters": True,
    }


@pytest.mark.parametrize("method", ["function_calling", "json_schema"])
def test_the_real_chat_model_chains_a_model_then_its_parser(
    method: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client runs the model and the parser of `with_structured_output` apart, a shape
    LangChain does not document: checked on the class production uses, no call made."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    model = build_chat_model(ModelSpec(model="a/b", structured_output=method))
    structured = model.with_structured_output(Verdict, method=method)
    assert isinstance(structured, RunnableSequence)
    assert len(structured.steps) == 2
    assert isinstance(structured.last, BaseOutputParser)


def test_a_chain_of_another_shape_fails_before_any_call() -> None:
    """A LangChain release that changes the chain must fail unbilled, not after each call."""
    calls: list[Any] = []

    class _OtherShape:
        def with_structured_output(self, schema: Any, method: str = "") -> Any:
            return RunnableLambda(lambda messages: calls.append(messages))

    llm = RoutedLLMClient(_config(fallback=False), lambda _spec: _OtherShape())
    with pytest.raises(LLMStepError) as error:
        llm.invoke_structured("score", Verdict, MESSAGES)
    assert isinstance(error.value.cause, TypeError)
    assert calls == []


def test_a_timed_out_attempt_is_logged_as_billed_but_not_counted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    builder = _Builder({"main/model": [httpx.ReadTimeout("timed out"), _success(cost=0.1)]})
    with caplog.at_level(logging.WARNING, logger="indijobhunter.llm.client"):
        result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.cost.cost_usd == 0.1  # the timed-out attempt's cost is unknown
    assert "timed out after 60 s, billed by OpenRouter but not counted" in caplog.text


# --- LangSmith: the step's cost is attached to a span, not to the token-priced LLM runs ---


def _traced(builder: _Builder, config: dict[str, StepModelConfig] | None = None):
    """Run one step inside a traced run, with a mocked LangSmith client: (client, outcome)."""
    client = MagicMock(spec=Client)
    llm = RoutedLLMClient(config or _config(), builder)

    @traceable(name="indijobhunter.run")
    def run() -> Any:
        try:
            return llm.invoke_structured("score", Verdict, MESSAGES, metadata={"offer_id": "o1"})
        except LLMStepError as exc:
            return exc

    with tracing_context(enabled=True, client=client):
        outcome = run()
    return client, outcome


def _run_payloads(client: MagicMock) -> tuple[dict[str, Any], dict[str, Any]]:
    """The payloads that created and closed the step's span, under the run's."""
    create, update = (
        [c.kwargs for c in client.method_calls if c[0] == method and c.kwargs["name"] == "score"]
        for method in ("create_run", "update_run")
    )
    assert len(create) == len(update) == 1
    assert create[0]["parent_run_id"] == create[0]["trace_id"]
    return create[0], update[0]


def test_step_span_carries_the_summed_cost_and_no_tokens() -> None:
    failed = {"raw": _raw(cost=0.25), "parsed": None, "parsing_error": ValueError("bad")}
    builder = _Builder({"main/model": [failed, _success(cost=0.5)]})
    client, outcome = _traced(builder)
    assert outcome.cost.cost_usd == pytest.approx(0.75)

    create, update = _run_payloads(client)
    assert (create["name"], create["run_type"]) == ("score", "chain")
    assert "step:score" in create["tags"]
    assert create["extra"]["metadata"]["offer_id"] == "o1"
    # Cost only: the tokens already sit on the LLM runs, so sending both would count twice.
    assert update["extra"]["metadata"]["usage_metadata"] == {"total_cost": pytest.approx(0.75)}
    assert update["error"] is None


def test_failed_step_span_still_carries_the_billed_cost() -> None:
    billed = {"raw": _raw(cost=0.25), "parsed": None, "parsing_error": ValueError("bad")}
    builder = _Builder({"main/model": [billed, billed], "backup/model": [RuntimeError("down")]})
    client, outcome = _traced(builder)
    assert isinstance(outcome, LLMStepError)

    _, update = _run_payloads(client)
    assert update["extra"]["metadata"]["usage_metadata"] == {"total_cost": pytest.approx(0.5)}
    assert update["error"] is not None


def test_step_span_has_no_usage_when_the_cost_is_unknown() -> None:
    builder = _Builder({"main/model": [_success()]})
    client, _ = _traced(builder)
    _, update = _run_payloads(client)
    assert "usage_metadata" not in update["extra"]["metadata"]


def test_tracing_disabled_creates_no_span() -> None:
    builder = _Builder({"main/model": [_success(cost=0.1)]})
    with tracing_context(enabled=False):
        result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.cost.cost_usd == 0.1


def test_a_call_outside_a_run_is_not_traced() -> None:
    client = MagicMock(spec=Client)
    builder = _Builder({"main/model": [_success(cost=0.1)]})
    with tracing_context(enabled=True, client=client):
        result = RoutedLLMClient(_config(), builder).invoke_structured("score", Verdict, MESSAGES)
    assert result.cost.cost_usd == 0.1
    assert client.method_calls == []


class _ToolCallingFakeModel(GenericFakeChatModel):
    """A LangChain chat model answering with a tool call, so `with_structured_output` builds its
    real chain (the model bound to the schema, then LangChain's parser)."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self.bind(tools=tools, **kwargs)


def test_a_traced_call_is_its_step_span_and_one_model_call() -> None:
    # Run as one chain, the structured output traced about ten nested runs per call (2026-11-08).
    answer = AIMessage("", tool_calls=[{"name": "Verdict", "args": {"ok": True}, "id": "c1"}])
    model = _ToolCallingFakeModel(messages=iter([answer]))
    llm = RoutedLLMClient({"score": StepModelConfig(model="main/model")}, lambda _spec: model)
    client = MagicMock(spec=Client)

    @traceable(name="indijobhunter.run")
    def run() -> Any:
        return llm.invoke_structured("score", Verdict, MESSAGES)

    with tracing_context(enabled=True, client=client):
        assert run().parsed == Verdict(ok=True)
    created = [c.kwargs for c in client.method_calls if c[0] == "create_run"]
    names = [(c["name"], c["run_type"]) for c in created]
    assert names == [("indijobhunter.run", "chain"), ("score", "chain"), ("main/model", "llm")]


def _steps_called_in(path: Path) -> set[str]:
    """The steps a module calls a model for: the first argument of each `invoke_structured`, a
    string or a module constant holding one."""
    tree = ast.parse(path.read_text("utf-8"))
    constants = {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
    }
    steps: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "invoke_structured"
            and node.args
        ):
            first = node.args[0]
            if isinstance(first, ast.Constant):
                steps.add(first.value)
            elif isinstance(first, ast.Name) and first.id in constants:
                steps.add(constants[first.id])
    return steps


def test_every_step_the_code_calls_is_a_step_of_the_settings_and_no_other() -> None:
    analysis = Path(__file__).parent.parent / "src" / "indijobhunter" / "analysis"
    called = set().union(*(_steps_called_in(path) for path in analysis.glob("*.py")))
    assert called == set(REQUIRED_STEPS)
