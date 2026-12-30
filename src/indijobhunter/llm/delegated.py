"""An `LLMClient` whose calls another model answers: the model of the conversation that drives the
MCP server (`mcp_server/`), instead of a model the app pays for.

Each call of a step becomes a judgement waiting in a `JudgementQueue`: the step's thread blocks
until an answer comes, as it would wait for OpenRouter. The conversation, or the workers it
starts, take the judgements in batches (`claim`), each batch on a lease, and give the answers
back (`submit`); each answer is checked against the step's own schema, so a step receives what a
model it called would have returned. The run's graph does not change: the same steps, prompts and
code filters, the same funnel.

A batch holds judgements of one step that share their instructions (the prompt's system part,
the same for every call of a step in a run, `analysis/prompting.py`), sent once, then each call's
own part: what a worker reads stays near what one call would cost it. A lease that ends without
its answers puts its judgements back in the queue, so a worker that stopped halfway loses nothing;
a judgement nobody answered in time fails as a model call that never answered does
(`LLMStepError`), which the run reports on its offer.
"""

import itertools
import json
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import BaseMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMStepError, StructuredCallResult

# What a run's summary names as the model of a delegated step: the server never knows which model
# answered, and nothing was billed to the app.
DELEGATED_MODEL = "conversation"
# How long a worker holds a batch before its judgements go back to the queue: a batch's
# reading and writing on a slow model (one took under a minute on a light model, 2026-12-30).
LEASE_SECONDS = 300.0
# How long a judgement waits for an answer, from when it was asked, before it fails: long enough
# for the conversation to start its workers, short enough that a run nobody answers ends.
ANSWER_TIMEOUT_SECONDS = 1800.0
# A judgement given out this many times without an answer fails at once: its batch is what a
# worker cannot answer.
MAX_CLAIMS = 3
# The size of a batch, as what a worker reads: its items' text under 10,000 tokens (the size past
# which Claude Code warns of a large tool result) for French text, about 3 characters a token,
# with the instructions sent once beside it; and at most this many items.
MAX_BATCH_CHARS = 28_000
MAX_BATCH_ITEMS = 15


class JudgementAnswerError(ValueError):
    """An answer the queue refused: unknown judgement, a lease that ended, or a wrong shape."""


@dataclass
class Judgement:
    """One call of a step, waiting for its answer."""

    judgement_id: str
    step: str
    schema: type[BaseModel]
    instructions: str  # the system part, shared by the calls of the step
    request: str  # the call's own part: the offer
    offer_id: str | None
    asked_at: float
    claim_id: str | None = None
    lease_ends: float = 0.0
    claims: int = 0
    answer: BaseModel | None = None
    failure: str | None = None
    done: threading.Event = field(default_factory=threading.Event)


@dataclass(frozen=True)
class JudgementBatch:
    """Judgements of one step given to one worker, with their shared instructions and the JSON
    schema each answer follows."""

    claim_id: str
    step: str
    instructions: str
    answer_schema: dict[str, Any]
    items: list[tuple[str, str]]  # (judgement id, request)
    lease_seconds: float


@dataclass(frozen=True)
class SubmitOutcome:
    """What the queue did with a batch's answers: those accepted, and why each other was
    refused (its judgement stays on the worker's lease, to answer again)."""

    accepted: list[str]
    refused: dict[str, str]
    left_in_batch: list[str]


def _split_messages(messages: Sequence[BaseMessage]) -> tuple[str, str]:
    """The prompt's system part and the rest, as text: every prompt of a step is one system
    message, then one human message (`analysis/prompting.py`)."""
    system = "\n\n".join(str(m.content) for m in messages if isinstance(m, SystemMessage))
    rest = "\n\n".join(str(m.content) for m in messages if not isinstance(m, SystemMessage))
    return system, rest


class JudgementQueue:
    """The calls of a run's steps waiting for the conversation's answers, shared by the threads of
    the run's branches (which ask) and the server's tools (which claim and submit)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._condition = threading.Condition()
        self._waiting: dict[str, Judgement] = {}  # asked, not answered nor failed
        self._ids = itertools.count(1)
        self._closed: str | None = None
        self.answered = 0
        self.failed = 0

    # The run's side ----------------------------------------------------------------------

    def ask[T: BaseModel](
        self,
        step: str,
        schema: type[T],
        messages: Sequence[BaseMessage],
        metadata: dict[str, Any] | None = None,
        timeout: float = ANSWER_TIMEOUT_SECONDS,
    ) -> T:
        """Queue one call and wait for its answer; `LLMStepError` once it failed or timed out."""
        instructions, request = _split_messages(messages)
        with self._condition:
            if self._closed is not None:
                raise LLMStepError(step, RuntimeError(self._closed))
            judgement = Judgement(
                judgement_id=f"j{next(self._ids)}",
                step=step,
                schema=schema,
                instructions=instructions,
                request=request,
                offer_id=(metadata or {}).get("offer_id"),
                asked_at=self._clock(),
            )
            self._waiting[judgement.judgement_id] = judgement
            self._condition.notify_all()
        if not judgement.done.wait(timeout):
            self._fail(judgement, f"no answer within {timeout / 60:.0f} minutes")
        if judgement.answer is None:
            raise LLMStepError(step, RuntimeError(judgement.failure or "no answer"))
        if not isinstance(judgement.answer, schema):  # checked at submit; for the type checker
            raise LLMStepError(step, TypeError(f"answer is not a {schema.__name__}"))
        return judgement.answer

    def close(self, reason: str) -> None:
        """End the queue: every judgement still waiting fails, and so does every new one."""
        with self._condition:
            self._closed = reason
            for judgement in list(self._waiting.values()):
                self._fail_locked(judgement, reason)
            self._condition.notify_all()

    # The conversation's side --------------------------------------------------------------

    def claim(
        self,
        steps: Sequence[str] | None = None,
        wait_seconds: float = 0.0,
        max_chars: int = MAX_BATCH_CHARS,
        max_items: int = MAX_BATCH_ITEMS,
    ) -> JudgementBatch | None:
        """Give out the oldest free judgement of `steps` (any step if None) with the others of
        its step and instructions, up to the batch's size, on one lease; wait up to
        `wait_seconds` for one, then None."""
        deadline = self._clock() + wait_seconds
        with self._condition:
            while True:
                self._release_ended_leases()
                batch = self._take_batch(steps, max_chars, max_items)
                if batch is not None or self._closed is not None:
                    return batch
                left = deadline - self._clock()
                if left <= 0:
                    return None
                self._condition.wait(min(left, 5.0))

    def submit(self, claim_id: str, answers: dict[str, Any]) -> SubmitOutcome:
        """Check each answer of a batch against its step's schema and hand the valid ones to the
        steps waiting for them; an answer may be a JSON object or its text."""
        accepted: list[str] = []
        refused: dict[str, str] = {}
        with self._condition:
            self._release_ended_leases()
            for judgement_id, raw in answers.items():
                judgement = self._waiting.get(judgement_id)
                if judgement is None or judgement.claim_id != claim_id:
                    refused[judgement_id] = (
                        "not in this batch any more: answered already, failed, or its lease "
                        "ended and it went back to the queue"
                    )
                    continue
                try:
                    value = json.loads(raw) if isinstance(raw, str) else raw
                    answer = judgement.schema.model_validate(value)
                except (ValidationError, json.JSONDecodeError) as error:
                    refused[judgement_id] = _answer_problem(error)
                    continue
                judgement.answer = answer
                del self._waiting[judgement_id]
                self.answered += 1
                judgement.done.set()
                accepted.append(judgement_id)
            left = sorted(j.judgement_id for j in self._waiting.values() if j.claim_id == claim_id)
            self._condition.notify_all()
        return SubmitOutcome(accepted=accepted, refused=refused, left_in_batch=left)

    def waiting_by_step(self) -> dict[str, int]:
        """The judgements not answered yet, per step, claimed or not."""
        with self._condition:
            counts: dict[str, int] = {}
            for judgement in self._waiting.values():
                counts[judgement.step] = counts.get(judgement.step, 0) + 1
            return dict(sorted(counts.items()))

    # Inside the lock ------------------------------------------------------------------------

    def _take_batch(
        self, steps: Sequence[str] | None, max_chars: int, max_items: int
    ) -> JudgementBatch | None:
        free = [
            j
            for j in self._waiting.values()
            if j.claim_id is None and (steps is None or j.step in steps)
        ]
        if not free:
            return None
        first = min(free, key=lambda j: j.asked_at)
        chosen: list[Judgement] = []
        size = len(first.instructions)
        for judgement in sorted(free, key=lambda j: j.asked_at):
            same = judgement.step == first.step and judgement.instructions == first.instructions
            if not same:
                continue
            # The first always goes, however long: a batch of one is still answerable.
            if chosen and (len(chosen) >= max_items or size + len(judgement.request) > max_chars):
                break
            chosen.append(judgement)
            size += len(judgement.request)
        claim_id = f"c{next(self._ids)}"
        lease_ends = self._clock() + LEASE_SECONDS
        for judgement in chosen:
            judgement.claim_id = claim_id
            judgement.lease_ends = lease_ends
            judgement.claims += 1
        return JudgementBatch(
            claim_id=claim_id,
            step=first.step,
            instructions=first.instructions,
            answer_schema=first.schema.model_json_schema(),
            items=[(j.judgement_id, j.request) for j in chosen],
            lease_seconds=LEASE_SECONDS,
        )

    def _release_ended_leases(self) -> None:
        now = self._clock()
        for judgement in list(self._waiting.values()):
            if judgement.claim_id is None or judgement.lease_ends > now:
                continue
            if judgement.claims >= MAX_CLAIMS:
                self._fail_locked(judgement, f"given out {MAX_CLAIMS} times without an answer")
            else:
                judgement.claim_id = None

    def _fail(self, judgement: Judgement, reason: str) -> None:
        with self._condition:
            self._fail_locked(judgement, reason)

    def _fail_locked(self, judgement: Judgement, reason: str) -> None:
        if judgement.done.is_set():
            return
        judgement.failure = reason
        self._waiting.pop(judgement.judgement_id, None)
        self.failed += 1
        judgement.done.set()


def _answer_problem(error: ValidationError | json.JSONDecodeError) -> str:
    """Why an answer does not fit, in a line per problem, for the worker to correct it."""
    if isinstance(error, json.JSONDecodeError):
        return f"not valid JSON: {error.msg}"
    return "; ".join(
        f"{'.'.join(str(p) for p in problem['loc']) or '(answer)'}: {problem['msg']}"
        for problem in error.errors(include_url=False)
    )


class DelegatedLLMClient:
    """`LLMClient` asking a `JudgementQueue` for each call's answer, at no cost to the app."""

    def __init__(self, queue: JudgementQueue) -> None:
        self.queue = queue

    def invoke_structured[T: BaseModel](
        self,
        step: str,
        schema: type[T],
        messages: list[BaseMessage],
        metadata: dict[str, Any] | None = None,
    ) -> StructuredCallResult[T]:
        parsed = self.queue.ask(step, schema, messages, metadata)
        cost = StepCost(step=step, model=DELEGATED_MODEL, cost_usd=0.0)
        return StructuredCallResult[T](parsed=parsed, cost=cost)
