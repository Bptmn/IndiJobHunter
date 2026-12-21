"""LLM access of every step: one chat model per step, structured output, retry, then fallback;
once OpenRouter refuses the app's key, no other attempt is made.

Steps depend on the `LLMClient` protocol; `RoutedLLMClient` is its implementation, routing each
step to its model of the settings through OpenRouter (tests use scripted clients instead).
"""

import logging
import threading
from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import Any, Protocol, cast

import httpx
import openrouter
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.output_parsers import BaseOutputParser
from langchain_core.runnables import Runnable, RunnableConfig, RunnableSequence
from langchain_openrouter import ChatOpenRouter
from langsmith import get_current_run_tree, traceable, tracing_context
from pydantic import BaseModel, ValidationError

from indijobhunter.config.settings import ModelSpec, StepModelConfig
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.costs import step_cost_from_message, sum_step_costs

logger = logging.getLogger(__name__)

# One retry on the primary model, then one attempt on the fallback (if any), unless OpenRouter
# refused the app's key.
_PRIMARY_ATTEMPTS = 2

# Longest silence on one LLM call's connection: httpx counts it between two reads, not over the
# call, so it ends a call whose provider stopped answering, never one that keeps generating, as
# OpenRouter keeps the connection alive meanwhile (measured on 2026-11-30); the output cap below
# bounds that one. OpenRouter bills a call the client stopped waiting for, but sends its cost with
# the answer only: a timed-out attempt is billed and counted as nothing.
TIMEOUT_SECONDS = 60.0
# The most tokens one call of each step may generate (`max_tokens`), its reasoning included on
# most providers, as OpenRouter counts it, so a model that runs away stops after its cap rather
# than generating, and billing, for as long as it likes. Each is well above the longest answer
# measured for its step's default model, and within the output limit of every default model's
# endpoints (docs/models-and-costs.md, "The model client"). A cut answer is a failed attempt,
# retried as any other, even when what was cut still parses. None leaves a step uncapped: the
# triage summary, called once a run, is what the score learns from the user's triage, and a model
# chosen for it may reason at length (23,000 to 36,000 tokens measured), so it is never cut.
MAX_OUTPUT_TOKENS_BY_STEP: dict[str, int | None] = {
    "triage_summary": None,
    "relevance": 8_000,
    "extract": 8_000,
    "effort": 16_000,
    "score": 16_000,
    "search_keywords": 8_000,
    "profile_import": 16_000,
    "application_draft": 8_000,
    "cv_tailoring": 8_000,
}
# How the app names itself to OpenRouter (its `X-Title` and `HTTP-Referer` headers), so its
# activity page shows the app's calls as the app's rather than LangChain's, the client's default.
APP_TITLE = "IndiJobHunter"
APP_URL = "https://github.com/Bptmn/IndiJobHunter"
# How much of an error's first line the log of a failed attempt keeps: a provider's or the
# network's reason, not a page of it.
_LOGGED_ERROR_CHARS = 200


class StructuredCallResult[T: BaseModel](BaseModel):
    """What one step's call returned, parsed into its schema, and what all its attempts cost."""

    parsed: T
    cost: StepCost


class AccountRefusal(StrEnum):
    """Why OpenRouter refused a call for the app's account rather than for the call itself,
    which only the user can mend."""

    # HTTP 401: the key is wrong, revoked or missing; every call is refused.
    KEY_REFUSED = "model_key_refused"
    # HTTP 402: the credit left does not cover the call, which a cheaper model may still fit.
    CREDITS_EXHAUSTED = "model_credits_exhausted"


_ACCOUNT_REFUSALS = {401: AccountRefusal.KEY_REFUSED, 402: AccountRefusal.CREDITS_EXHAUSTED}


def account_refusal_of(error: Exception) -> AccountRefusal | None:
    """The account refusal ``error`` is, if it is one. OpenRouter's SDK puts the HTTP status of a
    refused call on its error as ``status_code``."""
    status = getattr(error, "status_code", None)
    return _ACCOUNT_REFUSALS.get(status) if isinstance(status, int) else None


class LLMStepError(Exception):
    """A step failed on every attempt.

    ``costs`` holds the cost of each attempt that returned a message: those calls were billed
    even though the step produced nothing, so callers must still count them.
    """

    def __init__(self, step: str, cause: Exception, costs: list[StepCost] | None = None) -> None:
        super().__init__(f"LLM step '{step}' failed: {cause}")
        self.step = step
        self.cause = cause
        self.costs = list(costs or [])

    @property
    def account_refusal(self) -> AccountRefusal | None:
        """Why OpenRouter refused the app's account at the last attempt, if it did."""
        return account_refusal_of(self.cause)


class LLMClient(Protocol):
    """What the steps call the models through: one structured call per step, which raises
    `LLMStepError` once every attempt failed."""

    def invoke_structured[T: BaseModel](
        self,
        step: str,
        schema: type[T],
        messages: list[BaseMessage],
        metadata: dict[str, Any] | None = None,
    ) -> StructuredCallResult[T]: ...


class _ChatOpenRouterWithoutProxy(ChatOpenRouter):
    """LangChain's OpenRouter chat model, its HTTP clients built with the environment's proxies
    ignored.

    ChatOpenRouter builds its httpx clients trusting the environment, so a proxy it names
    (`HTTPS_PROXY`, `ALL_PROXY`) would carry every model call; `HTTP_PROXY` is the sources' paid
    fallback, reached on purpose only (AGENTS.md), and a model call never goes through a proxy.
    Its clients carry the two headers that name the app, and it keeps the timeout and a base URL
    the environment gives (`OPENROUTER_API_BASE`); the app sets none of the other options
    ChatOpenRouter's own client reads (other headers, categories, retries).
    """

    def _build_client(self) -> Any:
        if self.openrouter_api_key is None:  # checked by ChatOpenRouter before it builds this
            raise ValueError("OPENROUTER_API_KEY must be set.")
        headers = {
            name: value
            for name, value in (("HTTP-Referer", self.app_url), ("X-Title", self.app_title))
            if value
        }
        return openrouter.OpenRouter(
            api_key=self.openrouter_api_key.get_secret_value(),
            server_url=self.openrouter_api_base,
            client=httpx.Client(headers=headers, follow_redirects=True, trust_env=False),
            async_client=httpx.AsyncClient(headers=headers, follow_redirects=True, trust_env=False),
            timeout_ms=self.request_timeout,
        )


def build_chat_model(spec: ModelSpec) -> BaseChatModel:
    """Build the chat model for ``spec``, at temperature 0, its calls never through a proxy.

    No SDK-level retries, so that ``RoutedLLMClient`` (retry, then fallback) is the single retry
    layer, and a timeout that ends a silent call, which would block a parallel branch (each call's
    output cap, set by the step, bounds one that keeps generating). Every call
    goes only to providers that keep nothing of it and never train on it (offer text, the profile,
    a LinkedIn PDF's text: docs/privacy.md); OpenRouter refuses a call to a model that has none,
    which the Settings page's list leaves out (`llm/openrouter_catalog.py`), as does the benchmark's
    (`evals/benchmark-models.yaml`). A model asked for a
    JSON-schema format goes only to the providers that honour it: OpenRouter may otherwise route
    it to one that ignores the format, whose answer the parser refuses after it was billed.
    """
    provider: dict[str, Any] = {"data_collection": "deny", "zdr": True}
    if spec.structured_output == "json_schema":
        provider["require_parameters"] = True
    return _ChatOpenRouterWithoutProxy(
        model_name=spec.model,
        temperature=0,
        max_retries=0,
        # ChatOpenRouter takes its timeout in milliseconds.
        timeout=round(TIMEOUT_SECONDS * 1000),
        app_title=APP_TITLE,
        app_url=APP_URL,
        openrouter_provider=provider,
    )


def _model_and_parser(
    structured: Runnable[Any, Any], model: str
) -> tuple[Runnable[Any, Any], Runnable[Any, Any]]:
    """The model bound to the schema and its parser, which `with_structured_output` chains.

    That chain's shape is not part of LangChain's documented interface: a release that changes it
    fails here, before the call, rather than in the parser after each billed one.
    """
    if (
        isinstance(structured, RunnableSequence)
        and len(structured.steps) == 2
        and isinstance(structured.last, BaseOutputParser)
    ):
        return structured.first, structured.last
    raise TypeError(
        f"the structured output of {model} is not a model then its parser "
        f"({type(structured).__name__}): the LangChain release changed it"
    )


def _attempt_failure_for_log(error: Exception) -> str:
    """The error of a failed attempt as one short line for the logs: its type, then the start of
    its first line, except for a parser's or a schema's error, which quotes the model's answer (an
    imported identity, offer text): that answer stays out of the logs. Only the first line is
    kept, so a message cannot split a log line or forge another."""
    name = type(error).__name__
    if isinstance(error, OutputParserException | ValidationError):
        return name
    lines = str(error).strip().splitlines()
    return f"{name}: {lines[0][:_LOGGED_ERROR_CHARS]}" if lines else name


def _log_failed_attempt(
    step: str, attempt: str, model: str, metadata: dict[str, Any], error: Exception
) -> None:
    """Log one failed attempt of a step. Inside a run, the line is one of the run's (`run <id>:`,
    docs/deployment.md) and names the offer."""
    run = f"run {metadata['run_id']}: " if metadata.get("run_id") else ""
    offer = f" for offer {metadata['offer_id']}" if metadata.get("offer_id") else ""
    # A timeout is told apart: OpenRouter bills the call all the same, and its cost, sent only
    # with the answer, is missing from the run's.
    failure = (
        f"timed out after {TIMEOUT_SECONDS:.0f} s, billed by OpenRouter but not counted"
        if isinstance(error, httpx.TimeoutException)
        else _attempt_failure_for_log(error)
    )
    logger.warning(
        "%sLLM step %s%s, attempt %s on %s failed: %s",
        run,
        step,
        offer,
        attempt,
        model,
        failure,
    )


def _attach_cost_to_current_span(cost: StepCost) -> None:
    """Record the step's total cost on the current LangSmith run, if tracing is on.

    Only the cost is sent, not the tokens: the child LLM runs already carry the tokens, and
    sending both on the parent span would count them twice in LangSmith's aggregates.
    """
    run = get_current_run_tree()
    if run is None or cost.cost_usd is None:
        return
    run.set(usage_metadata={"total_cost": cost.cost_usd})


class RoutedLLMClient:
    """`LLMClient` routing each step to its model of the settings, with retry and fallback."""

    def __init__(
        self,
        models: Mapping[str, StepModelConfig],
        builder: Callable[[ModelSpec], BaseChatModel] = build_chat_model,
    ) -> None:
        self._models = models
        self._builder = builder
        self._cache: dict[str, BaseChatModel] = {}
        self._cache_lock = threading.Lock()

    def _chat_model_for(self, spec: ModelSpec) -> BaseChatModel:
        key = spec.model_dump_json()
        # LangGraph runs steps from parallel threads: check-and-build must be atomic.
        with self._cache_lock:
            if key not in self._cache:
                self._cache[key] = self._builder(spec)
            return self._cache[key]

    def invoke_structured[T: BaseModel](
        self,
        step: str,
        schema: type[T],
        messages: list[BaseMessage],
        metadata: dict[str, Any] | None = None,
    ) -> StructuredCallResult[T]:
        """Call the step's model for a `schema` instance: retry once, then try the fallback; once
        OpenRouter refuses the app's key, no other attempt is made."""
        if step not in self._models:
            raise KeyError(f"Unknown LLM step '{step}'; known steps: {sorted(self._models)}")
        config = self._models[step]
        # Strip the fallback so steps sharing a primary model share one cached instance.
        primary = ModelSpec(**config.model_dump(exclude={"fallback"}))
        attempts = [primary] * _PRIMARY_ATTEMPTS
        if config.fallback is not None:
            attempts.append(config.fallback)

        # Only runs are traced: a call outside one (keyword generation, the model benchmark, the
        # tests) has no current span, so it runs with tracing off and LangSmith holds runs only.
        if get_current_run_tree() is None:
            with tracing_context(enabled=False):
                return self._invoke_with_fallback(step, attempts, schema, messages, metadata)

        # One LangSmith span per step call (all attempts), carrying the step's cost. LangSmith
        # only prices LLM runs from token counts, while OpenRouter reports the real cost of a call
        # outside the usage metadata, so the span is where that cost is attached (documented
        # "send costs for any run types").
        traced = traceable(
            run_type="chain",
            name=step,
            tags=[f"step:{step}"],
            metadata=metadata or {},
            process_inputs=lambda _: {"step": step, "schema": schema.__name__},
        )(self._invoke_with_fallback)
        # `traceable` erases the method's type parameter: restore it for the caller.
        return cast("StructuredCallResult[T]", traced(step, attempts, schema, messages, metadata))

    def _invoke_with_fallback[T: BaseModel](
        self,
        step: str,
        attempts: list[ModelSpec],
        schema: type[T],
        messages: list[BaseMessage],
        metadata: dict[str, Any] | None,
    ) -> StructuredCallResult[T]:
        # Failed attempts are billed too, so every attempt that returned a message is tracked.
        costs: list[StepCost] = []
        last_error: Exception = RuntimeError("no attempt made")
        for number, spec in enumerate(attempts, 1):
            # The call is named after its model, under the step's span: a fallback shows as such.
            run_config: RunnableConfig = {
                "run_name": spec.model,
                "metadata": metadata or {},
                "tags": [f"step:{step}"],
            }
            try:
                parsed = self._invoke_once(step, spec, schema, messages, run_config, costs)
            except Exception as exc:
                # Only the last error reaches the caller: the logs keep each one.
                attempt = f"{number} of {len(attempts)}"
                _log_failed_attempt(step, attempt, spec.model, metadata or {}, exc)
                last_error = exc
                # The same key would be refused again, whatever the model.
                if account_refusal_of(exc) is AccountRefusal.KEY_REFUSED:
                    break
                continue
            total = sum_step_costs(spec, costs)
            _attach_cost_to_current_span(total)
            return StructuredCallResult[T](parsed=parsed, cost=total)
        if costs:
            _attach_cost_to_current_span(sum_step_costs(attempts[-1], costs))
        raise LLMStepError(step, last_error, costs) from last_error

    def _invoke_once[T: BaseModel](
        self,
        step: str,
        spec: ModelSpec,
        schema: type[T],
        messages: list[BaseMessage],
        run_config: RunnableConfig,
        costs: list[StepCost],
    ) -> T:
        # The structured-output chain is the model bound to the schema, then its parser. Run as
        # one chain, it traces about ten nested runs per call; run apart, only the model call is
        # traced, and the parser, plain code, runs untraced.
        structured = self._chat_model_for(spec).with_structured_output(
            schema, method=spec.structured_output
        )
        model, parser = _model_and_parser(structured, spec.model)
        cap = MAX_OUTPUT_TOKENS_BY_STEP[step]
        # An uncapped step sends no `max_tokens`, so the model's own limit applies.
        raw = model.invoke(
            messages, config=run_config, **({} if cap is None else {"max_tokens": cap})
        )
        message = raw if isinstance(raw, AIMessage) else AIMessage("")
        costs.append(step_cost_from_message(step, spec, message))
        # A cut answer is never parsed: LangChain's JSON parser closes an unfinished string, so
        # the start of a runaway's last field would pass for a whole answer.
        if message.response_metadata.get("finish_reason") == "length":
            limit = "the model's own output limit" if cap is None else f"the step's {cap} tokens"
            raise ValueError(f"answer cut at {limit}")
        with tracing_context(enabled=False):
            parsed = parser.invoke(raw)
        if not isinstance(parsed, schema):
            raise ValueError(f"model returned no parsed {schema.__name__}")
        return parsed
