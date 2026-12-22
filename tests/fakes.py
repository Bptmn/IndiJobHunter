"""Shared test doubles. Keep imports light: this module is used by most test files."""

import re
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from typing import Any

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from indijobhunter.analysis.criteria import SCORING_CRITERIA
from indijobhunter.analysis.relevance import RelevanceOutput
from indijobhunter.analysis.scoring import (
    CriteriaRatingOutput,
    CriterionRating,
)
from indijobhunter.config.profile import Profile
from indijobhunter.domain.items import (
    ExtractedOffer,
    OfferCandidate,
    RawItem,
    RemotePolicy,
    WorkMode,
)
from indijobhunter.domain.output import Event, OfferEvent, RunSummary
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMClient, LLMStepError, StructuredCallResult
from indijobhunter.sources.base import FetchResult, SearchRequest, SearchScope

Handler = Callable[[type[BaseModel], list[BaseMessage]], BaseModel]


class ScriptedLLM(LLMClient):
    """LLMClient that answers each step from a handler, without any network call."""

    def __init__(self, handlers: dict[str, Handler], cost_usd: float = 0.001) -> None:
        self.handlers = handlers
        self.cost_usd = cost_usd
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.calls_messages: list[list[BaseMessage]] = []

    def invoke_structured[T: BaseModel](
        self,
        step: str,
        schema: type[T],
        messages: list[BaseMessage],
        metadata: dict[str, Any] | None = None,
    ) -> StructuredCallResult[T]:
        self.calls.append((step, metadata or {}))
        self.calls_messages.append(list(messages))
        handler = self.handlers.get(step)
        if handler is None:
            raise LLMStepError(step, KeyError(f"no scripted handler for step '{step}'"))
        parsed = handler(schema, messages)
        cost = StepCost(step=step, model="scripted", cost_usd=self.cost_usd)
        return StructuredCallResult[T](parsed=parsed, cost=cost)


class FakeSource:
    """In-memory `Source`: returns the items published after `since`, or raises `error`.

    `new_cursor` is `cursor` when given, else the newest returned item date (None if none).
    `details` maps a native id to the text `fetch_offer_details` completes that offer with.
    """

    def __init__(
        self,
        name: str,
        items: list[RawItem] | None = None,
        error: Exception | None = None,
        cursor: datetime | None = None,
        supports_keywords: bool = False,
        truncated: bool = False,
        details: dict[str, str] | None = None,
        details_error: Exception | None = None,
        reads_details_of_every_offer: bool = False,
    ) -> None:
        self.reads_details_of_every_offer = reads_details_of_every_offer
        # Detail pages by native id: `fetch_offer_details` replaces the text with them.
        self.details = dict(details or {})
        self.details_error = details_error
        self.detail_calls: list[str] = []
        self.truncated = truncated
        self.name = name
        self.supports_keywords = supports_keywords
        self.items = list(items or [])
        self.error = error
        self.cursor = cursor
        self.fetch_calls: list[datetime] = []
        self.fetch_keywords: list[list[str] | None] = []
        self.fetch_scopes: list[SearchScope] = []
        self.closed = False

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        since = request.since
        self.fetch_calls.append(since)
        # The graph only hands keywords to sources that search with them.
        self.fetch_keywords.append(list(request.keywords) if self.supports_keywords else None)
        self.fetch_scopes.append(request.scope)
        if self.error is not None:
            raise self.error
        items = [item for item in self.items if item.published_at > since]
        newest = max((item.published_at for item in items), default=None)
        return FetchResult(items=items, new_cursor=self.cursor or newest, truncated=self.truncated)

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        self.detail_calls.append(offer.native_id)
        if self.details_error is not None:
            raise self.details_error
        if offer.native_id not in self.details:
            return offer
        return offer.model_copy(
            update={"text": self.details[offer.native_id], "has_full_details": True}
        )

    def close(self) -> None:
        self.closed = True


class FakeSink:
    """`Sink` that records what it receives, or fails on every emit when `fail` is set."""

    name = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.emitted: list[tuple[list[Event], RunSummary]] = []
        self.handed_out: list[OfferEvent] = []  # offers given while the run went

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        if self.fail:
            raise RuntimeError("sink unavailable")
        self.emitted.append((list(events), summary))

    def emit_offer(self, event: OfferEvent) -> None:
        if self.fail:
            raise RuntimeError("sink unavailable")
        self.handed_out.append(event)


_TITLE_RE = re.compile(r"^Title: (.*)$", re.MULTILINE)


def _human(messages: list[BaseMessage]) -> str:
    return str(messages[-1].content)


def _title(messages: list[BaseMessage]) -> str:
    match = _TITLE_RE.search(_human(messages))
    return match.group(1).strip() if match else ""


def keyword_hits(result: FetchResult) -> dict[str, int]:
    """How many of a collection's items each keyword found (absent: none)."""
    return dict(Counter(keyword for item in result.items for keyword in item.keywords))


REALISTIC_KEYWORDS = ["agents IA", "RAG", "LangGraph"]  # a keywords file, for graph tests


def realistic_llm(profile: Profile) -> ScriptedLLM:
    """ScriptedLLM whose answers depend on keywords of the offer title.

    - relevance: "Support" in the title rates 1, anything else 8;
    - extract: "Hybride Paris" gives hybrid; anything else full remote;
    - score: "Agents" in the title rates every criterion 10, anything else 5.
    """
    rated_ids = [criterion.id for criterion in SCORING_CRITERIA]

    def relevance(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        rating = 1 if "Support" in _title(messages) else 8
        return RelevanceOutput(rating=rating, reason="keyword rule")

    def extract(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        if "Hybride Paris" in _title(messages):
            work_mode = WorkMode(remote_policy=RemotePolicy.HYBRID)
        else:
            work_mode = WorkMode(remote_policy=RemotePolicy.FULL_REMOTE)
        return ExtractedOffer(language="fr", work_mode=work_mode)

    def score(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        rating = 10 if "Agents" in _title(messages) else 5
        return CriteriaRatingOutput(
            ratings=[
                CriterionRating(criterion_id=i, rating=rating, explanation="keyword rule")
                for i in rated_ids
            ],
            justification="Rated by keyword.",
        )

    return ScriptedLLM(
        {
            "relevance": relevance,
            "extract": extract,
            "score": score,
        }
    )
