import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from fakes import REALISTIC_KEYWORDS, FakeSink, FakeSource, realistic_llm
from graph_runs import (
    AGENTS_SLUG,
    FW,
    PROFILE_KEY,
    STARTED_AT,
    emitted_events,
    fw_item,
    hours_before_start,
    other_item,
    run,
    run_context,
    run_summary,
    standard_sources,
)
from langchain_core.messages import BaseMessage
from langgraph.config import get_config
from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore, Op, Result
from langgraph.store.memory import InMemoryStore
from langsmith import Client, tracing_context
from pydantic import BaseModel

from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings, load_settings
from indijobhunter.domain.items import OfferCandidate, RawItem, RemotePolicy, SourceFacts
from indijobhunter.domain.output import (
    MAX_LOOKBACK_DAYS,
    SEEN_OFFERS_RETENTION_DAYS,
    Event,
    FilterStage,
    KeywordYield,
    OfferEvent,
    OfferMergedEvent,
    OfferStatus,
    QualifiedOffer,
    SourceErrorKind,
    SourceFailedEvent,
    TriageLearning,
)
from indijobhunter.domain.results import OfferInProgress, OfferToRate, RelevanceVerdict
from indijobhunter.graph import nodes
from indijobhunter.graph.build import (
    build_offer_graph,
    build_run_graph,
    compile_run_graph,
)
from indijobhunter.graph.progress import SourceProgress
from indijobhunter.graph.state import OfferState, RunContext, RunPausedError, RunStoppedError
from indijobhunter.llm.client import LLMStepError
from indijobhunter.memory import CollectedWith, Memory, SeenOffer
from indijobhunter.sources.base import (
    CollectionStopped,
    FetchResult,
    SearchRequest,
    SourceError,
    sleep_unless_the_run_ends,
)
from indijobhunter.sources.free_work import FreeWorkOptions, FreeWorkSource

ROOT = Path(__file__).parent.parent
# What the relevance filter says of an offer it kept on its summary.
KEPT = RelevanceVerdict(rating=8, reason="matches", passed=True, read_full_text=False)


@pytest.fixture
def settings() -> Settings:
    return load_settings(ROOT / "settings.example.yaml")


# Builders -------------------------------------------------------------------------------


def _seed_collected_keywords(
    store: BaseStore,
    profile: Profile,
    keywords: list[str] | None = None,
    sources: tuple[str, ...] = ("free_work",),
) -> None:
    """Remember keywords as if an earlier complete run of `sources` had read its window with them,
    under `profile`."""
    for source in sources:
        collected = CollectedWith(
            profile=profile.fingerprint(),
            keywords=list(REALISTIC_KEYWORDS if keywords is None else keywords),
        )
        Memory(store, PROFILE_KEY).set_collected_with(source, collected)


def _keywords_read_with(store: BaseStore, source: str) -> list[str] | None:
    """The keywords `source` last read its whole window with, as memory holds them."""
    collected = Memory(store, PROFILE_KEY).get_collected_with(source)
    return None if collected is None else collected.keywords


def _any_record(_offer: SeenOffer) -> bool:
    """A predicate every record holds: memory's lookup as such, whatever the profile."""
    return True


def _types(events: list[Event]) -> Counter[str]:
    return Counter(event.type for event in events)


def _offers(events: list[Event], event_type: str) -> list[QualifiedOffer]:
    return [e.offer for e in events if isinstance(e, OfferEvent) and e.type == event_type]


def _title_of(messages: list[BaseMessage]) -> str:
    content = str(messages[-1].content)
    return next((line for line in content.splitlines() if line.startswith("Title: ")), "")


# Tests ----------------------------------------------------------------------------------


def test_run_end_to_end_produces_expected_events(profile: Profile, settings: Settings) -> None:
    ctx = run_context(profile, settings, standard_sources())
    final = run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    assert _types(events) == {
        "offer_qualified": 2,
        "offer_excluded": 2,
        "offer_merged": 1,
        "run_completed": 1,
    }
    assert {o.title for o in _offers(events, "offer_qualified")} == {
        "Ingénieur IA Agents",
        "Développeur Python RAG",
    }
    top = _offers(events, "offer_qualified")[0]  # best score first
    assert top.title == "Ingénieur IA Agents"
    assert top.sources == ["free_work", "other_source"]
    assert {o.excluded_at for o in _offers(events, "offer_excluded")} == {
        FilterStage.RELEVANCE,
        FilterStage.WORK_MODE,
    }
    (merged,) = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert merged.rule == "site_key"
    assert merged.offer_id == top.offer_id
    assert merged.merged_candidate_id == "other_source:o1"

    summary = run_summary(events)
    assert summary == final["summary"]
    assert summary.items_by_source == {"free_work": 3, "other_source": 2}
    # The top offer was found on both sources, so it counts for each.
    assert summary.qualified_by_source == {"free_work": 1, "other_source": 2}
    assert summary.offers_by_status == {"qualified": 2, "excluded": 2}
    # Kept with the run, as its offers leave the database after a while.
    scores = [o.score.score for o in _offers(events, "offer_qualified") if o.score]
    assert len(scores) == 2 and summary.average_score == round(sum(scores) / 2, 1)
    # No triage in this run: nothing to learn from.
    assert summary.triage_learning == TriageLearning(outcome="too_few", decisions=0, patterns=0)
    assert summary.merged_count == 1
    assert summary.already_seen_count == 0
    # The work mode its source states stops one offer before any LLM call, the relevance filter
    # the other; each step lists its three outcomes, even with none.
    assert summary.stopped_by_step == {
        "pre_filter_offers": {"work_mode": 1},
        "rate_relevance": {"relevance": 1},
        "qualify_offer": {},
    }
    assert summary.failed_sources == []
    assert summary.cost_by_step.keys() == {"relevance", "extract", "score"}
    assert summary.total_cost_usd == pytest.approx(sum(summary.cost_by_step.values()))
    # 3 relevance, 2 extract, 2 score calls at 0.001 each: the partial-remote offer is excluded
    # in code by the work mode its source states, before any LLM call.
    assert summary.total_cost_usd == pytest.approx(0.007)
    assert summary.search_keywords == REALISTIC_KEYWORDS
    # Per source searching by keyword, in the keywords' order: found, then qualified (101).
    assert summary.keywords_by_source == {
        "free_work": {
            "agents IA": KeywordYield(found=2, qualified=1),
            "RAG": KeywordYield(found=1, qualified=1),
            "LangGraph": KeywordYield(found=0, qualified=0),
        }
    }
    assert list(summary.keywords_by_source["free_work"]) == REALISTIC_KEYWORDS
    # Events: offers first (qualified by best score, then excluded), then merges, then
    # run_completed last.
    offer_events = [e for e in events if isinstance(e, OfferEvent)]
    assert offer_events[0].offer.title == "Ingénieur IA Agents"
    assert offer_events[-1].type == "offer_excluded"
    assert events[-1].type == "run_completed"


def test_a_run_asked_to_stop_starts_no_branch(profile: Profile, settings: Settings) -> None:
    sources = standard_sources()
    ctx = run_context(profile, settings, sources)
    ctx.stop_requested.set()
    with pytest.raises(RunStoppedError):
        run(compile_run_graph(InMemoryStore()), ctx)
    assert all(source.fetch_calls == [] for source in sources.values())
    assert ctx.sinks[0].emitted == []  # type: ignore[attr-defined]


class _SourceInALongWait(FakeSource):
    """A source between two pages of a slow site: a minute's wait, as after a refusal."""

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        sleep_unless_the_run_ends(60)
        return super().fetch_offers(request)

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        sleep_unless_the_run_ends(60)
        return super().fetch_offer_details(offer)


@pytest.mark.parametrize(
    ("asked", "ended"), [("stop_requested", RunStoppedError), ("pause_requested", RunPausedError)]
)
def test_a_source_in_a_long_wait_ends_with_its_run(
    profile: Profile, settings: Settings, asked: str, ended: type[Exception]
) -> None:
    """A stop or a pause asked while a source reads ends the run within seconds, not when the
    source has read its whole site."""
    ctx = run_context(profile, settings, {"free_work": _SourceInALongWait("free_work")})
    threading.Timer(0.3, getattr(ctx, asked).set).start()
    began = time.monotonic()
    with pytest.raises(ended):
        run(compile_run_graph(InMemoryStore()), ctx)
    assert time.monotonic() - began < 5
    assert ctx.sinks[0].emitted == []  # type: ignore[attr-defined]


def test_second_run_emits_nothing_new(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    run(graph, run_context(profile, settings, standard_sources()))

    ctx = run_context(profile, settings, standard_sources())
    run(graph, ctx)
    events = emitted_events(ctx)

    assert _types(events) == {"run_completed": 1}
    assert run_summary(events).offers_by_status == {}
    assert run_summary(events).average_score is None  # nothing qualified
    assert [step for step, _ in ctx.llm.calls] == []  # type: ignore[attr-defined]


def test_offers_read_again_are_counted_as_already_seen(
    profile: Profile, settings: Settings
) -> None:
    # Sources whose cursor stays before their items read them all again on the next run.
    def sources() -> dict[str, FakeSource]:
        standard = standard_sources()
        for source in standard.values():
            source.cursor = STARTED_AT - timedelta(days=3)
        return standard

    graph = compile_run_graph(InMemoryStore())
    run(graph, run_context(profile, settings, sources()))
    ctx = run_context(profile, settings, sources())
    run(graph, ctx)

    summary = run_summary(emitted_events(ctx))
    assert summary.items_by_source == {"free_work": 3, "other_source": 2}
    assert summary.offers_by_status == {}
    # The item merged into an offer on the first run is known under its own id since.
    assert summary.already_seen_count == 5
    assert summary.merged_count == 0
    assert [step for step, _ in ctx.llm.calls] == []  # type: ignore[attr-defined]


def _excluding_python(profile: Profile) -> Profile:
    """`profile`, with a title word that excludes the standard run's "Développeur Python RAG"."""
    return profile.model_copy(update={"title_exclusions": ["Python"]})


def test_a_changed_profile_judges_again_the_offers_the_former_one_excluded(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    first = run_context(_excluding_python(profile), settings, standard_sources())
    run(graph, first)
    assert "Développeur Python RAG" in {
        o.title for o in _offers(emitted_events(first), "offer_excluded")
    }

    sources = standard_sources()
    ctx = run_context(profile, settings, sources)
    run(graph, ctx)
    events = emitted_events(ctx)

    # The new profile has every source read its window again, past its cursor.
    assert sources["free_work"].fetch_calls == [_lookback()]
    assert sources["other_source"].fetch_calls == [_lookback()]
    # The offer the title word excluded is judged again and kept; the offer the former profile
    # kept stays where it is, with its copy; those it excluded for reasons that still hold are
    # judged again too, and excluded again, now under this profile.
    assert [o.title for o in _offers(events, "offer_qualified")] == ["Développeur Python RAG"]
    summary = run_summary(events)
    assert summary.already_seen_count == 2  # the offer kept, and the copy merged into it
    assert summary.offers_by_status == {"qualified": 1, "excluded": 2}
    seen = Memory(store, PROFILE_KEY).find_by_keys(["native:other_source:o2"], _any_record)
    assert seen is not None and seen[0].excluded_under is None  # qualified now


def test_an_offer_judged_again_takes_back_its_copy_from_another_source(
    profile: Profile, settings: Settings
) -> None:
    """Free-Work's agents offer, whose copy on the other source merged into it, excluded by a
    title word: under a profile without it, the offer is judged again, its copy merges into it
    again, and the offer kept lists both sites."""
    store = InMemoryStore()
    graph = compile_run_graph(store)
    excluding = profile.model_copy(update={"title_exclusions": ["Agents"]})
    run(graph, run_context(excluding, settings, standard_sources()))

    ctx = run_context(profile, settings, standard_sources())
    run(graph, ctx)
    events = emitted_events(ctx)

    agents = next(o for o in _offers(events, "offer_qualified") if o.title == "Ingénieur IA Agents")
    assert agents.sources == ["free_work", "other_source"]
    (merged,) = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert (merged.merged_candidate_id, merged.offer_id) == ("other_source:o1", agents.offer_id)


def test_an_unchanged_profile_leaves_the_offers_it_excluded_aside(
    profile: Profile, settings: Settings
) -> None:
    def sources() -> dict[str, FakeSource]:  # a cursor before their items: all read again
        standard = standard_sources()
        for source in standard.values():
            source.cursor = STARTED_AT - timedelta(days=3)
        return standard

    store = InMemoryStore()
    graph = compile_run_graph(store)
    excluding = _excluding_python(profile)
    run(graph, run_context(excluding, settings, sources()))
    ctx = run_context(excluding, settings, sources())
    run(graph, ctx)

    summary = run_summary(emitted_events(ctx))
    assert summary.offers_by_status == {}
    assert summary.already_seen_count == 5
    assert [step for step, _ in ctx.llm.calls] == []  # type: ignore[attr-defined]
    seen = Memory(store, PROFILE_KEY).find_by_keys(["native:other_source:o2"], _any_record)
    assert seen is not None and seen[0].excluded_under == excluding.fingerprint()


def test_a_changed_profile_has_a_source_that_searches_no_keyword_read_its_window_again(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    memory = Memory(store, PROFILE_KEY)
    cursor = hours_before_start(2)
    for name in ("free_work", "other_feed"):
        memory.set_cursor(name, cursor)
    former = _excluding_python(profile)
    _seed_collected_keywords(store, former, None, ("free_work", "other_feed"))
    sources: dict[str, FakeSource] = {
        "free_work": FakeSource("free_work", supports_keywords=True),
        "other_feed": FakeSource("other_feed"),
    }
    run(compile_run_graph(store), run_context(profile, settings, sources))

    assert sources["free_work"].fetch_calls == [_lookback()]
    assert sources["other_feed"].fetch_calls == [_lookback()]
    read_with = memory.get_collected_with("other_feed")
    assert read_with == CollectedWith(profile=profile.fingerprint(), keywords=None)


def test_same_offer_twice_in_one_source_is_merged(profile: Profile, settings: Settings) -> None:
    other = FakeSource(
        "other_source",
        [
            other_item(
                "a1",
                "Lead IA",
                "Umbrella",
                hours_ago=5,
                url="https://www.linkedin.com/jobs/view/4242/?trk=public_jobs&refId=1",
            ),
            other_item(
                "a2",
                "Lead IA",
                "Umbrella",
                hours_ago=4,
                url="https://www.linkedin.com/comm/jobs/view/4242?trackingId=zz&midToken=q",
            ),
        ],
    )
    ctx = run_context(profile, settings, {"other_source": other})
    run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    assert len(_offers(events, "offer_qualified")) == 1
    (merged,) = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert merged.merged_candidate_id == "other_source:a2"
    assert merged.rule == "site_key"


def test_fuzzy_merge_across_sources(profile: Profile, settings: Settings) -> None:
    sources = {
        "free_work": FakeSource(
            "free_work",
            [fw_item("201", "Ingénieur IA Agents LangGraph", "ACME Conseil", "ia-lg", 20)],
        ),
        "other_source": FakeSource(
            "other_source",
            [other_item("f1", "Ingenieur IA agents Langgraph", "Acme conseil", hours_ago=10)],
        ),
    }
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    (merged,) = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert merged.rule == "fuzzy"
    assert merged.similarity is not None and merged.similarity >= 90
    (offer,) = _offers(events, "offer_qualified")
    assert offer.title == "Ingénieur IA Agents LangGraph"
    assert offer.sources == ["free_work", "other_source"]
    # Merged in code, on the company its source states: the duplicate costs no LLM call.
    assert [step for step, _ in ctx.llm.calls] == ["relevance", "extract", "score"]  # type: ignore[attr-defined]


def test_offers_of_one_source_are_fuzzy_merged_too(profile: Profile, settings: Settings) -> None:
    # One mission listed twice by a source (an aggregator's own post and its copy of another
    # site's): same company, near-identical titles.
    sources = {
        "free_work": FakeSource(
            "free_work",
            [
                fw_item("301", "Ingénieur IA Agents LangGraph", "ACME Conseil", "ia-lg-a", 20),
                fw_item("302", "Ingénieur IA Agents LangGraph H/F", "ACME Conseil", "ia-lg-b", 19),
            ],
        )
    }
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    (merged,) = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert merged.rule == "fuzzy"
    assert len(_offers(events, "offer_qualified")) == 1


def test_every_copy_of_a_mission_merges_into_the_first_one(
    profile: Profile, settings: Settings
) -> None:
    # B and C (other_source) both merge into A (free_work), the first one seen.
    sources = {
        "free_work": FakeSource(
            "free_work",
            [fw_item("201", "Ingénieur IA Agents LangGraph", "ACME Conseil", "ia-lg", 20)],
        ),
        "other_source": FakeSource(
            "other_source",
            [
                other_item("f1", "Ingenieur IA agents Langgraph", "Acme conseil", hours_ago=10),
                other_item("f2", "Ingenieur IA agents Langgraph", "Acme conseil", hours_ago=9),
            ],
        ),
    }
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    merged = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert [e.merged_candidate_id for e in merged] == ["other_source:f1", "other_source:f2"]
    assert len(_offers(events, "offer_qualified")) == 1


def test_an_aggregators_copy_merges_into_the_sites_own_offer(
    profile: Profile, settings: Settings
) -> None:
    # An aggregator dates its copy of a Free-Work offer earlier (by day only) and states none of
    # its facts: the offer is still analysed from Free-Work, which states its work mode.
    copy = other_item(
        "c1",
        "Ingénieur IA Agents",
        "ACME",
        hours_ago=40,
        url=f"{FW}/fr/tech-it/job-mission/ingenieur-ia/{AGENTS_SLUG}?utm_source=indeed",
    )
    original = fw_item("501", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, hours_ago=20)
    sources = {
        "free_work": FakeSource("free_work", [original]),
        "other_source": FakeSource("other_source", [copy]),
    }
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    (merged,) = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert merged.merged_candidate_id == "other_source:c1"
    (offer,) = _offers(events, "offer_qualified")
    assert offer.candidate.source == "free_work"
    assert offer.candidate.facts.remote_policy == RemotePolicy.FULL_REMOTE
    assert offer.sources == ["free_work", "other_source"]
    # Each source keeps the address where it lists the offer.
    assert offer.urls_by_source == {"free_work": original.url, "other_source": copy.url}
    assert offer.signed_in_sources == []  # both found on public pages


def test_a_copy_found_signed_in_is_recorded_on_the_offer_it_merges_into(
    profile: Profile, settings: Settings
) -> None:
    copy = other_item(
        "c1",
        "Ingénieur IA Agents",
        "ACME",
        hours_ago=40,
        url=f"{FW}/fr/tech-it/job-mission/ingenieur-ia/{AGENTS_SLUG}?utm_source=indeed",
    ).model_copy(update={"found_signed_in": True})
    original = fw_item("501", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, hours_ago=20)
    sources = {
        "free_work": FakeSource("free_work", [original]),
        "other_source": FakeSource("other_source", [copy]),
    }
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    (merged,) = [e for e in events if isinstance(e, OfferMergedEvent)]
    assert merged.found_signed_in is True
    (offer,) = _offers(events, "offer_qualified")
    assert offer.candidate.source == "free_work"
    assert offer.sources == ["free_work", "other_source"]
    assert offer.signed_in_sources == ["other_source"]


def test_duplicate_items_from_one_fetch_are_dropped(profile: Profile, settings: Settings) -> None:
    # Offset pagination over a live feed can return the same item on two pages.
    item = fw_item("401", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, hours_ago=5)
    ctx = run_context(profile, settings, {"free_work": FakeSource("free_work", [item, item])})
    run(compile_run_graph(InMemoryStore()), ctx)
    events = emitted_events(ctx)

    assert [e for e in events if isinstance(e, OfferMergedEvent)] == []
    assert len(_offers(events, "offer_qualified")) == 1


def test_a_traced_source_error_carries_its_own_message_alone() -> None:
    # What LangSmith records of a traced call's error: its whole chain, formatted.
    def fetch_offers(_request: object) -> None:
        try:
            raise httpx.ProxyError("Unsupported proxy syntax in 'http://user:s3cret@proxy.test:x'")
        except httpx.ProxyError as library_error:
            reason = "request through the proxy failed (ProxyError)"
            raise SourceError(SourceErrorKind.NETWORK, reason) from library_error

    with pytest.raises(SourceError) as raised:
        nodes.without_library_errors(fetch_offers)(None)
    traced = "".join(traceback.format_exception(raised.value))
    assert raised.value.kind == SourceErrorKind.NETWORK
    assert "request through the proxy failed (ProxyError)" in traced
    assert "s3cret" not in traced and "proxy.test" not in traced


def test_a_stop_during_a_retry_wait_is_traced_without_the_failure_it_met() -> None:
    # The shared client waits before a retry while it handles the failure: a stop asked then is
    # raised with that failure, and the library error under it, as its context.
    def fetch_offers(_request: object) -> None:
        try:
            raise _proxy_failure()
        except SourceError:
            raise CollectionStopped()  # noqa: B904 - the implicit context is what is tested

    with pytest.raises(CollectionStopped) as raised:
        nodes.without_library_errors(fetch_offers)(None)
    traced = "".join(traceback.format_exception(raised.value))
    assert "s3cret" not in traced and "proxy.test" not in traced
    assert "request through the proxy failed" not in traced


def _proxy_failure() -> SourceError:
    """A source's error over the library error it came from, which names the proxy."""
    failure = SourceError(SourceErrorKind.NETWORK, "request through the proxy failed (ProxyError)")
    failure.__cause__ = httpx.ProxyError("Could not resolve proxy: user:s3cret@proxy.test")
    return failure


def test_a_failed_collection_is_traced_without_the_library_error(
    profile: Profile, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A stand-in for langsmith's decorator, keeping what it records of an error: its chain.
    traced: list[str] = []

    def recording_traceable(**_options: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorate(call: Callable[..., Any]) -> Callable[..., Any]:
            def traced_call(*args: Any) -> Any:
                try:
                    return call(*args)
                except Exception as error:
                    traced.append("".join(traceback.format_exception(error)))
                    raise

            return traced_call

        return decorate

    monkeypatch.setattr(nodes, "traceable", recording_traceable)
    sources = {"down_source": FakeSource("down_source", error=_proxy_failure())}
    run(compile_run_graph(InMemoryStore()), run_context(profile, settings, sources))
    (error,) = traced
    assert "request through the proxy failed (ProxyError)" in error
    assert "s3cret" not in error and "proxy.test" not in error


def test_failing_sources_do_not_stop_others(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    cursor = hours_before_start(1)
    sources = {
        "down_source": FakeSource(
            "down_source", error=SourceError(SourceErrorKind.ACCESS_DENIED, "x")
        ),
        "buggy": FakeSource("buggy", error=KeyError("boom")),
        "free_work": FakeSource(
            "free_work",
            [fw_item("301", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, 3)],
            cursor=cursor,
        ),
    }
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(store), ctx)
    events = emitted_events(ctx)

    failures = {e.source: e for e in events if isinstance(e, SourceFailedEvent)}
    assert failures.keys() == {"down_source", "buggy"}
    assert failures["down_source"].error_kind == SourceErrorKind.ACCESS_DENIED
    assert failures["buggy"].error_kind == SourceErrorKind.UNEXPECTED_FORMAT
    assert "KeyError('boom')" in failures["buggy"].message
    assert [o.title for o in _offers(events, "offer_qualified")] == ["Ingénieur IA Agents"]
    assert run_summary(events).failed_sources == ["buggy", "down_source"]

    memory = Memory(store, PROFILE_KEY)
    assert memory.get_cursor("free_work") == cursor
    assert memory.get_cursor("down_source") is None
    assert memory.get_cursor("buggy") is None


def test_dry_run_commits_nothing(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    sources = standard_sources()
    dry = run_context(profile, settings, sources, dry_run=True)
    run(graph, dry)
    assert run_summary(emitted_events(dry)).dry_run is True

    ctx = run_context(profile, settings, standard_sources())
    run(graph, ctx)
    assert _types(emitted_events(ctx)) == _types(emitted_events(dry))


def test_sink_failure_commits_nothing(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    healthy = FakeSink()
    failing = run_context(
        profile, settings, standard_sources(), sinks=[healthy, FakeSink(fail=True)]
    )
    with pytest.raises(RuntimeError, match="sink unavailable"):
        run(graph, failing)
    assert len(healthy.emitted) == 1

    memory = Memory(store, PROFILE_KEY)
    assert memory.get_cursor("free_work") is None

    ctx = run_context(profile, settings, standard_sources())
    run(graph, ctx)
    assert _types(emitted_events(ctx)) == _types(healthy.emitted[0][0])


def test_limit_caps_fresh_candidates(profile: Profile, settings: Settings) -> None:
    sources = {
        "free_work": FakeSource(
            "free_work",
            [
                fw_item("401", "Mission Python A", "A", "a", 30),
                fw_item("402", "Mission Python B", "B", "b", 20),
                fw_item("403", "Mission Python C", "C", "c", 10),
            ],
        )
    }
    ctx = run_context(profile, settings, sources, limit=1)
    run(compile_run_graph(InMemoryStore()), ctx)

    relevance_calls = [m for step, m in ctx.llm.calls if step == "relevance"]  # type: ignore[attr-defined]
    assert len(relevance_calls) == 1
    (offer,) = _offers(emitted_events(ctx), "offer_qualified")
    assert offer.title == "Mission Python C"  # the most recent one


def test_llm_error_on_one_offer_keeps_others(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    memory = Memory(store, PROFILE_KEY)
    llm = realistic_llm(profile)
    score = llm.handlers["score"]

    def flaky_score(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        if "Cassée" in _title_of(messages):
            raise LLMStepError("score", ValueError("invalid output"))
        return score(schema, messages)

    llm.handlers["score"] = flaky_score

    def sources() -> dict[str, FakeSource]:
        # FakeSource honours `since`, like the real sources: an item is only fetched again
        # when the committed cursor is older than it.
        return {
            "free_work": FakeSource(
                "free_work",
                [
                    fw_item("501", "Mission Cassée", "Wonka", "cassee", 10),
                    fw_item("502", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, 9),
                ],
            ),
            "other_source": FakeSource(
                "other_source",
                [
                    other_item("g1", "Lead Cassée Data", "Gringotts", hours_ago=8),
                    other_item("g2", "Dev Python Email", "Globex", hours_ago=8),
                    other_item("g3", "Dev Go", "Initech", hours_ago=7),
                ],
            ),
        }

    ctx = run_context(profile, settings, sources(), llm=llm)
    final = run(graph, ctx)
    events = emitted_events(ctx)
    assert {o.title for o in _offers(events, "offer_qualified")} == {
        "Ingénieur IA Agents",
        "Dev Python Email",
        "Dev Go",
    }
    assert final["summary"].offers_by_status == {"qualified": 3, "error": 2}
    assert final["summary"].stopped_by_step["qualify_offer"] == {"error": 2}
    errors = [r for r in final["results"] if r.status == OfferStatus.ERROR]
    assert sorted(r.title for r in errors) == ["Lead Cassée Data", "Mission Cassée"]
    # Each errored offer is emitted as an `offer_error` event carrying the failure reason.
    emitted_errors = _offers(events, "offer_error")
    assert sorted(o.title for o in emitted_errors) == ["Lead Cassée Data", "Mission Cassée"]
    assert all(o.status == OfferStatus.ERROR and "score" in (o.error or "") for o in emitted_errors)
    # Each cursor stops just before the oldest errored item of its source.
    assert memory.get_cursor("free_work") == hours_before_start(10) - timedelta(microseconds=1)
    assert memory.get_cursor("other_source") == hours_before_start(8) - timedelta(microseconds=1)

    llm.calls.clear()
    again = run_context(profile, settings, sources(), llm=llm)
    final_again = run(graph, again)
    # Both errored offers come back; the offers already handled are skipped silently.
    assert sorted(r.title for r in final_again["results"]) == ["Lead Cassée Data", "Mission Cassée"]
    assert final_again["summary"].offers_by_status == {"error": 2}
    assert _types(emitted_events(again)) == {"offer_error": 2, "run_completed": 1}

    llm.handlers["score"] = score  # the model recovers
    llm.calls.clear()
    recovered = run_context(profile, settings, sources(), llm=llm)
    final_recovered = run(graph, recovered)
    assert final_recovered["summary"].offers_by_status == {"qualified": 2}
    assert {o.title for o in _offers(emitted_events(recovered), "offer_qualified")} == {
        "Lead Cassée Data",
        "Mission Cassée",
    }
    assert memory.get_cursor("free_work") == hours_before_start(9)
    assert memory.get_cursor("other_source") == hours_before_start(7)

    llm.calls.clear()
    nothing_left = run_context(profile, settings, sources(), llm=llm)
    run(graph, nothing_left)
    assert _types(emitted_events(nothing_left)) == {"run_completed": 1}
    assert llm.calls == []


class RecordingStore(BaseStore):
    """Store proxy that records which graph node issued each store operation."""

    def __init__(self, inner: BaseStore) -> None:
        self.inner = inner
        self.nodes: list[str] = []

    def _record(self) -> None:
        self.nodes.append(get_config()["metadata"]["langgraph_node"])

    def batch(self, ops: Iterable[Op]) -> list[Result]:
        self._record()
        return self.inner.batch(ops)

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        self._record()
        return await self.inner.abatch(ops)


PARALLEL_NODES = {"collect_offers", "rate_relevance", "qualify_offer"}


def test_parallel_branches_do_not_touch_store(profile: Profile, settings: Settings) -> None:
    store = RecordingStore(InMemoryStore())
    graph = compile_run_graph(store)
    run(graph, run_context(profile, settings, standard_sources()))
    run(graph, run_context(profile, settings, standard_sources()))

    assert set(store.nodes) == {"plan_collection", "pre_filter_offers", "emit_and_commit"}
    assert not set(store.nodes) & PARALLEL_NODES


def test_recording_store_detects_parallel_store_access(
    profile: Profile, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard for the test above: a parallel node that reads memory is caught."""
    original = nodes.collect_offers

    def leaky_collect_offers(state: nodes.CollectPayload, runtime: Any) -> dict[str, Any]:
        Memory(runtime.store, runtime.context.profile_key).get_cursor("x")
        return original(state, runtime)

    monkeypatch.setattr(nodes, "collect_offers", leaky_collect_offers)
    store = RecordingStore(InMemoryStore())
    run(compile_run_graph(store), run_context(profile, settings, standard_sources()))
    assert "collect_offers" in store.nodes


def test_plan_uses_cursor_or_lookback(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    cursor = hours_before_start(2)
    Memory(store, PROFILE_KEY).set_cursor("free_work", cursor)
    _seed_collected_keywords(store, profile)  # unchanged keywords: no backfill
    sources = standard_sources()
    run(compile_run_graph(store), run_context(profile, settings, sources, lookback_days=3))

    # The run's window reaches only the source with nothing read yet: the other resumes.
    assert sources["free_work"].fetch_calls == [cursor]
    assert sources["other_source"].fetch_calls == [STARTED_AT - timedelta(days=3)]


def test_no_source_still_completes(profile: Profile, settings: Settings) -> None:
    ctx = run_context(profile, settings, {})
    run(compile_run_graph(InMemoryStore()), ctx)
    assert _types(emitted_events(ctx)) == {"run_completed": 1}


def test_graph_wiring() -> None:
    graph = build_run_graph()
    assert set(graph.nodes) == {
        "summarize_triage",
        "plan_collection",
        "collect_offers",
        "pre_filter_offers",
        "analyse_offer",
        "emit_and_commit",
    }
    assert graph.context_schema is RunContext
    # Each offer's own way, a graph of its own.
    offer_graph = build_offer_graph()
    assert set(offer_graph.nodes) == {"rate_relevance", "fetch_offer_details", "qualify_offer"}
    assert offer_graph.context_schema is RunContext


# Keyword collection --------------------------------------------------------------------------


def _steps(ctx: RunContext) -> list[str]:
    return [step for step, _ in ctx.llm.calls]  # type: ignore[attr-defined]


def _lookback() -> datetime:
    """Where a source reads its window from in these runs: a week back (`run_context`)."""
    return STARTED_AT - timedelta(days=MAX_LOOKBACK_DAYS)


def test_the_keywords_go_to_keyword_sources_only_without_any_llm_call(
    profile: Profile, settings: Settings
) -> None:
    sources = standard_sources()
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(InMemoryStore()), ctx)

    assert "search_keywords" not in _steps(ctx)
    assert sources["free_work"].fetch_keywords == [REALISTIC_KEYWORDS]
    assert sources["other_source"].fetch_keywords == [None]


def test_the_keywords_collected_with_are_remembered_and_reused_without_backfill(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    run(graph, run_context(profile, settings, standard_sources()))
    memory = Memory(store, PROFILE_KEY)
    assert _keywords_read_with(store, "free_work") == REALISTIC_KEYWORDS

    sources = standard_sources()
    again = run_context(profile, settings, sources)
    run(graph, again)
    assert run_summary(emitted_events(again)).search_keywords == REALISTIC_KEYWORDS
    # Same keywords as last time: the source resumes from its cursor, with no backfill.
    assert sources["free_work"].fetch_calls == [memory.get_cursor("free_work")]


def test_a_reordered_list_is_not_a_change(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    Memory(store, PROFILE_KEY).set_cursor("free_work", hours_before_start(2))
    _seed_collected_keywords(store, profile, ["rag", "LangGraph", "agents IA"])
    sources = {"free_work": FakeSource("free_work", supports_keywords=True)}
    run(compile_run_graph(store), run_context(profile, settings, sources))
    assert sources["free_work"].fetch_calls == [hours_before_start(2)]


def test_a_dry_run_never_remembers_the_keywords(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    run(compile_run_graph(store), run_context(profile, settings, standard_sources(), dry_run=True))
    assert _keywords_read_with(store, "free_work") is None


def test_changed_keywords_backfill_keyword_sources_only(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    memory = Memory(store, PROFILE_KEY)
    cursor = hours_before_start(2)
    memory.set_cursor("free_work", cursor)
    memory.set_cursor("other_feed", cursor)
    # Both read their window under this profile; only free_work searches by keyword.
    _seed_collected_keywords(store, profile, ["an older keyword"], ("free_work", "other_feed"))
    sources: dict[str, FakeSource] = {
        "free_work": FakeSource("free_work", supports_keywords=True),
        "other_feed": FakeSource("other_feed"),
    }
    run(compile_run_graph(store), run_context(profile, settings, sources))

    assert sources["free_work"].fetch_calls == [_lookback()]
    assert sources["other_feed"].fetch_calls == [cursor]
    assert _keywords_read_with(store, "free_work") == REALISTIC_KEYWORDS


def test_a_keyword_source_left_out_of_a_run_still_backfills_the_new_keywords(
    profile: Profile, settings: Settings
) -> None:
    """The keywords a source collected with are its own: a run without LinkedIn (switched off,
    or left out by `--source`) does not mark the new keywords as read by LinkedIn."""
    store = InMemoryStore()
    memory = Memory(store, PROFILE_KEY)
    for name in ("free_work", "linkedin"):
        memory.set_cursor(name, hours_before_start(2))
    _seed_collected_keywords(store, profile, ["an older keyword"], ("free_work", "linkedin"))
    run(
        compile_run_graph(store),
        run_context(
            profile, settings, {"free_work": FakeSource("free_work", supports_keywords=True)}
        ),
    )
    assert _keywords_read_with(store, "free_work") == REALISTIC_KEYWORDS
    assert _keywords_read_with(store, "linkedin") == ["an older keyword"]

    both = {name: FakeSource(name, supports_keywords=True) for name in ("free_work", "linkedin")}
    run(compile_run_graph(store), run_context(profile, settings, both))
    assert both["free_work"].fetch_calls == [memory.get_cursor("free_work")]
    assert both["linkedin"].fetch_calls == [_lookback()]


def test_backfill_never_starts_later_than_the_stored_cursor(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    old_cursor = STARTED_AT - timedelta(days=5)
    Memory(store, PROFILE_KEY).set_cursor("free_work", old_cursor)
    sources = {"free_work": FakeSource("free_work", supports_keywords=True)}
    run(compile_run_graph(store), run_context(profile, settings, sources, lookback_days=2))
    assert sources["free_work"].fetch_calls == [old_cursor]


def test_a_run_after_a_long_pause_reads_back_a_week_at_most(
    profile: Profile, settings: Settings
) -> None:
    """A cursor left weeks ago, on a source whose keywords changed or not, reads no further back
    than `MAX_LOOKBACK_DAYS`: the most a run collects stays bounded, and an offer left in error,
    whose source's cursor stops before it, is retried while it is less than a week old."""
    store = InMemoryStore()
    weeks_ago = STARTED_AT - timedelta(days=MAX_LOOKBACK_DAYS + 14)
    Memory(store, PROFILE_KEY).set_cursor("free_work", weeks_ago)
    Memory(store, PROFILE_KEY).set_cursor("other_source", weeks_ago)
    _seed_collected_keywords(store, profile)  # unchanged keywords: no backfill
    sources = standard_sources()
    run(compile_run_graph(store), run_context(profile, settings, sources))
    a_week_ago = STARTED_AT - timedelta(days=MAX_LOOKBACK_DAYS)
    assert sources["free_work"].fetch_calls == [a_week_ago]
    assert sources["other_source"].fetch_calls == [a_week_ago]
    # Well inside what memory remembers, so an offer read again is still known.
    assert MAX_LOOKBACK_DAYS == 7 and MAX_LOOKBACK_DAYS < SEEN_OFFERS_RETENTION_DAYS


def test_failed_keyword_source_keeps_the_keywords_pending_for_backfill(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    failing = {
        "free_work": FakeSource(
            "free_work",
            error=SourceError(SourceErrorKind.NETWORK, "down"),
            supports_keywords=True,
        )
    }
    run(graph, run_context(profile, settings, failing))
    assert _keywords_read_with(store, "free_work") is None  # the backfill did not happen

    healthy = {"free_work": FakeSource("free_work", supports_keywords=True)}
    run(graph, run_context(profile, settings, healthy))
    assert healthy["free_work"].fetch_calls == [_lookback()]
    assert _keywords_read_with(store, "free_work") == REALISTIC_KEYWORDS


def test_a_copy_merged_into_a_qualified_offer_counts_for_its_own_source_and_keywords(
    profile: Profile, settings: Settings
) -> None:
    offer = fw_item("101", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, 30, keywords=["agents IA"])
    copy = RawItem(
        source="second_board",
        native_id="s1",
        url=offer.url,
        published_at=hours_before_start(10),
        title="Ingénieur IA Agents",
        text="Ingénieur IA Agents. Mission longue.",
        facts=SourceFacts(company="ACME"),
        keywords=["RAG"],
    )
    sources = {
        "free_work": FakeSource("free_work", [offer], supports_keywords=True),
        "second_board": FakeSource("second_board", [copy], supports_keywords=True),
        "failing_board": FakeSource("failing_board", supports_keywords=True, error=RuntimeError()),
    }
    ctx = run_context(profile, settings, sources)
    run(compile_run_graph(InMemoryStore()), ctx)
    yields = run_summary(emitted_events(ctx)).keywords_by_source
    none = KeywordYield(found=0, qualified=0)
    one = KeywordYield(found=1, qualified=1)
    # A source that failed searched nothing: it has no line.
    assert yields == {
        "free_work": {"agents IA": one, "RAG": none, "LangGraph": none},
        "second_board": {"agents IA": none, "RAG": one, "LangGraph": none},
    }


def test_errored_offer_of_a_backfill_keeps_the_keywords_pending(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    memory = Memory(store, PROFILE_KEY)
    old_cursor = hours_before_start(2)
    memory.set_cursor("free_work", old_cursor)
    llm = realistic_llm(profile)
    score = llm.handlers["score"]

    def flaky_score(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        if "Cassée" in _title_of(messages):
            raise LLMStepError("score", ValueError("invalid output"))
        return score(schema, messages)

    llm.handlers["score"] = flaky_score

    def sources() -> dict[str, FakeSource]:
        # An offer older than the stored cursor, only reachable through the backfill.
        item = fw_item("601", "Mission Cassée", "Wonka", "cassee", hours_ago=10)
        return {"free_work": FakeSource("free_work", [item], supports_keywords=True)}

    run(graph, run_context(profile, settings, sources(), llm=llm))
    assert memory.get_cursor("free_work") == old_cursor  # clamped, never moved back
    assert _keywords_read_with(store, "free_work") is None  # the backfill is not done

    llm.handlers["score"] = score  # the model recovers
    retry_sources = sources()
    retry = run_context(profile, settings, retry_sources, llm=llm)
    run(graph, retry)
    assert retry_sources["free_work"].fetch_calls == [_lookback()]
    assert {o.title for o in _offers(emitted_events(retry), "offer_qualified")} == {
        "Mission Cassée"
    }
    assert _keywords_read_with(store, "free_work") == REALISTIC_KEYWORDS


def test_truncated_keyword_backfill_keeps_the_keywords_pending(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    truncated = {"free_work": FakeSource("free_work", supports_keywords=True, truncated=True)}
    run(compile_run_graph(store), run_context(profile, settings, truncated))
    assert _keywords_read_with(store, "free_work") is None

    complete = {"free_work": FakeSource("free_work", supports_keywords=True)}
    run(compile_run_graph(store), run_context(profile, settings, complete))
    assert _keywords_read_with(store, "free_work") == REALISTIC_KEYWORDS


def test_free_work_without_keywords_reads_its_whole_feed(
    profile: Profile, settings: Settings
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"hydra:member": []})

    source = FreeWorkSource(
        FreeWorkOptions(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    ctx = run_context(profile, settings, {"free_work": source}, keywords=[])
    run(compile_run_graph(InMemoryStore()), ctx)

    assert requests
    assert all("searchKeywords" not in str(r.url) for r in requests)
    assert run_summary(emitted_events(ctx)).search_keywords == []


# Detail pages ---------------------------------------------------------------------------------


def _summary_offer(source: str = "linkedin") -> OfferCandidate:
    return OfferCandidate(
        candidate_id=f"{source}:9",
        source=source,
        native_id="9",
        url=None,
        published_at=hours_before_start(1),
        title="Ingénieur IA Agents",
        text="Company: ACME",
        has_full_details=False,
    )


def test_the_graph_asks_the_offer_source_for_its_details(
    profile: Profile, settings: Settings
) -> None:
    source = FakeSource("linkedin", details={"9": "Mission longue, agents LangGraph."})
    ctx = run_context(profile, settings, {"linkedin": source})
    completed = nodes._fetch_details_of(ctx, "li-9", _summary_offer())
    assert source.detail_calls == ["9"]
    assert completed.has_full_details is True
    assert completed.text == "Mission longue, agents LangGraph."


def test_a_detail_page_in_a_long_wait_ends_with_its_run(
    profile: Profile, settings: Settings
) -> None:
    source = _SourceInALongWait("linkedin", details={"9": "Mission longue, agents LangGraph."})
    ctx = run_context(profile, settings, {"linkedin": source})
    threading.Timer(0.3, ctx.stop_requested.set).start()
    began = time.monotonic()
    with pytest.raises(RunStoppedError):
        nodes._fetch_details_of(ctx, "li-9", _summary_offer())
    assert time.monotonic() - began < 5
    assert source.detail_calls == []


def test_a_detail_page_span_carries_the_offer_id(profile: Profile, settings: Settings) -> None:
    source = FakeSource("linkedin", details={"9": "Mission longue, agents LangGraph."})
    ctx = run_context(profile, settings, {"linkedin": source})
    client = MagicMock(spec=Client)
    with tracing_context(enabled=True, client=client):
        nodes._fetch_details_of(ctx, "li-9", _summary_offer())
    (span,) = [call.kwargs for call in client.method_calls if call[0] == "create_run"]
    assert span["name"] == "source:linkedin:details"
    assert span["extra"]["metadata"]["offer_id"] == "li-9"  # listed with the offer's other spans


@pytest.mark.parametrize(
    "error", [SourceError(SourceErrorKind.NETWORK, "refused"), KeyError("bug")]
)
def test_a_failing_detail_page_keeps_the_offer_with_its_summary(
    profile: Profile, settings: Settings, error: Exception
) -> None:
    source = FakeSource("linkedin", details_error=error)
    ctx = run_context(profile, settings, {"linkedin": source})
    offer = _summary_offer()
    assert nodes._fetch_details_of(ctx, "li-9", offer) == offer


def test_a_failed_detail_page_reaches_langsmith_without_the_library_error(
    profile: Profile, settings: Settings
) -> None:
    source = FakeSource("linkedin", details_error=_proxy_failure())
    ctx = run_context(profile, settings, {"linkedin": source})
    client = MagicMock(spec=Client)
    with tracing_context(enabled=True, client=client):
        nodes._fetch_details_of(ctx, "li-9", _summary_offer())
    recorded = str(client.method_calls)
    assert "request through the proxy failed (ProxyError)" in recorded
    assert "s3cret" not in recorded and "proxy.test" not in recorded


def test_details_of_an_offer_whose_source_is_gone_are_skipped(
    profile: Profile, settings: Settings
) -> None:
    ctx = run_context(profile, settings, {})
    offer = _summary_offer("removed_source")
    assert nodes._fetch_details_of(ctx, "li-9", offer) == offer


def test_a_run_completes_listed_offers_before_scoring_them(
    profile: Profile, settings: Settings
) -> None:
    item = RawItem(
        source="linkedin",
        native_id="9",
        url="https://www.linkedin.com/jobs/view/9",
        published_at=hours_before_start(1),
        title="Ingénieur IA Agents LangGraph",
        text="Company: ACME",
        facts=SourceFacts(company="ACME", remote_policy=RemotePolicy.FULL_REMOTE),
        has_full_details=False,
    )
    source = FakeSource(
        "linkedin",
        items=[item],
        supports_keywords=True,
        details={"9": "Ingénieur IA Agents. Mission longue, full remote, LangGraph."},
    )
    ctx = run_context(profile, settings, {"linkedin": source})
    run(compile_run_graph(InMemoryStore()), ctx)
    assert source.detail_calls == ["9"]
    offers = [e.offer for e in emitted_events(ctx) if isinstance(e, OfferEvent)]
    assert offers  # qualified
    assert all(offer.candidate.has_full_details for offer in offers)
    # Rated on the card, then again on the full text before the extraction.
    steps = [step for step, _ in ctx.llm.calls]  # type: ignore[attr-defined]
    assert steps[:3] == ["relevance", "relevance", "extract"]
    assert all(offer.relevance and offer.relevance.read_full_text for offer in offers)


def test_an_offer_listed_as_a_summary_gets_its_page_and_one_listed_in_full_none(
    profile: Profile, settings: Settings
) -> None:
    source = FakeSource("linkedin", details={"9": "Mission longue, agents LangGraph."})
    ctx = run_context(profile, settings, {"linkedin": source})
    summary = OfferInProgress(offer_id="a", candidate=_summary_offer(), relevance=KEPT)
    complete = OfferInProgress(
        offer_id="b",
        candidate=_summary_offer().model_copy(
            update={"candidate_id": "linkedin:8", "native_id": "8", "has_full_details": True}
        ),
        relevance=KEPT,
    )
    told: list[Any] = []
    runtime = Runtime(context=ctx, stream_writer=told.append)
    read = nodes.fetch_offer_details(_offer_state(summary), runtime)
    passed = nodes.fetch_offer_details(_offer_state(complete), runtime)

    assert source.detail_calls == ["9"]
    assert read["to_qualify"][0].candidate.has_full_details
    assert passed["to_qualify"] == [complete]
    # The page asked for is told, then the one opened; the offer read in full needs none.
    assert [(p.node, p.source, p.event, p.count, p.total) for p in told] == [
        ("fetch_offer_details", "linkedin", "started", 0, 1),
        ("fetch_offer_details", "linkedin", "advanced", 1, 1),
    ]


def test_an_offer_listed_in_full_gets_its_details_when_its_source_reads_every_offer_s(
    profile: Profile, settings: Settings
) -> None:
    # Upwork lists its jobs in full and states their places for candidates in another query.
    source = FakeSource("upwork", reads_details_of_every_offer=True)
    ctx = run_context(profile, settings, {"upwork": source})
    complete = OfferInProgress(
        offer_id="b",
        candidate=_summary_offer("upwork").model_copy(update={"has_full_details": True}),
        relevance=KEPT,
    )
    told: list[Any] = []
    nodes.fetch_offer_details(
        _offer_state(complete), Runtime(context=ctx, stream_writer=told.append)
    )
    assert source.detail_calls == ["9"]
    assert [(p.event, p.count, p.total) for p in told] == [("started", 0, 1), ("advanced", 1, 1)]


def _offer_state(offer: OfferInProgress) -> OfferState:
    """The state of an offer's way once it passed the relevance filter."""
    return OfferState(candidate=offer.candidate, triage_summary="", relevant=[offer])


class _SlowDetailSource(FakeSource):
    """A source whose detail pages take a while, recording how many are read at once."""

    def __init__(
        self, name: str, in_flight: Counter[str], peaks: Counter[str], lock: threading.Lock
    ) -> None:
        super().__init__(name)
        self.in_flight = in_flight
        self.peaks = peaks
        self.lock = lock  # shared by the sources of a test, like their counters

    def fetch_offer_details(self, offer: OfferCandidate) -> OfferCandidate:
        with self.lock:
            self.in_flight[self.name] += 1
            self.in_flight["all"] += 1
            self.peaks[self.name] = max(self.peaks[self.name], self.in_flight[self.name])
            self.peaks["all"] = max(self.peaks["all"], self.in_flight["all"])
        time.sleep(0.02)
        with self.lock:
            self.in_flight[self.name] -= 1
            self.in_flight["all"] -= 1
        return offer.model_copy(update={"has_full_details": True})


def test_detail_pages_of_two_sources_are_read_in_parallel_one_at_a_time_each(
    profile: Profile, settings: Settings
) -> None:
    in_flight: Counter[str] = Counter()
    peaks: Counter[str] = Counter()
    lock = threading.Lock()
    sources = {name: _SlowDetailSource(name, in_flight, peaks, lock) for name in ("alpha", "beta")}
    ctx = run_context(profile, settings, sources)
    relevant = [
        OfferInProgress(
            offer_id=f"{name}-{i}",
            candidate=_summary_offer(name).model_copy(
                update={"candidate_id": f"{name}:{i}", "native_id": str(i)}
            ),
            relevance=KEPT,
        )
        for name in sources
        for i in range(3)
    ]
    told: list[SourceProgress] = []
    runtime = Runtime(context=ctx, stream_writer=told.append)
    # Each offer goes its own way, all at once, as the run sends them.
    with ThreadPoolExecutor(max_workers=len(relevant)) as pool:
        updates = list(
            pool.map(
                lambda offer: nodes.fetch_offer_details(_offer_state(offer), runtime), relevant
            )
        )

    completed = [update["to_qualify"][0] for update in updates]
    assert all(o.candidate.has_full_details for o in completed)
    assert {o.offer_id for o in completed} == {o.offer_id for o in relevant}
    assert peaks["alpha"] == 1
    assert peaks["beta"] == 1
    assert peaks["all"] == 2
    # Each source tells its pages as its offers ask for them, then each one opened.
    for name in sources:
        mine = [p for p in told if p.source == name]
        assert [p.event for p in mine].count("started") == 1
        assert (mine[-1].count, mine[-1].total) == (3, 3)
        assert max(p.total or 0 for p in mine) == 3


def test_offers_listed_in_full_go_first_with_the_triage_summary(
    profile: Profile, settings: Settings
) -> None:
    summary = _summary_offer()
    full = summary.model_copy(update={"candidate_id": "linkedin:8", "has_full_details": True})
    to_rate = [
        OfferToRate(offer_id="o-summary", candidate=summary),
        OfferToRate(offer_id="o-full", candidate=full),
    ]
    runtime = Runtime(context=run_context(profile, settings, {"linkedin": FakeSource("linkedin")}))
    sends = nodes.send_offers_to_analyse({"to_rate": to_rate, "triage_summary": "kept AI"}, runtime)
    assert isinstance(sends, list)
    # The offer that needs no page never waits behind one that waits for its site, each with
    # the id the pre-filter gave it.
    assert [send.arg["candidate"] for send in sends] == [full, summary]
    assert [send.arg["offer_id"] for send in sends] == ["o-full", "o-summary"]
    assert {send.node for send in sends} == {"analyse_offer"}
    assert {send.arg["triage_summary"] for send in sends} == {"kept AI"}
    assert nodes.send_offers_to_analyse({"to_rate": []}, runtime) == "emit_and_commit"


def test_an_offer_whose_source_reads_every_offer_s_details_goes_with_the_summaries(
    profile: Profile, settings: Settings
) -> None:
    # Listed in full, an Upwork job still waits for its site's request: it never holds a branch
    # ahead of the offers that need none.
    upwork = _summary_offer("upwork").model_copy(update={"has_full_details": True})
    full = _summary_offer("free_work").model_copy(update={"has_full_details": True})
    sources = {
        "upwork": FakeSource("upwork", reads_details_of_every_offer=True),
        "free_work": FakeSource("free_work"),
    }
    runtime = Runtime(context=run_context(profile, settings, sources))
    to_rate = [
        OfferToRate(offer_id="o-upwork", candidate=upwork),
        OfferToRate(offer_id="o-free-work", candidate=full),
    ]
    sends = nodes.send_offers_to_analyse({"to_rate": to_rate}, runtime)
    assert isinstance(sends, list)
    assert [send.arg["offer_id"] for send in sends] == ["o-free-work", "o-upwork"]
