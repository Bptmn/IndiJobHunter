"""Assembly of the run graph.

START -> summarize_triage -> plan_collection -> [Send] collect_offers -> pre_filter_offers
      -> [Send] analyse_offer -> emit_and_commit -> END

analyse_offer, one offer's own way: rate_relevance -> fetch_offer_details -> qualify_offer,
ending where a step excludes the offer.

Each `[Send]` fans out one branch per source or offer; the following node is the fan-in
barrier and runs once, after every branch of the step has finished. An offer's branch is a graph
of its own (`build_offer_graph`), so its steps follow one another without waiting for the other
offers': only the collection, whose duplicates span the sources, waits for every source. Every
node does real work: there is no empty barrier node. The parameters (profile, keywords, sources,
settings) are not a node: they come with the run context, built by the runner. The user's recent
triage comes with them, and `summarize_triage` sums it up for the score.

The module also opens the run's LangSmith trace (`start_run_trace`), which holds the whole run,
gives the graph's invocation config, and says what the run's checkpoints hold: the types they
may contain (`checkpointed_types`) and a fingerprint of their shape (`state_version`), so that a
process reads only checkpoints its own code wrote the shape of.
"""

import hashlib
import json
from enum import Enum
from functools import cache
from typing import Annotated, Any, cast, get_args, get_origin, get_type_hints, is_typeddict
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph._internal._constants import CONF, CONFIG_KEY_DURABILITY
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore
from langgraph.types import Send
from langsmith import Client, trace, uuid7
from langsmith.run_helpers import get_tracing_context
from langsmith.utils import tracing_is_enabled
from pydantic import BaseModel, TypeAdapter

from indijobhunter.graph import nodes
from indijobhunter.graph.state import (
    CollectPayload,
    OfferOutcome,
    OfferPayload,
    OfferState,
    RunContext,
    RunState,
)

# Branches going at once: the sources, and the offers on their way. They wait on the network (a
# model's answer, a site's page) rather than work, so many go at once: a run of 300 offers rates
# them in about 30 seconds instead of 2 minutes at 8. An offer waiting for its site's next page
# holds one of them, so the offers that need no page are sent first (`send_offers_to_analyse`):
# those listed in full, but Upwork's, whose places for candidates each ask for a request.
MAX_CONCURRENCY = 32
# The node of an offer's own way, whose steps the runner follows inside each branch.
OFFER_NODE = "analyse_offer"
# The name of the offer's graph in the run's trace, under the offer's line (LangGraph's default
# names every offer's alike, "LangGraph").
OFFER_GRAPH_NAME = "offer_graph"


def build_offer_graph() -> StateGraph[OfferState, RunContext, OfferPayload, OfferOutcome]:
    """The uncompiled graph of one offer's way: relevance, its detail page, qualification."""
    graph = StateGraph(
        OfferState, context_schema=RunContext, input_schema=OfferPayload, output_schema=OfferOutcome
    )
    graph.add_node("rate_relevance", nodes.rate_relevance)
    graph.add_node("fetch_offer_details", nodes.fetch_offer_details)
    graph.add_node("qualify_offer", nodes.qualify_offer)
    graph.add_edge(START, "rate_relevance")
    graph.add_conditional_edges(
        "rate_relevance", nodes.after_relevance, ["fetch_offer_details", END]
    )
    graph.add_edge("fetch_offer_details", "qualify_offer")
    graph.add_edge("qualify_offer", END)
    return graph


@cache
def _offer_graph() -> CompiledStateGraph[OfferState, RunContext, OfferPayload, OfferOutcome]:
    """An offer's way, compiled without checkpoints of its own: a run taken up after a restart
    starts the offers it had not finished again from their relevance (a model call), as it does
    any branch."""
    return build_offer_graph().compile(checkpointer=False)


def analyse_offer(state: OfferPayload, config: RunnableConfig) -> OfferOutcome:
    """One offer's own way, as a branch of the run: its steps are streamed with the run's.

    The way is run from a node rather than set as the node itself, so that it does not inherit
    the run's durability. A run with checkpoints writes each step's before the next one starts
    ("sync", `runner.py`), and LangGraph hands that choice down in the configuration: a graph
    compiled with `checkpointer=False` and invoked from a node of a parent streamed with
    `durability="sync"` then waits, after each step, for a checkpoint it never writes, and fails
    with `AttributeError: 'SyncPregelLoop' object has no attribute '_put_checkpoint_fut'`
    (langgraph 1.2.24, `pregel/main.py`). So the choice is removed from the configuration, and
    the way runs with the default, which waits for none. The public alternative,
    `invoke(..., durability="exit")`, runs too, but LangGraph warns at each call of every offer
    that durability has no effect without a checkpointer, and silencing that warning would hide
    it where it means something. The key is LangGraph's own, private: a version that renames it
    fails here at import, and one that hands the choice down otherwise fails
    `tests/test_run_resume.py`; once a release fixes the wait, this goes.
    """
    configurable = {
        key: value for key, value in config.get(CONF, {}).items() if key != CONFIG_KEY_DURABILITY
    }
    # In the run's trace, this node's run is the offer's own line, which holds its whole way.
    nodes.name_offer_run(state["offer_id"], state["candidate"])
    way: RunnableConfig = {**config, CONF: configurable, "run_name": OFFER_GRAPH_NAME}
    outcome = cast("OfferOutcome", _offer_graph().invoke(state, way))
    nodes.record_offer_verdict(next(iter(outcome.get("results", [])), None))
    return outcome


def build_run_graph() -> StateGraph[RunState, RunContext, RunState, RunState]:
    """The uncompiled run graph: nodes, `Send` fan-outs and their barriers."""
    graph = StateGraph(RunState, context_schema=RunContext)
    # Nodes reached through `Send` receive their branch's payload, declared as input schema.
    graph.add_node("summarize_triage", nodes.summarize_triage)
    graph.add_node("plan_collection", nodes.plan_collection)
    graph.add_node("collect_offers", nodes.collect_offers, input_schema=CollectPayload)
    graph.add_node("pre_filter_offers", nodes.pre_filter_offers)
    graph.add_node(OFFER_NODE, analyse_offer, input_schema=OfferPayload)
    graph.add_node("emit_and_commit", nodes.emit_and_commit)

    graph.add_edge(START, "summarize_triage")
    graph.add_edge("summarize_triage", "plan_collection")
    graph.add_conditional_edges(
        "plan_collection", nodes.send_to_sources, ["collect_offers", "pre_filter_offers"]
    )
    graph.add_edge("collect_offers", "pre_filter_offers")
    graph.add_conditional_edges(
        "pre_filter_offers", nodes.send_offers_to_analyse, [OFFER_NODE, "emit_and_commit"]
    )
    graph.add_edge(OFFER_NODE, "emit_and_commit")
    graph.add_edge("emit_and_commit", END)
    return graph


def compile_run_graph(
    store: BaseStore, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledStateGraph[RunState, RunContext, RunState, RunState]:
    """Compile the run graph with its memory and, when given, its checkpoints: LangGraph saves the
    state after each step and each branch as it ends, so a run that paused for a restart, or whose
    process died, is taken up from where it was (docs/run-graph.md, "Pausing and resuming")."""
    return build_run_graph().compile(store=store, checkpointer=checkpointer)


# What a run's checkpoints hold: the state, the payloads of the branches waiting to run, and the
# graph they belong to.
_CHECKPOINTED = {
    "state": RunState,
    "collect_offers": CollectPayload,
    OFFER_NODE: OfferPayload,
}
# The key of the checkpoints' metadata that holds `state_version`.
STATE_VERSION_KEY = "state_version"


@cache
def state_version() -> str:
    """A fingerprint of the shape of a run's checkpoints: the schemas of the state and of the
    branches' payloads, and the graph's nodes. A process whose code changed it does not take up
    an older run's checkpoints, whose content would no longer fit: that run starts again."""
    shape = {
        "schemas": {name: TypeAdapter(hint).json_schema() for name, hint in _CHECKPOINTED.items()},
        "nodes": sorted(build_run_graph().nodes),
        "offer_nodes": sorted(build_offer_graph().nodes),
    }
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()[:16]


@cache
def checkpointed_types() -> frozenset[type]:
    """The project's models and enums a run's checkpoints may hold, at any depth: the only ones
    their reader rebuilds (LangGraph refuses the others), so a checkpoint can never make the
    process build an object of another type."""
    found: set[type] = set()

    def visit(hint: Any) -> None:
        if get_origin(hint) is not None:  # list[...], dict[...], X | None, Annotated, Literal
            for argument in get_args(hint):
                visit(argument)
        elif is_typeddict(hint):
            for field_hint in get_type_hints(hint, include_extras=True).values():
                visit(field_hint)
        elif isinstance(hint, type) and hint not in found:
            if issubclass(hint, BaseModel):
                found.add(hint)
                for field in hint.model_fields.values():
                    visit(field.annotation)
            elif issubclass(hint, Enum):
                found.add(hint)

    for hint in _CHECKPOINTED.values():
        visit(hint)
    return frozenset(found)


RUN_NAME = "indijobhunter.run"
GRAPH_NAME = "run_graph"


def _state_list_fields() -> frozenset[str]:
    """The fields of the run's state and of an offer's that hold a list, read from their
    annotations so a new one is covered too."""
    lists: set[str] = set()
    for state in (RunState, OfferState):
        for name, hint in get_type_hints(state, include_extras=True).items():
            if get_origin(hint) is Annotated:
                hint = get_args(hint)[0]
            if get_origin(hint) is list:
                lists.add(name)
    return frozenset(lists)


# LangGraph records every node's and router's input and output, and the graph's final values, so
# the run's trace would carry every collected offer, text included, again at each step (tens of
# megabytes a run). The trace keeps the length of the state's lists instead.
_STATE_LISTS = _state_list_fields()
# What a step of an offer's way returns, the offer as it passed it on (relevant, completed by its
# page) or final with its verdict and reasons: the only place an excluded offer's verdict, or the
# page a step read, can be read later, as only qualified offers are stored.
_BRANCH_OUTCOMES = frozenset({"relevant", "to_qualify", "results"})


def _as_reference(candidate: Any) -> Any:
    """An offer as its id and title only, for a step that reads it again after it was recorded."""
    if isinstance(candidate, dict):
        return {"candidate_id": candidate.get("candidate_id"), "title": candidate.get("title")}
    return {
        "candidate_id": getattr(candidate, "candidate_id", None),
        "title": getattr(candidate, "title", None),
    }


def _offer_state_shortened(payload: dict[Any, Any]) -> dict[Any, Any]:
    """An offer's state as a step of its way reads it, without what its trace already holds: the
    triage summary (recorded by `summarize_triage`), and once the offer passed relevance its text
    as listed (recorded by `rate_relevance`), so each offer's text is not recorded at every step."""
    shortened = dict(payload)
    summary = shortened.get("triage_summary")
    if isinstance(summary, str):
        shortened["triage_summary"] = f"text of {len(summary)} characters"
    if "relevant" in shortened or "to_qualify" in shortened:
        shortened["candidate"] = _as_reference(shortened["candidate"])
    return shortened


def _is_branch_outcome(payload: dict[Any, Any]) -> bool:
    """Whether `payload` is what an offer's branch returns: one outcome key with its one offer."""
    if len(payload) != 1:
        return False
    key, value = next(iter(payload.items()))
    return key in _BRANCH_OUTCOMES and isinstance(value, list) and len(value) == 1


def _lists_as_lengths(payload: Any) -> Any:
    """`payload` with each list of the state, and each list of `Send` a router returns, replaced
    by its length, at any depth of its dicts; the outcome of a step of an offer's way is kept
    whole, and an offer's state read by its steps is shortened (`_offer_state_shortened`)."""
    if isinstance(payload, dict):
        if _is_branch_outcome(payload):
            return payload
        if "candidate" in payload and "triage_summary" in payload:
            payload = _offer_state_shortened(payload)
        return {
            key: f"list of {len(value)}"
            if key in _STATE_LISTS and isinstance(value, list)
            else _lists_as_lengths(value)
            for key, value in payload.items()
        }
    if isinstance(payload, list) and payload and all(isinstance(item, Send) for item in payload):
        return f"Send to {len(payload)}"
    return payload


@cache
def _client_recording_lengths() -> Client:
    """The LangSmith client of the run's trace, its every child run included (nodes, routers,
    sources, LLM calls inherit it): it records the state's lists by their length."""
    return Client(hide_inputs=_lists_as_lengths, hide_outputs=_lists_as_lengths)


def start_run_trace(
    run_id: str,
    profile_key: str,
    *,
    search_keywords: list[str],
    source_names: list[str],
    dry_run: bool,
    limit: int | None = None,
    only_sources: list[str] | None = None,
    resumed: bool = False,
    rerun: bool = False,
) -> trace:
    """The LangSmith trace of one run, which holds the whole run: its graph, each source, each
    offer's stages and their LLM calls. LangSmith counts its quota in traces, so a run is one.

    The run id is the trace's id and the trace's start is the run's (`started_at`), so a run
    finds its trace, and the run's options are its metadata. A run taken up after a restart
    (`resumed`) goes on in a trace of its own, with the run id in its metadata: the first one
    ended when the run paused, and LangSmith takes a trace's start from its first write. So does a
    run of an ended run's failed sources again (`rerun`), under that run's id.
    Untraced (tracing off), it is a context with no current span, so nothing inside it is traced
    either.
    """
    metadata: dict[str, str | int | bool] = {
        "profile_key": profile_key,
        "run_id": run_id,
        # LangSmith's Threads tab groups the traces of one run: its first, the one it goes on in
        # after a restart, and each run of its failed sources again.
        "thread_id": run_id,
        "dry_run": dry_run,
    }
    if limit is not None:
        metadata["limit"] = limit
    if only_sources:
        metadata["only_sources"] = ",".join(only_sources)
    if resumed:
        metadata["resumed"] = True
    if rerun:
        metadata["rerun"] = True
    # A client the caller set in the tracing context (the tests') is kept; untraced, none is built.
    keep_context = get_tracing_context()["client"] is not None or not tracing_is_enabled()
    client = None if keep_context else _client_recording_lengths()
    return trace(
        name=RUN_NAME,
        run_type="chain",
        run_id=uuid7() if resumed or rerun else UUID(run_id),
        inputs={"search_keywords": search_keywords, "sources": sorted(source_names)},
        tags=["indijobhunter", f"profile:{profile_key}"],
        metadata=metadata,
        client=client,
    )


def build_run_config(
    run_id: str | None = None,
    *,
    source_names: list[str] | None = None,
    search_keywords: list[str] | None = None,
    profile_fingerprint: str | None = None,
) -> RunnableConfig:
    """Invocation config of the run graph, traced under the run's trace (`start_run_trace`). With
    `run_id`, the run's checkpoints are its own thread, marked with what they fit: the code's
    `state_version`, the sources and keywords the run collects with, and the profile it judges
    with (`Profile.fingerprint`), which a redeployment (the defaults of the code) or the user (the
    settings, the keywords, the profile) may change before it is taken up."""
    config: RunnableConfig = {"run_name": GRAPH_NAME, "max_concurrency": MAX_CONCURRENCY}
    if run_id is not None:
        config["configurable"] = {"thread_id": run_id}
        # LangGraph keeps only plain values in a checkpoint's metadata: the lists go as JSON.
        config["metadata"] = {
            STATE_VERSION_KEY: state_version(),
            "sources": json.dumps(source_names or []),
            "search_keywords": json.dumps(search_keywords or [], ensure_ascii=False),
            "profile": profile_fingerprint or "",
        }
    return config
