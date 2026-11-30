"""The summary of the user's recent triage: what it reads, what it keeps, and how a run uses it."""

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from fakes import ScriptedLLM, realistic_llm
from graph_runs import emitted_events, run, run_context, run_summary, standard_sources
from langchain_core.messages import BaseMessage
from langgraph.store.memory import InMemoryStore
from pydantic import BaseModel

from indijobhunter.analysis.triage_summary import (
    TriagePattern,
    TriageSummaryOutput,
    count_patterns,
    decisions_to_summarize,
    render_summary,
    summarize_triage,
    triage_fingerprint,
)
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings, load_settings
from indijobhunter.domain.output import TriageLearning
from indijobhunter.domain.triage import TriageDecision
from indijobhunter.graph.build import compile_run_graph
from indijobhunter.graph.state import RunContext
from indijobhunter.llm.client import LLMStepError
from indijobhunter.memory import Memory

ROOT = Path(__file__).parent.parent
DECIDED = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
SUMMARY_LINE = "you dismissed missions centred on a CRM platform you do not list"


@pytest.fixture
def settings() -> Settings:
    example = load_settings(ROOT / "settings.example.yaml")
    return example.model_copy(update={"first_run_lookback_days": 7})


def _decision(
    offer_id: str,
    decision: str = "dismissed",
    *,
    title: str | None = None,
    client: str | None = None,
    reason: str | None = None,
    hours_ago: int = 0,
) -> TriageDecision:
    return TriageDecision.model_validate(
        {
            "offer_id": offer_id,
            "decision": decision,
            "reason": reason,
            "decided_at": DECIDED - timedelta(hours=hours_ago),
            "title": title or f"Offer {offer_id}",
            "client": client,
            "stack": ["Python"],
            "score": 80,
            "score_reason": "It matches your AI agent work.",
        }
    )


def _triage() -> list[TriageDecision]:
    """Six telling decisions: three kept, three dismissed."""
    return [
        _decision("k1", "interested", hours_ago=1),
        _decision("k2", "applied", hours_ago=2),
        _decision("k3", "interested", hours_ago=3),
        _decision("d1", reason="trade", hours_ago=4),
        _decision("d2", reason="stack", hours_ago=5),
        _decision("d3", hours_ago=6),
    ]


def _pattern(kept: int, dismissed: int, text: str = SUMMARY_LINE) -> TriagePattern:
    return TriagePattern(pattern=text, kept=kept, dismissed=dismissed)


def _output(
    kept: list[TriagePattern] | None = None,
    dismissed: list[TriagePattern] | None = None,
    mixed: list[TriagePattern] | None = None,
) -> TriageSummaryOutput:
    return TriageSummaryOutput(kept=kept or [], dismissed=dismissed or [], mixed=mixed or [])


def _summary_llm(profile: Profile, *, fail: bool = False) -> ScriptedLLM:
    llm = realistic_llm(profile)

    def summarize(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        if fail:
            raise LLMStepError("triage_summary", ValueError("no answer"))
        return _output(dismissed=[_pattern(0, 3)])

    llm.handlers["triage_summary"] = summarize
    return llm


def _steps(ctx: RunContext) -> list[str]:
    return [step for step, _ in ctx.llm.calls]  # type: ignore[attr-defined]


def _score_prompts(ctx: RunContext) -> list[str]:
    """The human part of each score call, which the triage summary heads."""
    llm = ctx.llm
    assert isinstance(llm, ScriptedLLM)
    return [
        str(messages[1].content)
        for (step, _), messages in zip(llm.calls, llm.calls_messages, strict=True)
        if step == "score"
    ]


# What the model reads ------------------------------------------------------------------------


def test_dismissals_a_filter_decides_on_are_left_out() -> None:
    decisions = [
        _decision("a", reason="rate"),
        _decision("b", reason="work_mode"),
        _decision("c", reason="contract"),
        _decision("d", reason="unavailable"),
        _decision("e", reason="trade", hours_ago=1),
        _decision("f", "interested", hours_ago=2),
    ]
    assert [d.offer_id for d in decisions_to_summarize(decisions)] == ["e", "f"]


def test_copies_of_one_offer_count_once_and_are_dropped_when_decided_differently() -> None:
    decisions = [
        _decision("same-1", title="AI Engineer", client="Acme", hours_ago=1),
        _decision("same-2", title="AI  engineer", client="ACME", hours_ago=2),
        _decision("mixed-1", "interested", title="Data Engineer", client="Globex", hours_ago=3),
        _decision("mixed-2", title="Data Engineer", client="Globex", hours_ago=4),
        _decision("other", title="Data Engineer", client="Initech", hours_ago=5),
        # Without a client, an offer is only itself, as in the run's deduplication.
        _decision("no-client-1", "interested", title="Python dev", hours_ago=6),
        _decision("no-client-2", title="Python dev", reason="stack", hours_ago=7),
        # Decided differently, whatever the reason of the dismissal.
        _decision("rate-1", "interested", title="ML Engineer", client="Hooli", hours_ago=8),
        _decision("rate-2", title="ML Engineer", client="Hooli", reason="rate", hours_ago=9),
    ]
    kept = [d.offer_id for d in decisions_to_summarize(decisions)]
    assert kept == ["same-1", "other", "no-client-1", "no-client-2"]  # newest first, one each


def test_the_summary_reads_in_three_groups_of_well_supported_patterns() -> None:
    output = _output(
        kept=[
            _pattern(2, 2, "dropped: as many against"),
            _pattern(3, 0, "kept: ahead by three."),
            _pattern(5, 1, "kept: ahead by four."),
        ],
        dismissed=[
            _pattern(0, 1, "dropped: one offer only"),
            _pattern(0, 9, "dropped: more offers than were dismissed"),
            _pattern(1, 3, "dismissed: well supported."),
        ],
        mixed=[
            _pattern(2, 2, "voice agents: no clear rule."),
            _pattern(0, 2, "dropped: one side"),
            _pattern(9, 1, "dropped: more offers than were kept"),
        ],
    )
    assert render_summary(output, kept_total=6, dismissed_total=5) == (
        "What you kept (6 offers):\n"
        "- kept: ahead by four. (5 kept, 1 dismissed)\n"  # the most ahead first
        "- kept: ahead by three. (3 kept, 0 dismissed)\n"
        "What you dismissed (5 offers):\n"
        "- dismissed: well supported. (1 kept, 3 dismissed)\n"
        "Mixed, no rule drawn:\n"
        "- voice agents: no clear rule. (2 kept, 2 dismissed)"
    )
    # The preferences learned: the kept and dismissed patterns, not the mixed themes.
    assert count_patterns(render_summary(output, kept_total=6, dismissed_total=5)) == 3
    assert render_summary(_output(), kept_total=6, dismissed_total=5) == ""


def test_the_summary_stays_a_short_read() -> None:
    sentences = "This sentence says something useful about the offers. " * 12
    output = _output(kept=[_pattern(3, 0, sentences)] * 8, mixed=[_pattern(1, 1)] * 6)
    lines = render_summary(output, kept_total=5, dismissed_total=5).splitlines()
    kept = lines[1:6]
    assert len(lines) == 1 + 5 + 1 + 3  # five kept patterns, three mixed, their titles
    # Cut at a sentence's end, never in the middle of one.
    assert all(len(line) < 450 and "offers. (3 kept" in line for line in kept)


def test_a_long_pattern_is_cut_at_a_sentence_end_never_at_an_abbreviation() -> None:
    first = "You kept offers built on tools you list, e.g. n8n or Supabase, for a clinic. "
    long = first + "Then more words follow " * 40
    output = _output(kept=[_pattern(3, 0, long)], dismissed=[_pattern(0, 3, "word " * 120)] * 7)
    lines = render_summary(output, kept_total=5, dismissed_total=5).splitlines()
    assert lines[1] == f"- {first.strip()} (3 kept, 0 dismissed)"
    # No sentence ends within the limit: cut at a word, with an ellipsis.
    dismissed = lines[3:]
    assert len(dismissed) == 5 and all(
        line.endswith("… (0 kept, 3 dismissed)") for line in dismissed
    )


def test_a_group_the_model_leaves_out_is_empty() -> None:
    output = TriageSummaryOutput.model_validate({"kept": [], "dismissed": []})
    assert output.mixed == []


def test_the_summary_prompt_marks_offer_text_as_data(profile: Profile) -> None:
    llm = _summary_llm(profile)
    text, cost = summarize_triage(_triage(), profile, llm, {"run_id": "r"})
    assert text == f"What you dismissed (3 offers):\n- {SUMMARY_LINE} (0 kept, 3 dismissed)"
    assert cost.step == "triage_summary"
    human = str(llm.calls_messages[0][-1].content)
    assert "(3 kept, 3 dismissed)" in human
    assert "<decisions>" in human and "title: Offer k1" in human
    # What the score said of each offer, so the summary learns from where it was wrong.
    assert "score: 80" in human and "score_reason: It matches your AI agent work." in human


def test_the_fingerprint_follows_the_decisions_the_profile_and_the_model(
    profile: Profile, settings: Settings
) -> None:
    triage = _triage()
    model = settings.models["triage_summary"]

    def fingerprint(decisions=triage, of=profile, step_model=model) -> str:
        return triage_fingerprint(decisions, of, step_model)

    assert fingerprint() == fingerprint(decisions=list(triage))
    assert fingerprint(decisions=triage[1:]) != fingerprint()
    assert fingerprint(of=profile.model_copy(update={"avoid": "Something else"})) != fingerprint()
    rescored = [triage[0].model_copy(update={"score": 55}), *triage[1:]]
    assert fingerprint(decisions=rescored) != fingerprint()
    # A model picked on the Settings page writes a new summary.
    assert fingerprint(step_model=model.model_copy(update={"model": "vendor/other"})) != (
        fingerprint()
    )


def test_a_score_reason_is_cut_at_a_sentence_end_and_left_out_when_missing(
    profile: Profile,
) -> None:
    long_reason = "It fits your agent work. " + "It also asks for more things you list. " * 10
    decisions = [
        d.model_copy(update={"score_reason": long_reason if i == 0 else None})
        for i, d in enumerate(_triage())
    ]
    llm = _summary_llm(profile)
    summarize_triage(decisions, profile, llm, {})
    human = str(llm.calls_messages[0][-1].content)
    block = human.split("<decisions>", 1)[1].split("</decisions>", 1)[0]
    read = yaml.safe_load(block)["decisions"]
    reasons = [d["score_reason"] for d in read if "score_reason" in d]
    assert len(reasons) == 1  # only the decision that has one
    assert len(reasons[0]) <= 200 and reasons[0].endswith("you list.")


# How a run uses it ---------------------------------------------------------------------------


def test_a_run_sums_up_the_triage_once_and_the_score_reads_it(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    ctx = replace(
        run_context(profile, settings, standard_sources(), llm=_summary_llm(profile)),
        recent_triage=_triage(),
    )
    run(compile_run_graph(store), ctx)
    assert _steps(ctx)[0] == "triage_summary"
    assert _steps(ctx).count("triage_summary") == 1
    prompts = _score_prompts(ctx)
    assert prompts and all(SUMMARY_LINE in prompt for prompt in prompts)
    llm = ctx.llm
    assert isinstance(llm, ScriptedLLM)
    relevance = [
        m for (s, _), m in zip(llm.calls, llm.calls_messages, strict=True) if s == "relevance"
    ]
    assert relevance and not any(SUMMARY_LINE in str(msg.content) for m in relevance for msg in m)
    assert run_summary(emitted_events(ctx)).cost_by_step["triage_summary"] == pytest.approx(0.001)
    remembered = Memory(store, ctx.profile_key).get_triage_summary()
    assert remembered is not None and SUMMARY_LINE in remembered.text
    learned = run_summary(emitted_events(ctx)).triage_learning
    assert learned == TriageLearning(outcome="learned", decisions=6, patterns=1)


def test_the_next_run_reuses_the_summary_while_the_triage_is_the_same(
    profile: Profile, settings: Settings
) -> None:
    store = InMemoryStore()
    graph = compile_run_graph(store)
    first = replace(
        run_context(profile, settings, standard_sources(), llm=_summary_llm(profile)),
        recent_triage=_triage(),
    )
    run(graph, first)
    same = replace(
        run_context(profile, settings, standard_sources(), llm=_summary_llm(profile)),
        recent_triage=_triage(),
    )
    run(graph, same)
    assert "triage_summary" not in _steps(same)
    reused = run_summary(emitted_events(same)).triage_learning
    assert reused == TriageLearning(outcome="reused", decisions=6, patterns=1)
    assert all(SUMMARY_LINE in prompt for prompt in _score_prompts(same))

    changed = replace(
        run_context(profile, settings, standard_sources(), llm=_summary_llm(profile)),
        recent_triage=[*_triage(), _decision("d4", reason="trade", hours_ago=7)],
    )
    run(graph, changed)
    assert "triage_summary" in _steps(changed)


def test_too_few_decisions_make_no_summary(profile: Profile, settings: Settings) -> None:
    ctx = replace(
        run_context(profile, settings, standard_sources(), llm=_summary_llm(profile)),
        recent_triage=_triage()[:4],
    )
    run(compile_run_graph(InMemoryStore()), ctx)
    assert "triage_summary" not in _steps(ctx)
    learning = run_summary(emitted_events(ctx)).triage_learning
    assert learning == TriageLearning(outcome="too_few", decisions=4, patterns=0)
    assert all("<triage_summary>\n(none)\n</triage_summary>" in p for p in _score_prompts(ctx))


def test_a_failed_summary_leaves_the_run_without_one(
    profile: Profile, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    store = InMemoryStore()
    ctx = replace(
        run_context(profile, settings, standard_sources(), llm=_summary_llm(profile, fail=True)),
        recent_triage=_triage(),
    )
    with caplog.at_level(logging.WARNING, logger="indijobhunter.graph.nodes"):
        run(compile_run_graph(store), ctx)
    summary = run_summary(emitted_events(ctx))
    assert summary.offers_by_status["qualified"] >= 1
    assert summary.triage_learning == TriageLearning(outcome="failed", decisions=6, patterns=0)
    # One line of the run's, never the error's message, which may quote the model's answer.
    (line,) = [m for m in caplog.messages if "triage summary failed" in m]
    assert line == f"run {ctx.run_id}: the triage summary failed, the run goes on without it"
    assert all("(none)" in prompt for prompt in _score_prompts(ctx))
    assert Memory(store, ctx.profile_key).get_triage_summary() is None


def test_a_dry_run_never_keeps_its_summary(profile: Profile, settings: Settings) -> None:
    store = InMemoryStore()
    ctx = replace(
        run_context(profile, settings, standard_sources(), llm=_summary_llm(profile), dry_run=True),
        recent_triage=_triage(),
    )
    run(compile_run_graph(store), ctx)
    assert "triage_summary" in _steps(ctx)
    assert Memory(store, ctx.profile_key).get_triage_summary() is None
