"""The assembly: turns parameters and configuration into one run of the core.

It builds the modules (sources, model client, outputs), checks the parameters it is given, plugs
in the memory store and the run's checkpoints, runs the graph and returns the run's result,
reporting each branch of each step as it starts and finishes. The entry points (CLI, API) only
call it. Vocabulary and layers: `docs/codebase.md`.
"""

import logging
import os
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TypedDict, Unpack
from uuid import UUID

import psycopg
from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore
from langgraph.types import StreamPart
from langsmith import uuid7
from pydantic import AwareDatetime, BaseModel, Field

from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.parameter_store import FileParameterStore, RunParameters
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings, available_sources
from indijobhunter.domain.cities import city_by_id
from indijobhunter.domain.items import RemotePolicy
from indijobhunter.domain.output import (
    DEFAULT_LOOKBACK_DAYS,
    Event,
    OfferEvent,
    OfferStatus,
    QualifiedOffer,
    RunResult,
    RunSummary,
)
from indijobhunter.graph.build import (
    OFFER_NODE,
    build_run_config,
    checkpointed_types,
    compile_run_graph,
    start_run_trace,
)
from indijobhunter.graph.progress import SourceProgress
from indijobhunter.graph.state import RunContext, RunPausedError, RunState, RunStoppedError
from indijobhunter.llm.client import (
    LLMClient,
    LLMStepError,
    RoutedLLMClient,
    StructuredCallResult,
)
from indijobhunter.memory_backends import (
    hold_run_lock,
    open_checkpointer,
    open_database_store,
)
from indijobhunter.sinks import Sink, build_sinks
from indijobhunter.sources import SOURCE_REGISTRY, Source, build_sources

logger = logging.getLogger(__name__)

# How long a run taken up after a restart waits for its profile's lock: the process it comes from
# holds it until it has ended, which its deployment bounds (docs/deployment.md, "Redeploying").
RESUME_LOCK_WAIT_SECONDS = 300.0


class RunnerError(Exception):
    """A run could not start; the message is meant for the user."""


class RunNotResumableError(RunnerError):
    """A run to take up has no checkpoint left: the process it comes from ended it meanwhile
    (completed, stopped or failed it, which deleted them). Nothing is to be done, nor written."""

    def __init__(self, run_id: str) -> None:
        super().__init__(f"run {run_id} has nothing to take up: it ended where it was going")


class SinkError(Exception):
    """An output sink failed, so the run's results were not committed to memory.

    Not a `RunnerError`: its message carries the cause it wraps (a database error, say), which
    is for the logs, never for the interface."""

    def __init__(self, sink: str, cause: Exception) -> None:
        self.sink = sink
        super().__init__(f"output sink '{sink}' failed: {cause}")


@dataclass
class RunOptions:
    """How to run this pass: dry run, sources, limit, how far back it reads, a run taken up
    again (CLI and API)."""

    dry_run: bool = False
    only_sources: list[str] | None = None
    limit: int | None = None
    # How many days back a source with no cursor, or that reads its window again, reads in this
    # run: the last day, or what the user chose for a first run (the onboarding's, the inbox's fresh
    # start: `POST /runs`),
    # `MAX_LOOKBACK_DAYS` at most (`plan_collection`). The run's own: never a setting, and a run
    # taken up after a restart reads the last day, unless its checkpoints hold its plan already.
    lookback_days: int = DEFAULT_LOOKBACK_DAYS
    # Read only the lookback window, every source from `lookback_days` before the run's start,
    # whatever its cursor: the MCP server's runs, each one day's offers, however long ago the
    # last ran. Memory still sets aside the offers seen.
    window_only: bool = False
    # The run's id, when the caller names it before it starts (the API names each of its runs, so
    # the interface follows it from the click, and a run taken up keeps its own); otherwise the run
    # gets a new UUIDv7.
    run_id: str | None = None
    # Keep memory and the run's checkpoints in the database of INDIJOBHUNTER_DATABASE_URL, so that
    # a later process can take the run up after a restart: the API's runs. A CLI run has no
    # database: its memory is in RAM, dropped at its end, and it keeps no checkpoints, having
    # nothing to take it up.
    memory_in_database: bool = False
    # Take up run `run_id`, which started at `started_at` and was cut short by a restart, from its
    # checkpoints (from its beginning when they no longer fit the code, or its sources or keywords
    # changed meanwhile).
    resume: bool = False
    started_at: datetime | None = None
    # Read again `only_sources`, some of the failed sources of the ended run this summary is
    # of, under its id: the run completes it (`RunSummary.with_rerun`), reading back as far as
    # it did. Its trace is one of its own, and so is its start.
    rerun_of: RunSummary | None = None

    def __post_init__(self) -> None:
        if self.limit is not None:
            self.dry_run = True  # a limited run must never advance cursors or memory
        if self.resume:
            if self.run_id is None or self.started_at is None:
                raise ValueError("a run taken up again keeps its id and its start")
            self.memory_in_database = True
        if self.rerun_of is not None:
            if self.resume or self.dry_run or not self.only_sources:
                raise ValueError("a rerun reads some failed sources again, for good, at once")
            if self.run_id not in (None, self.rerun_of.run_id):
                raise ValueError("a rerun keeps the id of the run it completes")
            self.run_id = self.rerun_of.run_id
            self.lookback_days = self.rerun_of.lookback_days


class _GuardedSink:
    """Sink wrapper reporting any failure of the wrapped sink as a `SinkError`."""

    def __init__(self, sink: Sink) -> None:
        self._sink = sink
        self.name = sink.name

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        try:
            self._sink.emit(events, summary)
        except Exception as exc:
            raise SinkError(self.name, exc) from exc

    def emit_offer(self, event: OfferEvent) -> None:
        try:
            self._sink.emit_offer(event)
        except Exception as exc:
            raise SinkError(self.name, exc) from exc


def _settings_error(settings_path: Path, exc: ConfigError) -> ConfigError:
    """Re-attach the real settings file path to a config error raised by a registry."""
    return ConfigError(settings_path, exc.issues)


def _check_source_names(settings_path: Path, settings: Settings, only: list[str]) -> None:
    """Refuse a source asked for (`--source`) that the settings do not know or switch off: the run
    would read nothing of it, and say nothing."""
    known = set(settings.sources)
    switched_on = set(available_sources(settings))
    issues: list[ConfigIssue] = []
    for name in only:
        if name not in known:
            message = f"unknown source '{name}' (known: {sorted(known)})"
        elif name not in switched_on:
            message = f"source '{name}' is switched off in the settings (enabled: false)"
        else:
            continue
        issues.append(ConfigIssue(field="--source", message=message))
    if issues:
        raise ConfigError(settings_path, issues)


def _parse_run_id(raw: str) -> str:
    try:
        return str(UUID(raw))
    except ValueError as exc:
        raise RunnerError(f"'{raw}' is not a valid run id (expected a UUID)") from exc


OPENROUTER_KEY_VAR = "OPENROUTER_API_KEY"


def check_model_credentials(settings_path: Path) -> None:
    """Fail early, with one clear message, when OpenRouter's key, which every model call needs,
    is not set; `settings_path` locates the error."""
    if not os.environ.get(OPENROUTER_KEY_VAR):
        raise ConfigError(
            settings_path,
            [
                ConfigIssue(
                    field=OPENROUTER_KEY_VAR,
                    message="environment variable is not set (put it in .env or export it); "
                    "the models are reached through OpenRouter",
                )
            ],
        )


def check_source_and_sink_options(settings_source: Path, settings: Settings) -> None:
    """Report every unknown or invalid source and sink of the settings in one `ConfigError`.

    Building them touches no network, so this is how settings are checked before being saved.
    """
    issues: list[ConfigIssue] = []
    try:
        for source in build_sources(settings.sources):
            source.close()  # built only to check its options
    except ConfigError as exc:
        issues.extend(exc.issues)
    try:
        build_sinks(settings.sinks, settings)
    except ConfigError as exc:
        issues.extend(exc.issues)
    if issues:
        raise ConfigError(settings_source, issues)


def check_profile_for_a_run(profile: Profile) -> None:
    """What a run needs of the profile that the profile may be saved without, in one
    `ConfigError`: what the user looks for, which the LLM steps judge offers against, and the
    home area when they accept hybrid or onsite work, which places those offers, its city one the
    city table holds."""
    issues = []
    if not profile.looking_for:
        issues.append(
            ConfigIssue(field="looking_for", message="say in a few words what you look for")
        )
    on_site = {RemotePolicy.HYBRID, RemotePolicy.ONSITE} & set(profile.work_mode.accepted)
    area = profile.work_mode.home_area
    if on_site and area is None:
        issues.append(
            ConfigIssue(
                field="work_mode.home_area",
                message="name the city you would go to work from, for hybrid or onsite work",
            )
        )
    elif on_site and area is not None and city_by_id(area.city_id) is None:
        issues.append(
            ConfigIssue(
                field="work_mode.home_area",
                message=f"choose your city again: the city table has no city {area.city_id}",
            )
        )
    if issues:
        raise ConfigError(Path("profile"), issues)


def sources_for_the_profile(
    sources: list[Source], profile: Profile, *, named: list[str] | None = None
) -> list[Source]:
    """The sources a run of `profile` reads: a site of remote work only is left out when the
    profile refuses full remote, as every offer it lists would be excluded. A `ConfigError` when
    that leaves nothing to read, or leaves out a source the user `named` for this run, as the run
    would then read none of what was asked."""
    if profile.work_mode.accepts_remote:
        return sources
    left_out = [
        s.name for s in sources if (spec := SOURCE_REGISTRY.get(s.name)) and spec.remote_only
    ]
    if not left_out:
        return sources
    asked = sorted(set(left_out) & set(named or []))
    kept = [source for source in sources if source.name not in left_out]
    if asked or not kept:
        names = ", ".join(asked or left_out)
        message = f"{names}: remote work only, which the profile does not accept"
        raise ConfigError(
            Path("profile"), [ConfigIssue(field="work_mode.accepted", message=message)]
        )
    logger.info(
        "%s: left out, remote work only, which the profile does not accept", ", ".join(left_out)
    )
    return kept


def _keywords_for(parameters: RunParameters, sources: list[Source]) -> list[str]:
    """The profile's search keywords, required only when a source searches by keyword."""
    if not any(source.supports_keywords for source in sources):
        return []
    if parameters.search_keywords is None:
        path = parameters.keywords_source
        raise ConfigError(
            path,
            [
                ConfigIssue(
                    field="<file>",
                    message=f"file not found: {path} (a source searches by keyword; write it, "
                    f"or generate it with: indijobhunter keywords --generate)",
                )
            ],
        )
    return parameters.search_keywords


class StageProgress(BaseModel):
    """A branch of a run step that starts or finishes, as LangGraph streams it: one branch per
    source or per offer in a fan-out, the node itself otherwise.

    The branches of a step all start together, before any of them finishes, except the steps of
    an offer's own way (`rate_relevance`, `fetch_offer_details`, `qualify_offer`): they start as
    each offer reaches them, and `within` names the step they run inside (`analyse_offer`), which
    ends once every offer's way has. `counts` gives, for a finished branch, every list it wrote
    to the state with its number of items (`raw_items` for a source, `to_rate` after the
    pre-filter, `results` for an offer, ...) and every number it wrote (`already_seen_count`);
    `offers_by_status` counts the offers it finished (`qualified`, `excluded`, `error`), so a
    step's outcome is known while it goes.
    """

    node: str
    within: str | None = None
    event: Literal["started", "finished"]
    counts: dict[str, int] = Field(default_factory=dict)
    offers_by_status: dict[str, int] = Field(default_factory=dict)
    at: AwareDatetime


def _report_part(
    part: StreamPart[RunState, RunState],
    on_stage_progress: Callable[[StageProgress], None] | None,
    on_source_progress: Callable[[SourceProgress], None] | None,
    on_offer_finished: Callable[[QualifiedOffer], None],
) -> RunState | None:
    """Report each branch that starts ("tasks") and finishes ("updates"), the steps inside an
    offer's way included, how far each source has gone in the steps that read the sites
    ("custom"), and each offer whose way ended; return what `emit_and_commit` wrote, the run's
    result, when this part carries it."""
    result: RunState | None = None
    # A step inside an offer's way streams under its branch: `("analyse_offer:<task id>",)`.
    namespace = part.get("ns") or ()
    within = namespace[0].split(":", 1)[0] if namespace else None
    if part["type"] == "custom":
        if on_source_progress is not None and isinstance(part["data"], SourceProgress):
            on_source_progress(part["data"])
    elif part["type"] == "tasks":
        # A task's start carries its input; its end is taken from "updates".
        if on_stage_progress is not None and "input" in part["data"]:
            on_stage_progress(_stage_started(part["data"]["name"], within))
    elif part["type"] == "updates":
        for node, written in part["data"].items():
            if node.startswith("__"):  # LangGraph's own keys (`__metadata__`), not a node
                continue
            if within is None and node == "emit_and_commit":
                result = written
            if within is None and node == OFFER_NODE and isinstance(written, dict):
                for offer in written.get("results", []):
                    on_offer_finished(offer)
            if on_stage_progress is not None:
                on_stage_progress(_stage_finished(node, written, within))
    return result


def _stage_started(node: str, within: str | None) -> StageProgress:
    return StageProgress(node=node, within=within, event="started", at=datetime.now(UTC))


def _stage_finished(node: str, update: Any, within: str | None) -> StageProgress:
    written = update if isinstance(update, dict) else {}
    counts = {
        key: len(value) if isinstance(value, list) else value
        for key, value in written.items()
        # A flag is an int to Python, not a count.
        if isinstance(value, list) or (isinstance(value, int) and not isinstance(value, bool))
    }
    finished = Counter(
        item.status.value
        for value in written.values()
        if isinstance(value, list)
        for item in value
        if isinstance(item, QualifiedOffer)
    )
    return StageProgress(
        node=node,
        within=within,
        event="finished",
        counts=counts,
        offers_by_status=dict(sorted(finished.items())),
        at=datetime.now(UTC),
    )


class _RunSpending:
    """What a run's LLM calls were billed so far, failed attempts included, so a run stopped
    before its summary still knows what it spent."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.cost_usd = 0.0

    def add(self, cost_usd: float) -> None:
        with self._lock:  # called from parallel branches
            self.cost_usd += cost_usd


class _SpendingLLMClient:
    """The run's LLM client, adding what its calls cost to the run's spending."""

    def __init__(self, llm: LLMClient, spending: _RunSpending) -> None:
        self._llm = llm
        self._spending = spending

    def invoke_structured[T: BaseModel](
        self,
        step: str,
        schema: type[T],
        messages: list[BaseMessage],
        metadata: dict[str, Any] | None = None,
    ) -> StructuredCallResult[T]:
        try:
            result = self._llm.invoke_structured(step, schema, messages, metadata)
        except LLMStepError as error:
            self._spending.add(sum(cost.cost_usd or 0.0 for cost in error.costs))
            raise
        self._spending.add(result.cost.cost_usd or 0.0)
        return result


class RunDependencies(TypedDict, total=False):
    """Dependencies a caller (a test, the API) injects into a run instead of building them: the
    keyword arguments of `run_watch_pass` and `run_watch_pass_with_parameters`, declared once
    here for both."""

    llm: LLMClient | None
    sources: list[Source] | None
    sinks: list[Sink] | None
    extra_sinks: list[Sink] | None
    store: BaseStore | None
    checkpointer: BaseCheckpointSaver[Any] | None
    on_run_started: Callable[[str, datetime], None] | None
    on_stage_progress: Callable[[StageProgress], None] | None
    on_source_progress: Callable[[SourceProgress], None] | None
    stop_requested: threading.Event | None
    pause_requested: threading.Event | None


def run_watch_pass(
    profile_path: Path,
    settings_path: Path,
    options: RunOptions = RunOptions(),  # noqa: B008
    **dependencies: Unpack[RunDependencies],
) -> RunResult:
    """Run the whole pipeline once for the parameters files and return its result.

    The files are read through `FileParameterStore`, on every call, so edits apply to the next run;
    the profile file is named `<name>.profile.yaml`. The keyword arguments are those of
    `run_watch_pass_with_parameters`.
    """
    store = FileParameterStore.of_profile_file(profile_path, settings_path)
    parameters = store.load_run_parameters()
    return run_watch_pass_with_parameters(parameters, options, **dependencies)


def run_watch_pass_with_parameters(
    parameters: RunParameters,
    options: RunOptions = RunOptions(),  # noqa: B008
    **dependencies: Unpack[RunDependencies],
) -> RunResult:
    """Run the whole pipeline once with already-loaded parameters and return its result: the
    summary and the offers, best first.

    The keyword arguments are the dependencies of `RunDependencies`, each optional. Those that
    are not injected are built from the settings, and the sources built here are
    closed when the run ends. The memory store and the run's checkpoints are in the database for a
    run that keeps them there (``options.memory_in_database``, the API's); otherwise the store is
    in RAM, dropped when the run ends, and the run keeps no checkpoints. An
    empty list of outputs is fine: the result is returned. ``extra_sinks`` come after the outputs
    of the settings (the API adds the database's). A run gets a new id, unless ``options`` names
    it; with ``options.resume``, the run it names is taken up from its checkpoints, or started
    again from its beginning when they no longer fit the code (`state_version`) or its sources or
    keywords; with no checkpoint left, it raises `RunNotResumableError` (the process it comes from
    ended it). A run's checkpoints are deleted when it ends, unless it paused.

    ``on_run_started`` is called with the run id and its start just before the graph starts, so a
    caller can show it even if the run later fails. ``on_stage_progress`` is called each time a
    node starts and finishes (once per branch of a fan-out), from LangGraph's streams;
    ``on_source_progress`` each time a source starts, advances or ends in the steps that read the
    sites (graph/progress.py). Setting ``stop_requested`` stops the run at the next step or
    branch (each checks it before it starts): it raises `RunStoppedError` with what its LLM calls
    were billed so far, and commits nothing, so the next run reads the same offers again. Setting
    ``pause_requested`` ends it the same way with `RunPausedError`, keeping its checkpoints, the
    branches already going included once they end, for the next process to take it up. Once the
    results are being written, the run completes.
    """
    # A misspelt keyword would otherwise be ignored and its dependency built from the settings,
    # real model calls included.
    if unknown := sorted(set(dependencies) - RunDependencies.__optional_keys__):
        raise TypeError(f"unknown run dependencies: {', '.join(unknown)}")
    profile, settings = parameters.profile, parameters.settings
    settings_path = parameters.settings_source
    llm = dependencies.get("llm")
    if llm is None:
        check_model_credentials(settings_path)
        llm = RoutedLLMClient(settings.models)
    sources = dependencies.get("sources")
    sinks = dependencies.get("sinks")
    store = dependencies.get("store")
    checkpointer = dependencies.get("checkpointer")
    on_run_started = dependencies.get("on_run_started")
    spending = _RunSpending()
    stop_requested = dependencies.get("stop_requested") or threading.Event()
    pause_requested = dependencies.get("pause_requested") or threading.Event()
    run_id = _parse_run_id(options.run_id) if options.run_id else str(uuid7())

    with ExitStack() as stack:
        if store is None and options.memory_in_database:
            # Another process of the API may be running this profile: the one a resumed run comes
            # from holds it until it has ended.
            lock_wait = RESUME_LOCK_WAIT_SECONDS if options.resume else 0.0
            if not stack.enter_context(
                hold_run_lock(parameters.profile_key, wait_seconds=lock_wait)
            ):
                raise RunnerError(
                    "a run is already in progress for this profile in another process"
                )
            store = stack.enter_context(open_database_store())
            if checkpointer is None:
                checkpointer = stack.enter_context(open_checkpointer(checkpointed_types()))
        elif store is None:
            store = InMemoryStore()
        built_here = sources is None
        try:
            if sources is None:
                if options.only_sources:
                    _check_source_names(settings_path, settings, options.only_sources)
                sources = build_sources(settings.sources, only=options.only_sources)
                # Built for this run, so released with it, whatever its outcome: each holds an
                # HTTP client, and the API builds new sources for every run. Sources a caller
                # injects stay the caller's.
                for source in sources:
                    stack.callback(source.close)
            if sinks is None:
                sinks = build_sinks(settings.sinks, settings)
            sinks = [*sinks, *(dependencies.get("extra_sinks") or [])]
        except ConfigError as exc:
            raise _settings_error(settings_path, exc) from exc
        if built_here:  # the profile's own problem, not the settings'
            sources = sources_for_the_profile(sources, profile, named=options.only_sources)
        search_keywords = _keywords_for(parameters, sources)
        check_profile_for_a_run(profile)

        run_trace_context = start_run_trace(
            run_id,
            parameters.profile_key,
            search_keywords=search_keywords,
            source_names=[source.name for source in sources],
            dry_run=options.dry_run,
            limit=options.limit,
            only_sources=options.only_sources,
            resumed=options.resume,
            rerun=options.rerun_of is not None,
        )
        paused = False
        try:
            with run_trace_context as run_trace:
                # The run starts with its trace, so its `started_at` is the trace's start, by
                # which LangSmith finds the trace (an offer's link to its trace); a run taken up
                # again keeps its own.
                started_at = options.started_at or run_trace.start_time
                ctx = RunContext(
                    profile_key=parameters.profile_key,
                    profile=profile,
                    settings=settings,
                    search_keywords=search_keywords,
                    run_id=run_id,
                    started_at=started_at,
                    llm=_SpendingLLMClient(llm, spending),
                    sources={source.name: source for source in sources},
                    sinks=[_GuardedSink(sink) for sink in sinks],
                    dry_run=options.dry_run,
                    limit=options.limit,
                    lookback_days=options.lookback_days,
                    window_only=options.window_only,
                    rerun_of=options.rerun_of,
                    recent_triage=parameters.recent_triage,
                    stop_requested=stop_requested,
                    pause_requested=pause_requested,
                )
                graph = compile_run_graph(store, checkpointer)
                config = build_run_config(
                    run_id if checkpointer is not None else None,
                    source_names=sorted(ctx.sources),
                    search_keywords=search_keywords,
                    profile_fingerprint=profile.fingerprint(),
                )
                graph_input = _graph_input(checkpointer, config, run_id, resume=options.resume)
                if on_run_started is not None:
                    on_run_started(run_id, started_at)
                # Streaming (instead of `invoke`) is what lets a caller follow the run: "tasks"
                # says when each branch starts, "updates" when it finishes and what it wrote, the
                # last update, `emit_and_commit`'s, being the result; "custom" carries what the
                # steps that read the sites tell of each source. With `subgraphs`, the steps of
                # each offer's way are streamed too. A run with checkpoints writes each step's
                # before the next step starts ("sync"): LangGraph's default writes it while the
                # next step runs, through the pool the branches run in, so a process killed
                # meanwhile would lose steps it had finished, done and billed again when it is
                # taken up. (LangGraph fails on "sync" without a checkpointer.)
                chunks = graph.stream(
                    graph_input,
                    config=config,
                    context=ctx,
                    stream_mode=["tasks", "updates", "custom"],
                    subgraphs=True,
                    version="v2",
                    durability="sync" if checkpointer is not None else None,
                )
                try:
                    result, end = _read_run_stream(
                        chunks,
                        ctx,
                        dependencies.get("on_stage_progress"),
                        dependencies.get("on_source_progress"),
                    )
                    # Known before the stream is closed, which may fail too: a paused run keeps
                    # its checkpoints whatever comes next.
                    paused = end == "paused"
                finally:
                    # Closing the stream at once cancels the branches not started and waits for
                    # those going (whose checkpoints are then written), so none still runs once
                    # the run's lock is released.
                    close = getattr(chunks, "close", None)
                    if close is not None:
                        close()
                    # LangSmith does not add up a trace's costs on its root: the run's trace
                    # carries what its LLM calls were billed, whether it completed, stopped,
                    # paused or failed.
                    run_trace.set(usage_metadata={"total_cost": spending.cost_usd})
                # Counted once the branches going have ended: what they called was billed too.
                if end == "stopped":
                    raise RunStoppedError(cost_usd=spending.cost_usd)
                if paused:
                    raise RunPausedError(cost_usd=spending.cost_usd)
                # The run's trace ends on its summary (the funnel, costs, failed sources), not on
                # the graph's whole final state.
                run_trace.add_outputs(result["summary"].model_dump(mode="json"))
        finally:
            if checkpointer is not None and not paused:
                _delete_checkpoints(checkpointer, run_id)
        return RunResult(summary=result["summary"], offers=result.get("offers", []))


def _read_run_stream(
    chunks: Iterator[StreamPart[RunState, RunState]],
    ctx: RunContext,
    on_stage_progress: Callable[[StageProgress], None] | None,
    on_source_progress: Callable[[SourceProgress], None] | None,
) -> tuple[RunState, Literal["completed", "stopped", "paused"]]:
    """Read a run's stream until it ends or the run stops or pauses, reporting each part as it
    comes, and return the run's result (what `emit_and_commit` wrote, empty when the run did not
    complete) and how it ended. The caller closes the stream."""
    result: RunState = {}
    try:
        for part in chunks:
            written = _report_part(
                part,
                on_stage_progress,
                on_source_progress,
                lambda offer: _hand_out_offer(ctx, offer),
            )
            if written is not None:
                result = written
    except RunStoppedError:  # raised by a step or branch before it did anything
        return result, "stopped"
    except RunPausedError:  # the same, for a restart of the process
        return result, "paused"
    except Exception:
        # Asked to pause, the run may still be going when its process ends: Python then refuses
        # LangGraph's next task. It is taken up all the same, from its last checkpoint.
        if not ctx.pause_requested.is_set() or ctx.stop_requested.is_set():
            raise
        logger.warning("run %s: ended while pausing", ctx.run_id, exc_info=True)
        return result, "paused"
    return result, "completed"


def _hand_out_offer(ctx: RunContext, offer: QualifiedOffer) -> None:
    """Give the outputs an offer qualified while the run goes, so it shows at once;
    `emit_and_commit` gives them every offer again with the run's results. A dry run's offers
    come with its results only."""
    if ctx.dry_run or offer.status is not OfferStatus.QUALIFIED:
        return
    event = OfferEvent(
        type="offer_qualified",
        run_id=ctx.run_id,
        profile_key=ctx.profile_key,
        emitted_at=datetime.now(UTC),
        offer=offer,
    )
    for sink in ctx.sinks:
        try:
            sink.emit_offer(event)
        except SinkError:  # delivered again with the results: not a failure
            logger.warning(
                "run %s: %s did not take offer %s now",
                ctx.run_id,
                sink.name,
                offer.offer_id,
                exc_info=True,
            )


def _graph_input(
    checkpointer: BaseCheckpointSaver[Any] | None,
    config: RunnableConfig,
    run_id: str,
    *,
    resume: bool,
) -> RunState | None:
    """What the graph starts from: None to take a run up from its checkpoints, or an empty state
    to run it from its beginning: a new run, or one taken up whose checkpoints were written by
    code of another shape (`state_version`) or for other sources, keywords or another profile (the
    settings, the keywords or the profile changed meanwhile), which are dropped. A run taken up
    with no checkpoint at all ended where it was going: `RunNotResumableError`."""
    if checkpointer is None:
        return {}
    if resume:
        try:
            saved = checkpointer.get_tuple(config)
        except psycopg.Error:
            raise  # the database, not the checkpoint: nothing to drop on a broken connection
        except Exception:  # a checkpoint the code can no longer read starts the run again
            logger.warning("run %s: its checkpoints cannot be read", run_id, exc_info=True)
            saved = None
        else:
            if saved is None:
                raise RunNotResumableError(run_id)
        expected = config.get("metadata", {})
        if saved is not None and all(saved.metadata.get(k) == v for k, v in expected.items()):
            logger.info("run %s: taken up from its checkpoints", run_id)
            return None
        logger.info("run %s: no checkpoint fits this code and parameters, started again", run_id)
    checkpointer.delete_thread(run_id)
    return {}


def _delete_checkpoints(checkpointer: BaseCheckpointSaver[Any], run_id: str) -> None:
    """Delete the checkpoints of a run that ended; a failure is logged, never raised over the
    run's own outcome (the next start of the API deletes what is left)."""
    try:
        checkpointer.delete_thread(run_id)
    except Exception:
        logger.exception("run %s: its checkpoints could not be deleted", run_id)
