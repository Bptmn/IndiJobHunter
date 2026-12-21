import dataclasses
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import pytest
import yaml
from fakes import FakeSink, FakeSource, ScriptedLLM, realistic_llm
from langgraph.store.memory import InMemoryStore
from langgraph.types import Send
from langsmith import Client, get_current_run_tree, tracing_context

from indijobhunter import runner
from indijobhunter.config.errors import ConfigError
from indijobhunter.config.keywords import keywords_path_for, load_search_keywords
from indijobhunter.config.parameter_store import FileParameterStore, RunParameters
from indijobhunter.config.profile import HomeArea, Profile
from indijobhunter.config.settings import load_settings
from indijobhunter.dedup import site_key
from indijobhunter.domain.items import RawItem, RemotePolicy, SourceFacts
from indijobhunter.domain.output import Event, OfferEvent, OfferStatus, RunSummary, SourceErrorKind
from indijobhunter.domain.results import StepCost
from indijobhunter.graph import build
from indijobhunter.graph.build import MAX_CONCURRENCY, build_run_config
from indijobhunter.graph.state import RunStoppedError
from indijobhunter.llm.client import LLMStepError
from indijobhunter.runner import (
    RunOptions,
    SinkError,
    SourceProgress,
    StageProgress,
    check_profile_for_a_run,
    run_watch_pass,
    run_watch_pass_with_parameters,
    sources_for_the_profile,
)
from indijobhunter.sources.base import SourceError

ROOT = Path(__file__).parent.parent
PROFILE = ROOT / "profiles" / "example.profile.yaml"
SETTINGS = ROOT / "settings.example.yaml"
URL = "https://www.free-work.com/fr/tech-it/job-mission/ingenieur-ia/ingenieur-ia-agents-acme"


def _top_source(name: str = "free_work") -> FakeSource:
    published = datetime.now(UTC) - timedelta(hours=3)
    return FakeSource(
        name,
        [
            RawItem(
                source=name,
                native_id="101",
                url=URL,
                published_at=published,
                title="Ingénieur IA Agents",
                text="Ingénieur IA Agents. Mission longue.",
                facts=SourceFacts(
                    remote_policy=RemotePolicy.FULL_REMOTE, company="ACME", skills=["Python"]
                ),
            )
        ],
    )


def _noting(ids: list[str]) -> Any:
    """An `on_run_started` that notes each run id it is told."""
    return lambda run_id, _started_at: ids.append(run_id)


def _run(profile: Profile, options: RunOptions = RunOptions(), **overrides):  # noqa: B008
    deps = {
        "llm": realistic_llm(profile),
        "sources": [_top_source()],
        "sinks": [FakeSink()],
        "store": InMemoryStore(),
    }
    deps.update(overrides)
    return run_watch_pass(PROFILE, SETTINGS, options, **deps).summary


def test_run_watch_pass_with_injected_dependencies(profile: Profile) -> None:
    sink = FakeSink()
    summary = _run(profile, sinks=[sink])
    assert summary.offers_by_status["qualified"] == 1
    assert summary.profile_key == "example"  # the profile file's name
    assert summary.failed_sources == []
    (emitted_events, emitted_summary) = sink.emitted[-1]
    assert emitted_summary == summary
    assert {e.type for e in emitted_events} >= {"offer_qualified", "run_completed"}


def test_limit_implies_dry_run() -> None:
    assert RunOptions(limit=2).dry_run is True
    assert RunOptions().dry_run is False


def test_dry_run_leaves_memory_untouched(profile: Profile) -> None:
    store = InMemoryStore()
    summary = _run(profile, RunOptions(dry_run=True), store=store)
    assert summary.dry_run is True
    assert store.search(("example", "seen_offers")) == []


def _stopping_after_relevance(profile: Profile, stop: threading.Event) -> ScriptedLLM:
    """The model of a run whose user stops it while its offer is rated: the offer's way ends at
    its next step."""
    llm = realistic_llm(profile)
    rate = llm.handlers["relevance"]

    def rate_then_stop(schema: Any, messages: Any) -> Any:
        stop.set()
        return rate(schema, messages)

    llm.handlers["relevance"] = rate_then_stop
    return llm


def test_a_stopped_run_ends_at_the_next_step_and_commits_nothing(profile: Profile) -> None:
    store, sink, stop = InMemoryStore(), FakeSink(), threading.Event()
    llm = _stopping_after_relevance(profile, stop)
    with pytest.raises(RunStoppedError) as stopped:
        _run(profile, llm=llm, store=store, sinks=[sink], stop_requested=stop)
    # The relevance call was made, and billed; qualification never called its models.
    assert stopped.value.cost_usd == pytest.approx(0.001)
    assert [step for step, _ in llm.calls] == ["relevance"]
    assert sink.emitted == []
    assert sink.handed_out == []
    # No cursor, no offer seen: the next run reads the same offers again.
    assert all(store.search(namespace) == [] for namespace in store.list_namespaces())


def test_a_stopped_run_counts_the_billed_attempts_of_a_failed_step(profile: Profile) -> None:
    llm, stop = realistic_llm(profile), threading.Event()
    billed = [StepCost(step="relevance", model="m", cost_usd=0.002)]

    def fail_after_billed_attempts(schema: Any, messages: Any) -> Any:
        raise LLMStepError("relevance", ValueError("no valid answer"), billed)

    def stop_once_rated(progress: StageProgress) -> None:
        if progress.node == "rate_relevance" and progress.event == "finished":
            stop.set()

    llm.handlers["relevance"] = fail_after_billed_attempts
    with pytest.raises(RunStoppedError) as stopped:
        _run(profile, llm=llm, on_stage_progress=stop_once_rated, stop_requested=stop)
    assert stopped.value.cost_usd == pytest.approx(0.002)


def test_each_fresh_run_gets_its_own_run_id(profile: Profile) -> None:
    store = InMemoryStore()
    first = _run(profile, store=store)
    second = _run(profile, store=store)
    assert UUID(first.run_id) != UUID(second.run_id)


def test_a_run_named_before_it_starts_keeps_its_id(profile: Profile) -> None:
    # The API names a run when it is asked for, so it can be followed before its graph starts.
    ids: list[str] = []
    named = "0b7e4c1a-5d3f-4e2b-9a61-7c8d2f1e3b45"
    summary = _run(profile, RunOptions(run_id=named), on_run_started=_noting(ids))
    assert summary.run_id == ids[0] == named


def test_profile_changes_apply_next_run(profile: Profile, tmp_path: Path) -> None:
    data = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    path = tmp_path / "me.profile.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    def go() -> object:
        return run_watch_pass(
            path,
            SETTINGS,
            llm=realistic_llm(profile),
            sources=[_top_source()],
            sinks=[FakeSink()],
            store=InMemoryStore(),
        ).summary

    go()
    data["min_daily_rate"] = -1
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match="min_daily_rate"):
        go()


def test_unknown_source_name_is_a_config_error(profile: Profile) -> None:
    with pytest.raises(ConfigError, match="mystery"):
        _run(profile, RunOptions(only_sources=["mystery"]), sources=None)


def test_a_source_the_settings_switch_off_is_a_config_error(
    profile: Profile, tmp_path: Path
) -> None:
    # `run --source linkedin` with LinkedIn switched off read nothing, and exited 0.
    settings = tmp_path / "settings.yaml"
    settings.write_text("sources:\n  linkedin:\n    enabled: false\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="source 'linkedin' is switched off in the settings"):
        run_watch_pass(
            PROFILE,
            settings,
            RunOptions(only_sources=["linkedin"]),
            llm=realistic_llm(profile),
            sinks=[FakeSink()],
            store=InMemoryStore(),
        )


def test_the_sources_a_run_builds_are_closed_when_it_ends(
    profile: Profile, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[FakeSource] = []

    def build_one_source(config: Any, *, only: Any = None) -> list[FakeSource]:
        built.append(_top_source())
        return built[-1:]

    monkeypatch.setattr(runner, "build_sources", build_one_source)
    _run(profile, sources=None)
    with pytest.raises(SinkError):
        _run(profile, sources=None, sinks=[FakeSink(fail=True)])
    # Released whether the run completed or failed: the API builds new sources for every run.
    assert [source.closed for source in built] == [True, True]


def test_the_sources_a_caller_injects_stay_open(profile: Profile) -> None:
    source = _top_source()
    _run(profile, sources=[source])
    assert source.closed is False


def test_sink_failure_is_reported_as_sink_error(profile: Profile) -> None:
    with pytest.raises(SinkError, match="fake"):
        _run(profile, sinks=[FakeSink(fail=True)])


def test_the_graph_runs_under_the_run_trace_with_bounded_concurrency() -> None:
    assert build_run_config() == {"run_name": "run_graph", "max_concurrency": MAX_CONCURRENCY}


def _traced_run(
    profile: Profile,
    options: RunOptions = RunOptions(),  # noqa: B008
    **kwargs: Any,
) -> tuple[str, list[str | None], MagicMock]:
    """Run once traced into a fake LangSmith client; the run id, the span each LLM call ran in,
    and the client."""
    llm = realistic_llm(profile)
    spans_seen_by_llm: list[str | None] = []
    for step, handler in list(llm.handlers.items()):

        def answer_and_record(schema, messages, handler=handler):  # type: ignore[no-untyped-def]
            span = get_current_run_tree()
            spans_seen_by_llm.append(None if span is None else str(span.id))
            return handler(schema, messages)

        llm.handlers[step] = answer_and_record
    client = MagicMock(spec=Client)
    with tracing_context(enabled=True, client=client):
        run_id = _run(profile, options, llm=llm, **kwargs).run_id
    return run_id, spans_seen_by_llm, client


def test_a_traced_run_is_one_trace_with_a_branch_named_per_offer_stage(profile: Profile) -> None:
    sink = FakeSink()
    run_id, spans_seen_by_llm, client = _traced_run(profile, sinks=[sink])
    offers = [event.offer for event in sink.emitted[-1][0] if hasattr(event, "offer")]
    summary = sink.emitted[-1][1]

    spans = [call.kwargs for call in client.method_calls if call[0] == "create_run"]
    # One trace for the whole run, under the run's id, with the run's options as its metadata.
    roots = [span for span in spans if span.get("parent_run_id") is None]
    assert [(str(root["id"]), root["name"]) for root in roots] == [(run_id, "indijobhunter.run")]
    assert roots[0]["extra"]["metadata"]["run_id"] == run_id
    assert roots[0]["extra"]["metadata"]["thread_id"] == run_id  # its traces, one thread
    assert roots[0]["start_time"] == summary.started_at  # LangSmith finds the trace by it
    assert all(str(span["trace_id"]) == run_id for span in spans)
    # Each offer's branch, sent as `rate_relevance` or `qualify_offer`, ends named after the stage
    # and the offer, with the offer's id: no span of its own between the branch and its steps.
    updates = [call.kwargs for call in client.method_calls if call[0] == "update_run"]
    named = [update for update in updates if " · " in (update.get("name") or "")]
    branches = [update for update in named if not update["name"].startswith("offer · ")]
    assert {branch["name"].split(" · ")[0] for branch in branches} == {"relevance", "qualification"}
    created_as = {str(span["id"]): span["name"] for span in spans}
    assert {created_as[str(b["run_id"])] for b in branches} == {"rate_relevance", "qualify_offer"}
    # Each offer has one line, the `analyse_offer` run that holds its whole way, named after it,
    # tagged `offer`, with its address, the part of it that names the offer and its final verdict,
    # but no `outcome:` tag (those count the stages); its graph's run under it has a name of its
    # own. Its branches carry neither the tag nor the address: a search finds one run per offer.
    offer_lines = [update for update in named if update["name"].startswith("offer · ")]
    assert offer_lines
    assert {created_as[str(line["run_id"])] for line in offer_lines} == {"analyse_offer"}
    assert "offer_graph" in created_as.values() and "LangGraph" not in created_as.values()
    by_offer_id = {line["extra"]["metadata"]["offer_id"]: line for line in offer_lines}
    for offer in offers:
        line = by_offer_id[offer.offer_id]
        assert line["name"] == f"offer · {offer.title}"
        assert "offer" in line["tags"]
        assert not [tag for tag in line["tags"] if tag.startswith("outcome:")]
        metadata = line["extra"]["metadata"]
        assert offer.candidate.url
        assert metadata["url"] == offer.candidate.url
        key = site_key(offer.candidate.url)
        assert key and metadata["address_key"] == key.split(":", 2)[2]
        assert metadata["source"] == offer.candidate.source
        assert metadata["outcome"] == offer.status.value + (
            f":{offer.excluded_at}" if offer.excluded_at else ""
        )
        assert metadata["score"] == (offer.score.score if offer.score else None)
    # Every LLM call runs inside an offer's branch (the fake client opens no step span of its own).
    assert spans_seen_by_llm
    assert set(spans_seen_by_llm) <= {str(branch["run_id"]) for branch in branches}
    # Every offer an LLM analysed has its branches, found by its id (test_graph: its detail page).
    analysed = {offer.offer_id for offer in offers if offer.costs}
    assert analysed
    assert analysed <= {branch["extra"]["metadata"]["offer_id"] for branch in branches}
    assert not [b for b in branches if "offer" in b["tags"] or "url" in b["extra"]["metadata"]]
    outcomes = {
        tag for update in updates for tag in update.get("tags") or [] if tag.startswith("outcome:")
    }
    assert "outcome:relevant" in outcomes and "outcome:qualified" in outcomes
    # The run's trace ends on the run's summary.
    root_end = next(update for update in updates if str(update["run_id"]) == run_id)
    assert root_end["outputs"]["run_id"] == run_id
    assert "stopped_by_step" in root_end["outputs"]
    # And carries the run's cost.
    total_cost = root_end["extra"]["metadata"]["usage_metadata"]["total_cost"]
    assert total_cost == pytest.approx(root_end["outputs"]["total_cost_usd"])


def test_the_trace_records_the_state_lists_by_their_length() -> None:
    """LangGraph records every node's and router's input and output: the run's trace keeps the
    lengths of the state's lists, not every collected offer again at each step."""
    payload = {
        "raw_items": [1, 2, 3],
        "summary": {"run_id": "r"},
        "input": {"to_rate": ["a"], "triage_summary": "kept"},
        "output": [Send("rate_relevance", {}), Send("rate_relevance", {})],
        "candidate": {"title": "Kept as it is"},
    }
    assert build._lists_as_lengths(payload) == {
        "raw_items": "list of 3",
        "summary": {"run_id": "r"},
        "input": {"to_rate": "list of 1", "triage_summary": "kept"},
        "output": "Send to 2",
        "candidate": {"title": "Kept as it is"},
    }


def test_the_trace_records_an_offers_text_once_and_the_page_its_way_read() -> None:
    """Each step of an offer's way reads the offer's state: its trace records the offer's text as
    listed once (relevance), the page read once (the detail page's outcome), the summary never."""
    candidate = {"candidate_id": "linkedin:9", "title": "AI Engineer", "text": "Company: ACME"}
    completed = {"offer_id": "o", "candidate": {**candidate, "text": "The whole page."}}
    as_listed = build._lists_as_lengths({"candidate": candidate, "triage_summary": "kept AI"})
    assert as_listed == {"candidate": candidate, "triage_summary": "text of 7 characters"}
    after_relevance = build._lists_as_lengths(
        {"candidate": candidate, "triage_summary": "kept AI", "relevant": [{"offer_id": "o"}]}
    )
    assert after_relevance == {
        "candidate": {"candidate_id": "linkedin:9", "title": "AI Engineer"},
        "triage_summary": "text of 7 characters",
        "relevant": "list of 1",
    }
    assert build._lists_as_lengths({"to_qualify": [completed]}) == {"to_qualify": [completed]}


def _lists_left(payload: Any) -> list[str]:
    """The state lists a recorded payload still holds whole, at any depth."""
    if not isinstance(payload, dict):
        return []
    if build._is_branch_outcome(payload):
        return []
    found = [
        key
        for key, value in payload.items()
        if key in build._STATE_LISTS and isinstance(value, list)
    ]
    return found + [key for value in payload.values() for key in _lists_left(value)]


def test_a_traced_run_hidden_keeps_each_offer_outcome_and_no_list_of_offers(
    profile: Profile,
) -> None:
    """What the run's trace records once hidden: no step or router sends the collected offers again,
    and each offer's branch keeps its outcome (an excluded offer's verdict is read nowhere else)."""
    _, _, client = _traced_run(profile)
    recorded = [
        call.kwargs for call in client.method_calls if call[0] in ("create_run", "update_run")
    ]
    hidden = [
        build._lists_as_lengths(call[field])
        for call in recorded
        for field in ("inputs", "outputs")
        if isinstance(call.get(field), dict)
    ]
    assert not [keys for payload in hidden if (keys := _lists_left(payload))]
    outcomes = [payload for payload in hidden if build._is_branch_outcome(payload)]
    assert outcomes, "the offers' branches keep their outcome"
    assert any("excluded_at" in str(payload) or "score" in str(payload) for payload in outcomes)


def test_a_traced_run_lists_the_offers_left_aside_in_code(profile: Profile) -> None:
    """The offers no model reads, recorded by their count elsewhere, are listed one line each
    without their text: excluded by a code filter, merged into a known offer, or already seen."""
    store = InMemoryStore()
    _run(profile, store=store)  # the top offer is now known
    later = datetime.now(UTC) - timedelta(hours=1)  # after the cursor the first run left
    source = _top_source()
    known = source.items[0].model_copy(update={"published_at": later})
    source.items = [
        known,  # the same item again: already seen
        known.model_copy(update={"native_id": "102"}),  # another id at the same address: merged
        known.model_copy(
            update={"native_id": "103", "url": None, "title": "Testeur QA", "text": "Testeur QA."}
        ),
        known.model_copy(
            update={
                "native_id": "104",
                "url": None,
                "title": "Entwickler für KI-Agenten",
                "text": "Wir suchen einen erfahrenen Entwickler für unsere KI-Agenten. "
                "Sie arbeiten eng mit unserem Team zusammen und entwickeln neue Funktionen "
                "für unsere Kunden. Die Mission dauert sechs Monate und beginnt im Januar.",
                "facts": SourceFacts(company="Beta"),
            }
        ),
        known.model_copy(
            update={
                "native_id": "105",
                "url": None,
                "title": "Data Scientist sur site",
                "facts": SourceFacts(remote_policy=RemotePolicy.ONSITE, company="Gamma"),
            }
        ),
    ]
    _, _, client = _traced_run(profile, sources=[source], store=store)

    created = [call.kwargs for call in client.method_calls if call[0] == "create_run"]
    span_ids = {str(span["id"]) for span in created if span["name"] == "offers_left_aside"}
    assert len(span_ids) == 1
    recorded = [
        call.kwargs.get("outputs")
        for call in client.method_calls
        if call[0] in ("create_run", "update_run")
        and str(call.kwargs.get("id") or call.kwargs.get("run_id")) in span_ids
        and call.kwargs.get("outputs")
    ]
    left_aside = build._lists_as_lengths(recorded[-1])  # what the hiding client keeps of it
    # Each code filter's own reason: the title word, the language, the work-mode reasons.
    assert {
        offer["title"]: (offer["stage"], offer["detail"]) for offer in left_aside["excluded"]
    } == {
        "Testeur QA": ("title", "Testeur"),
        "Entwickler für KI-Agenten": ("language", "de"),
        "Data Scientist sur site": ("work_mode", "work_mode_not_accepted"),
    }
    assert {offer["source"] for offer in left_aside["excluded"]} == {"free_work"}
    assert [(m["title"], m["source"], m["rule"]) for m in left_aside["merged"]] == [
        ("Ingénieur IA Agents", "free_work", "site_key")  # Free-Work's address names its offer
    ]
    # Each line names the offer by its address and the part of it that names the offer, when it
    # has an address.
    assert known.url
    address_key = known.url.rsplit("/", 1)[1]  # Free-Work's: the last part of its path
    assert left_aside["already_seen"] == [
        {
            "title": "Ingénieur IA Agents",
            "source": "free_work",
            "url": known.url,
            "address_key": address_key,
        }
    ]
    assert [(m["url"], m["address_key"]) for m in left_aside["merged"]] == [
        (known.url, address_key)
    ]
    assert [offer.get("url") for offer in left_aside["excluded"]] == [None, None, None]
    assert "text" not in str(left_aside)


def test_a_traced_run_records_through_the_client_that_hides_the_state_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2-test")  # a client is built, never called

    def run_trace() -> Any:
        return build.start_run_trace(
            "019a0000-0000-7000-8000-000000000001",
            "p",
            search_keywords=["LLM"],
            source_names=["free_work"],
            dry_run=True,
        )

    with tracing_context(enabled=True):
        assert run_trace().client is build._client_recording_lengths()
    client = MagicMock(spec=Client)  # a client the caller sets is kept
    with tracing_context(enabled=True, client=client):
        assert run_trace().client is None


def test_a_stopped_run_closes_its_trace_as_stopped(profile: Profile) -> None:
    stop, ids = threading.Event(), []

    def stop_once_rated(progress: StageProgress) -> None:
        if progress.node == "rate_relevance" and progress.event == "finished":
            stop.set()

    client = MagicMock(spec=Client)
    with tracing_context(enabled=True, client=client), pytest.raises(RunStoppedError):
        _run(
            profile,
            on_run_started=_noting(ids),
            on_stage_progress=stop_once_rated,
            stop_requested=stop,
        )
    updates = [call.kwargs for call in client.method_calls if call[0] == "update_run"]
    root_end = next(update for update in updates if str(update["run_id"]) == ids[0])
    assert "RunStoppedError" in root_end["error"]


def test_a_failed_run_closes_its_trace_with_what_it_cost(profile: Profile) -> None:
    ids: list[str] = []
    client = MagicMock(spec=Client)
    with tracing_context(enabled=True, client=client), pytest.raises(SinkError):
        _run(
            profile,
            on_run_started=_noting(ids),
            sinks=[FakeSink(fail=True)],
        )
    updates = [call.kwargs for call in client.method_calls if call[0] == "update_run"]
    root_end = next(update for update in updates if str(update["run_id"]) == ids[0])
    assert "SinkError" in root_end["error"]
    assert root_end["extra"]["metadata"]["usage_metadata"]["total_cost"] > 0


def test_fresh_run_ids_are_uuid7(profile: Profile) -> None:
    assert UUID(_run(profile).run_id).version == 7


def test_on_run_started_is_called_before_the_graph_runs(profile: Profile) -> None:
    ids: list[str] = []
    with pytest.raises(SinkError):
        _run(
            profile,
            sinks=[FakeSink(fail=True)],
            on_run_started=_noting(ids),
        )
    assert len(ids) == 1 and UUID(ids[0]).version == 7


def test_on_run_started_is_not_called_when_the_run_cannot_start(profile: Profile) -> None:
    ids: list[str] = []
    with pytest.raises(ConfigError, match="mystery"):
        _run(
            profile,
            RunOptions(only_sources=["mystery"]),
            sources=None,
            on_run_started=_noting(ids),
        )
    assert ids == []


# Resume reuses the options of the interrupted run ----------------------------------------


def test_missing_openrouter_key_is_a_config_error(
    profile: Profile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(ConfigError, match="OPENROUTER_API_KEY"):
        _run(profile, llm=None)


def test_key_check_is_skipped_for_an_injected_llm(
    profile: Profile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert _run(profile).offers_by_status["qualified"] == 1


def test_a_keyword_source_searches_with_the_profile_keywords_file(profile: Profile) -> None:
    source = _top_source()
    source.supports_keywords = True
    summary = _run(profile, sources=[source])
    expected = load_search_keywords(keywords_path_for(PROFILE))
    assert source.fetch_keywords == [expected]
    assert summary.search_keywords == expected


def test_a_keyword_source_without_keywords_file_stops_with_a_clear_error(
    profile: Profile, tmp_path: Path
) -> None:
    lonely = tmp_path / "lonely.profile.yaml"
    lonely.write_text(PROFILE.read_text("utf-8"), encoding="utf-8")
    source = _top_source()
    source.supports_keywords = True
    deps = {
        "llm": realistic_llm(profile),
        "sources": [source],
        "sinks": [FakeSink()],
        "store": InMemoryStore(),
    }
    with pytest.raises(ConfigError, match="keywords --generate"):
        run_watch_pass(lonely, SETTINGS, **deps)
    assert source.fetch_calls == []


def test_sources_without_keyword_search_need_no_keywords_file(
    profile: Profile, tmp_path: Path
) -> None:
    lonely = tmp_path / "lonely.profile.yaml"
    lonely.write_text(PROFILE.read_text("utf-8"), encoding="utf-8")
    summary = run_watch_pass(
        lonely,
        SETTINGS,
        llm=realistic_llm(profile),
        sources=[_top_source()],
        sinks=[FakeSink()],
        store=InMemoryStore(),
    ).summary
    assert summary.search_keywords == []


def test_a_run_takes_already_loaded_parameters(profile: Profile) -> None:
    source = _top_source()
    source.supports_keywords = True
    parameters = RunParameters(
        profile_key="me",
        profile=profile,
        settings=load_settings(SETTINGS),
        search_keywords=["RAG", "LangGraph"],
    )
    summary = run_watch_pass_with_parameters(
        parameters,
        llm=realistic_llm(profile),
        sources=[source],
        sinks=[FakeSink()],
        store=InMemoryStore(),
    ).summary
    assert source.fetch_keywords == [["RAG", "LangGraph"]]
    assert summary.offers_by_status["qualified"] == 1


def test_loaded_parameters_without_keywords_name_their_source(profile: Profile) -> None:
    source = _top_source()
    source.supports_keywords = True
    parameters = RunParameters(
        profile_key="me",
        profile=profile,
        settings=load_settings(SETTINGS),
        search_keywords=None,
        keywords_source=Path("me.keywords.yaml"),
    )
    with pytest.raises(ConfigError, match=r"me\.keywords\.yaml"):
        run_watch_pass_with_parameters(
            parameters,
            llm=realistic_llm(profile),
            sources=[source],
            sinks=[FakeSink()],
            store=InMemoryStore(),  # never the memory file of the checkout the tests run in
        )


def test_a_misspelt_dependency_is_refused_before_anything_is_built(profile: Profile) -> None:
    """A dependency the run does not know would be ignored, and the real one built from the
    settings in its place, a model client that calls a paid model included."""
    source = _top_source()
    parameters = RunParameters(
        profile_key="me", profile=profile, settings=load_settings(SETTINGS), search_keywords=["RAG"]
    )
    with pytest.raises(TypeError, match="llm_client"):
        run_watch_pass_with_parameters(
            parameters,
            llm_client=realistic_llm(profile),  # type: ignore[call-arg]
            sources=[source],
            store=InMemoryStore(),
        )
    assert source.fetch_calls == []


def test_a_profile_that_does_not_say_what_it_looks_for_does_not_run(profile: Profile) -> None:
    source = _top_source()
    parameters = RunParameters(
        profile_key="me",
        profile=profile.model_copy(update={"looking_for": ""}),
        settings=load_settings(SETTINGS),
        search_keywords=["RAG"],
    )
    with pytest.raises(ConfigError) as error:
        run_watch_pass_with_parameters(
            parameters,
            llm=realistic_llm(profile),
            sources=[source],
            sinks=[FakeSink()],
            store=InMemoryStore(),  # never the memory file of the checkout the tests run in
        )
    assert error.value.issues[0].field == "looking_for"
    assert source.fetch_calls == []


def test_a_profile_accepting_hybrid_work_needs_its_home_area_to_run(profile: Profile) -> None:
    hybrid = profile.work_mode.model_copy(update={"accepted": [RemotePolicy.HYBRID]})
    with pytest.raises(ConfigError) as error:
        check_profile_for_a_run(profile.model_copy(update={"work_mode": hybrid}))
    assert [issue.field for issue in error.value.issues] == ["work_mode.home_area"]
    area = HomeArea(city_id=2988507, radius_km=30)  # Paris
    check_profile_for_a_run(
        profile.model_copy(update={"work_mode": hybrid.model_copy(update={"home_area": area})})
    )
    check_profile_for_a_run(profile)  # full remote only: no area needed


def test_a_home_city_the_table_no_longer_holds_refuses_the_run(profile: Profile) -> None:
    # A rebuilt city table may lose the user's city: the profile still reads, the run says why.
    lost = HomeArea(city_id=1, radius_km=30)
    hybrid = profile.work_mode.model_copy(
        update={"accepted": [RemotePolicy.HYBRID], "home_area": lost}
    )
    with pytest.raises(ConfigError) as error:
        check_profile_for_a_run(profile.model_copy(update={"work_mode": hybrid}))
    (issue,) = error.value.issues
    assert issue.field == "work_mode.home_area"
    assert "choose your city again" in issue.message


def test_a_site_of_remote_work_only_is_left_out_when_the_profile_refuses_full_remote(
    profile: Profile,
) -> None:
    upwork, himalayas, free_work = (FakeSource(n) for n in ("upwork", "himalayas", "free_work"))
    every_one = [upwork, himalayas, free_work]
    assert sources_for_the_profile(every_one, profile) == every_one
    hybrid = profile.work_mode.model_copy(update={"accepted": [RemotePolicy.HYBRID]})
    on_site = profile.model_copy(update={"work_mode": hybrid})
    assert sources_for_the_profile(every_one, on_site) == [free_work]
    # Named for the run, or the only ones left: refused rather than a run reading nothing.
    with pytest.raises(ConfigError, match="upwork: remote work only"):
        sources_for_the_profile([upwork, free_work], on_site, named=["upwork", "free_work"])
    with pytest.raises(ConfigError, match="upwork, himalayas: remote work only"):
        sources_for_the_profile([upwork, himalayas], on_site)


def test_each_node_is_reported_as_it_starts_then_finishes(profile: Profile) -> None:
    progress: list[StageProgress] = []
    _run(profile, on_stage_progress=progress.append)
    steps = [(stage.node, stage.within, stage.event) for stage in progress]
    # One branch per node here, so each start comes right before its finish; the steps of the
    # offer's way come inside its own, which ends after them.
    assert steps == [
        *[
            (node, None, event)
            for node in ("summarize_triage", "plan_collection", "collect_offers")
            for event in ("started", "finished")
        ],
        ("pre_filter_offers", None, "started"),
        ("pre_filter_offers", None, "finished"),
        ("analyse_offer", None, "started"),
        *[
            (node, "analyse_offer", event)
            for node in ("rate_relevance", "fetch_offer_details", "qualify_offer")
            for event in ("started", "finished")
        ],
        ("analyse_offer", None, "finished"),
        ("emit_and_commit", None, "started"),
        ("emit_and_commit", None, "finished"),
    ]
    assert all(stage.counts == {} for stage in progress if stage.event == "started")
    by_node = {stage.node: stage.counts for stage in progress if stage.event == "finished"}
    assert by_node["collect_offers"]["raw_items"] == 1
    assert by_node["pre_filter_offers"]["to_rate"] == 1
    assert by_node["pre_filter_offers"]["already_seen_count"] == 0  # a number it wrote
    assert by_node["rate_relevance"] == {"relevant": 1}
    assert by_node["qualify_offer"] == {"results": 1}
    assert by_node["analyse_offer"] == {"relevant": 1, "to_qualify": 1, "results": 1}
    # The offers each step finished, per status: none before qualification here.
    finished = {s.node: s.offers_by_status for s in progress if s.event == "finished"}
    assert finished["pre_filter_offers"] == {}
    assert finished["qualify_offer"] == {"qualified": 1}
    assert by_node["summarize_triage"] == {}  # no triage in a CLI run, and a text is no count
    assert by_node["emit_and_commit"] == {"offers": 1}  # the summary is a model, not a count


def test_each_source_is_reported_as_it_reads_its_site(profile: Profile) -> None:
    told: list[SourceProgress] = []
    down = FakeSource("down_source", error=SourceError(SourceErrorKind.NETWORK, "down"))
    _run(profile, sources=[_top_source(), down], on_source_progress=told.append)
    collection = sorted((p.source, p.event, p.count) for p in told if p.node == "collect_offers")
    assert collection == [
        ("down_source", "failed", 0),
        ("down_source", "started", 0),
        ("free_work", "finished", 1),
        ("free_work", "started", 0),
    ]
    # Free-Work lists its offers in full: no detail page to open.
    assert [p for p in told if p.node == "fetch_offer_details"] == []


def test_each_detail_page_is_reported_through_the_run_stream(profile: Profile) -> None:
    told: list[SourceProgress] = []
    listed = _top_source().items[0]
    summary = listed.model_copy(update={"text": "Company: ACME", "has_full_details": False})
    source = FakeSource(
        "free_work", [summary], details={listed.native_id: "Ingénieur IA Agents. Mission longue."}
    )
    _run(profile, sources=[source], on_source_progress=told.append)
    assert source.detail_calls == [listed.native_id]
    pages = [(p.source, p.event, p.count, p.total) for p in told if p.node == "fetch_offer_details"]
    assert pages == [("free_work", "started", 0, 1), ("free_work", "advanced", 1, 1)]


class _OrderedSink(FakeSink):
    """A sink that also records in which order it was given offers and the results."""

    def __init__(self, fail_now: bool = False) -> None:
        super().__init__()
        self.order: list[str] = []
        self.fail_now = fail_now

    def emit_offer(self, event: OfferEvent) -> None:
        self.order.append(f"offer {event.offer.offer_id}")
        if self.fail_now:
            raise RuntimeError("database away for a moment")
        super().emit_offer(event)

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        self.order.append("results")
        super().emit(events, summary)


def test_each_qualified_offer_is_handed_to_the_outputs_as_soon_as_its_way_ends(
    profile: Profile,
) -> None:
    sink = _OrderedSink()
    excluded = FakeSource(
        "other_source",
        [
            _top_source()
            .items[0]
            .model_copy(
                update={
                    "native_id": "202",
                    "url": "https://example.test/202",
                    "title": "Support informatique",
                }
            )
        ],
    )
    summary = _run(profile, sources=[_top_source(), excluded], sinks=[sink])
    assert summary.offers_by_status == {"qualified": 1, "excluded": 1}
    (qualified,) = [event.offer for event in sink.handed_out]
    assert qualified.status == OfferStatus.QUALIFIED  # an excluded offer is not shown
    assert sink.order == [f"offer {qualified.offer_id}", "results"]  # then once more with the run
    assert sink.handed_out[0].type == "offer_qualified"


def test_a_dry_run_hands_out_its_offers_with_its_results_only(profile: Profile) -> None:
    sink = _OrderedSink()
    _run(profile, RunOptions(dry_run=True), sinks=[sink])
    assert sink.order == ["results"]


def test_an_output_that_cannot_take_an_offer_now_gets_it_with_the_results(
    profile: Profile, caplog: pytest.LogCaptureFixture
) -> None:
    sink = _OrderedSink(fail_now=True)
    with caplog.at_level(logging.WARNING, logger="indijobhunter.runner"):
        summary = _run(profile, sinks=[sink])
    assert summary.offers_by_status == {"qualified": 1}
    assert sink.order[-1] == "results"
    assert "did not take offer" in caplog.text


def test_settings_options_are_checked_together() -> None:
    settings = load_settings(SETTINGS)
    settings.sources["mystery"] = {}
    settings.sinks.append("nowhere")
    with pytest.raises(ConfigError) as caught:
        runner.check_source_and_sink_options(Path("settings.yaml"), settings)
    assert {issue.field for issue in caught.value.issues} == {"sources.mystery", "sinks.2"}
    assert caught.value.source == Path("settings.yaml")


def test_a_run_returns_its_offers_best_first(profile: Profile) -> None:
    result = run_watch_pass(
        PROFILE,
        SETTINGS,
        llm=realistic_llm(profile),
        sources=[_top_source()],
        sinks=[],  # no output module: the result is what the caller gets
        store=InMemoryStore(),
    )
    assert result.summary.offers_by_status["qualified"] == 1
    (offer,) = result.offers
    assert offer.score is not None and offer.score.score == 100


def test_a_cli_run_starts_from_scratch_and_keeps_nothing(
    profile: Profile, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # a file it would write lands here
    deps = {"llm": realistic_llm(profile), "sources": [_top_source()], "sinks": []}

    first = run_watch_pass(PROFILE, SETTINGS, **deps)
    second = run_watch_pass(PROFILE, SETTINGS, **deps)
    qualified = [run.summary.offers_by_status["qualified"] for run in (first, second)]
    assert qualified == [1, 1]  # nothing was remembered
    assert list(tmp_path.iterdir()) == []


def test_two_profile_keys_never_share_offers(profile: Profile) -> None:
    store = InMemoryStore()
    parameters = FileParameterStore.of_profile_file(PROFILE, SETTINGS).load_run_parameters()

    def run_for(profile_key: str) -> int:
        result = run_watch_pass_with_parameters(
            dataclasses.replace(parameters, profile_key=profile_key),
            llm=realistic_llm(profile),
            sources=[_top_source()],
            sinks=[],
            store=store,
        )
        return result.summary.offers_by_status.get("qualified", 0)

    assert run_for("alice") == 1
    assert run_for("bob") == 1  # another profile, its own memory: the offer is new to it
    assert run_for("alice") == 0  # already seen by this memory
    assert store.search(("example", "seen_offers")) == []


def test_a_rerun_goes_in_a_trace_of_its_own_under_the_run_s_id(profile: Profile) -> None:
    """The run it completes has the trace of its id: a rerun's trace is one of its own, which
    names that run in its metadata, as a run taken up after a restart does."""
    first = _run(profile)
    stored = first.model_copy(update={"failed_sources": ["free_work"]})
    options = RunOptions(only_sources=["free_work"], rerun_of=stored)
    run_id, _, client = _traced_run(profile, options=options)
    assert run_id == first.run_id
    roots = [
        call.kwargs
        for call in client.method_calls
        if call[0] == "create_run" and call.kwargs.get("parent_run_id") is None
    ]
    (root,) = roots
    assert str(root["id"]) != first.run_id
    assert root["extra"]["metadata"]["run_id"] == first.run_id
    assert root["extra"]["metadata"]["thread_id"] == first.run_id  # in the run's thread
    assert root["extra"]["metadata"]["rerun"] is True
