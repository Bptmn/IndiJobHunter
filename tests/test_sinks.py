import io
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from rich.console import Console

from indijobhunter.config.errors import ConfigError
from indijobhunter.config.settings import Settings, load_settings
from indijobhunter.domain.items import (
    ContractType,
    ExtractedOffer,
    OfferCandidate,
    RemotePolicy,
    WorkMode,
)
from indijobhunter.domain.output import (
    EVENT_ADAPTER,
    Event,
    FilterStage,
    KeywordYield,
    OfferEvent,
    OfferStatus,
    QualifiedOffer,
    RunCompletedEvent,
    RunSummary,
    SourceErrorKind,
    SourceFailedEvent,
    TriageLearning,
)
from indijobhunter.domain.results import (
    ScoreResult,
    StepCost,
    WorkModeStatus,
    WorkModeVerdict,
)
from indijobhunter.sinks import ConsoleSink, JsonFilesSink, build_sinks, run_dir_for

NOW = datetime(2026, 10, 20, 8, 0, 0, tzinfo=UTC)
RUN_ID = "abcdef12-3456-7890-abcd-ef1234567890"


def _settings(tmp_path: Path) -> Settings:
    settings = load_settings(Path("settings.example.yaml"))
    return settings.model_copy(update={"output_dir": tmp_path})


def _offer(offer_id: str, title: str, **overrides) -> QualifiedOffer:
    fields = {
        "offer_id": offer_id,
        "run_id": RUN_ID,
        "title": title,
        "published_at": NOW,
        "sources": ["demo"],
        "urls_by_source": {"demo": f"https://example.test/{offer_id}"},
        "candidate": OfferCandidate(
            candidate_id=f"demo:{offer_id}",
            source="demo",
            native_id=offer_id,
            url=None,
            published_at=NOW,
            title=title,
            text="",
        ),
        "status": OfferStatus.QUALIFIED,
        "costs": [StepCost(step="score", model="m", cost_usd=0.001)],
    }
    fields.update(overrides)
    return QualifiedOffer(**fields)


def _qualified(offer_id: str, title: str, score: int) -> QualifiedOffer:
    return _offer(
        offer_id,
        title,
        extracted=ExtractedOffer(
            client="ACME",
            daily_rate_min=600,
            daily_rate_max=700,
            work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE),
        ),
        work_mode=WorkModeVerdict(status=WorkModeStatus.KEPT, explanation="remote"),
        score=ScoreResult(score=score, criteria=[], justification="good fit"),
    )


def _excluded(offer_id: str, reason: str) -> QualifiedOffer:
    return _offer(
        offer_id,
        f"Excluded {offer_id}",
        status=OfferStatus.EXCLUDED,
        excluded_at=FilterStage.WORK_MODE,
        work_mode=WorkModeVerdict(
            status=WorkModeStatus.EXCLUDED, reasons=[reason], explanation="no"
        ),
    )


def _errored(offer_id: str, message: str) -> QualifiedOffer:
    return _offer(
        offer_id,
        f"Broken {offer_id}",
        status=OfferStatus.ERROR,
        error=message,
    )


def _offer_event(type_: str, offer: QualifiedOffer) -> OfferEvent:
    return OfferEvent(run_id=RUN_ID, profile_key="p1", emitted_at=NOW, type=type_, offer=offer)


def _summary(**overrides) -> RunSummary:
    fields = {
        "run_id": RUN_ID,
        "profile_key": "p1",
        "started_at": NOW,
        "finished_at": NOW,
        "dry_run": True,
        "items_by_source": {"demo": 3},
        "qualified_by_source": {"demo": 1},
        "search_keywords": [],
        "keywords_by_source": {},
        "offers_by_status": {"qualified": 1, "excluded": 1},
        "merged_count": 0,
        "already_seen_count": 1,
        "stopped_by_step": {"rate_relevance": {"relevance": 1}},
        "failed_sources": ["broken_source"],
        "cost_by_step": {"score": 0.003, "extract": 0.001},
        "total_cost_usd": 0.004,
        "triage_learning": TriageLearning(outcome="too_few", decisions=0, patterns=0),
    }
    fields.update(overrides)
    return RunSummary(**fields)


def _events(summary: RunSummary) -> list[Event]:
    best = _qualified("o1", "Senior LLM Engineer", 91)
    return [
        _offer_event("offer_qualified", best),
        SourceFailedEvent(
            run_id=RUN_ID,
            profile_key="p1",
            emitted_at=NOW,
            type="source_failed",
            source="broken_source",
            error_kind=SourceErrorKind.NETWORK,
            message="connection reset",
        ),
        RunCompletedEvent(
            run_id=RUN_ID, profile_key="p1", emitted_at=NOW, type="run_completed", summary=summary
        ),
    ]


def test_json_files_layout(tmp_path: Path):
    summary = _summary()
    events = _events(summary)
    JsonFilesSink(tmp_path).emit(events, summary)

    run_dir = run_dir_for(tmp_path, summary)
    event_lines = (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(event_lines) == 3
    for line in event_lines:
        EVENT_ADAPTER.validate_json(line)
    assert [json.loads(line)["type"] for line in event_lines] == [
        "offer_qualified",
        "source_failed",
        "run_completed",
    ]
    offer_lines = (run_dir / "offers.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(offer_lines) == 1
    assert QualifiedOffer.model_validate_json(offer_lines[0]).offer_id == "o1"
    assert RunSummary.model_validate_json((run_dir / "summary.json").read_text("utf-8")) == summary
    assert sorted(p.name for p in run_dir.iterdir()) == [
        "events.jsonl",
        "offers.jsonl",
        "summary.json",
    ]


def test_json_files_rerun_overwrites(tmp_path: Path):
    summary = _summary()
    sink = JsonFilesSink(tmp_path)
    sink.emit(_events(summary), summary)
    sink.emit(_events(summary), summary)
    run_dir = run_dir_for(tmp_path, summary)
    assert len((run_dir / "events.jsonl").read_text("utf-8").splitlines()) == 3


def test_json_files_failed_write_keeps_previous_file(tmp_path: Path, monkeypatch):
    summary = _summary()
    sink = JsonFilesSink(tmp_path)
    sink.emit(_events(summary), summary)
    run_dir = run_dir_for(tmp_path, summary)
    before = (run_dir / "summary.json").read_text("utf-8")

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("indijobhunter.sinks.json_files.os.replace", boom)
    with pytest.raises(OSError):
        sink.emit(_events(summary), _summary(merged_count=9))
    assert (run_dir / "summary.json").read_text("utf-8") == before
    assert not [p for p in run_dir.iterdir() if p.suffix == ".tmp"]


def test_run_dir_naming(tmp_path: Path):
    summary = _summary(run_id="abcdef12-0000-0000-0000-000000000000")
    assert run_dir_for(tmp_path, summary) == (
        tmp_path / "p1" / "runs" / "20261020T080000Z_abcdef12-0000-0000-0000-000000000000"
    )


def test_console_renders_key_facts():
    console = Console(record=True, width=160)
    summary = _summary()
    events = [
        *_events(summary)[:-1],
        _offer_event("offer_qualified", _qualified("o2", "Mid Data Engineer", 55)),
        _offer_event("offer_excluded", _excluded("o3", "city_not_accepted")),
        _offer_event("offer_excluded", _excluded("o4", "city_not_accepted")),
        _offer_event(
            "offer_excluded",
            _offer(
                "o6",
                "CDI Data Engineer",
                status=OfferStatus.EXCLUDED,
                excluded_at=FilterStage.CONTRACT,
                extracted=ExtractedOffer(
                    contract_types=[ContractType.PERMANENT],
                    work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE),
                ),
            ),
        ),
        _offer_event(
            "offer_excluded",
            _offer(
                "o5",
                "QA Engineer",
                status=OfferStatus.EXCLUDED,
                excluded_at=FilterStage.TITLE,
                title_exclusion="QA",
            ),
        ),
        _events(summary)[-1],
    ]
    ConsoleSink(console).emit(events, summary)
    text = console.export_text()
    assert "the title word QA" in text
    assert "a contract you do not take (permanent)" in text
    assert "Senior LLM Engineer" in text
    assert "91" in text
    assert "Mid Data Engineer" in text
    assert "ACME" in text
    assert "https://example.test/o1" in text
    assert "city_not_accepted" in text  # a reason with no words of its own shows as its code
    assert "broken_source" in text
    assert "connection reset" in text
    assert "💰 Cost: $0.0040  (extraction $0.0010, score $0.0030)" in text
    assert "✅ 2 offers kept out of 3 collected" in text
    assert "1  listed twice by its source" in text
    assert "💡" not in text  # offers were kept: no reason to widen the criteria
    # The best score first; each offer once.
    assert text.index("Senior LLM Engineer") < text.index("Mid Data Engineer")
    assert text.count("Senior LLM Engineer") == 1


@pytest.mark.parametrize("word", ["[remote]", "[/stage]"])
def test_console_prints_a_title_word_in_brackets_as_written(word: str):
    # The profile's own term: read as markup, "[remote]" vanished and "[/stage]" failed the output.
    console = Console(record=True, width=160)
    summary = _summary()
    excluded = _offer(
        "o5",
        "Stage",
        status=OfferStatus.EXCLUDED,
        excluded_at=FilterStage.TITLE,
        title_exclusion=word,
    )
    events = [
        *_events(summary)[:-1],
        _offer_event("offer_excluded", excluded),
        _events(summary)[-1],
    ]
    ConsoleSink(console).emit(events, summary)
    assert f"1  the title word {word}" in console.export_text()


def test_console_prints_each_offer_qualified_while_the_run_goes():
    console = Console(record=True, width=160)
    offer = _qualified("o2", "Mid Data Engineer", 55)
    ConsoleSink(console).emit_offer(_offer_event("offer_qualified", offer))
    assert console.export_text().strip() == f"⭐ 55  Mid Data Engineer · {', '.join(offer.sources)}"


def test_json_files_wait_for_the_run_to_end(tmp_path: Path):
    sink = JsonFilesSink(tmp_path)
    sink.emit_offer(_offer_event("offer_qualified", _qualified("o2", "Mid Data Engineer", 55)))
    assert list(tmp_path.iterdir()) == []  # its folder is written once, with the run


def test_console_without_offers_still_renders():
    console = Console(record=True, width=120)
    summary = _summary(failed_sources=[], total_cost_usd=0.0, cost_by_step={})
    ConsoleSink(console).emit([], summary)
    assert "$0.0000" in console.export_text()


def test_console_shows_what_each_keyword_qualified_and_found_per_source():
    console = Console(record=True, width=200)
    summary = _summary(
        search_keywords=["IA", "RAG"],
        keywords_by_source={
            "free_work": {
                "IA": KeywordYield(found=120, qualified=4),
                "RAG": KeywordYield(found=41, qualified=0),
            },
            "linkedin": {
                "IA": KeywordYield(found=30, qualified=2),
                "RAG": KeywordYield(found=0, qualified=0),
            },
        },
    )
    ConsoleSink(console).emit([], summary)
    text = console.export_text()
    assert "What each keyword found" in text
    assert "offers kept / found, per source" in text
    # A row per keyword, a column per source.
    rows = [line.split() for line in text.splitlines()]
    assert ["Keyword", "free_work", "linkedin"] in rows
    assert ["IA", "4", "/", "120", "2", "/", "30"] in rows
    assert ["RAG", "0", "/", "41", "0", "/", "0"] in rows
    assert "several keywords" in text  # duplicates across keywords are counted for each


def test_console_says_why_nothing_was_kept_and_the_most_frequent_reason():
    console = Console(record=True, width=200)
    summary = _summary(
        items_by_source={"demo": 9},
        offers_by_status={"excluded": 3},
        already_seen_count=1,
        merged_count=1,
        # Two stopped by the code filters, one sent to the AI: the run's limit.
        stopped_by_step={"pre_filter_offers": {"work_mode": 2}, "rate_relevance": {"relevance": 1}},
        failed_sources=[],
    )
    events = [
        _offer_event("offer_excluded", _excluded("o1", "work_mode_not_accepted")),
        _offer_event("offer_excluded", _excluded("o2", "work_mode_not_accepted")),
        _offer_event("offer_excluded", _excluded("o3", "country_not_accepted")),
    ]
    ConsoleSink(console).emit(events, summary)
    text = console.export_text()
    assert "🔍 No offer kept out of 9 collected" in text
    lines = [line.strip() for line in text.splitlines()]
    # Every collected offer is told: 3 excluded, 1 seen, 1 merged, and the 4 a try's limit left.
    assert lines[lines.index("📋 Why the others were left out") + 1 :][:5] == [
        "4  not analysed: beyond the run's limit of 1 offer sent to the AI",
        "2  a work mode you do not accept",
        "1  outside the countries you search",
        "1  listed twice by its source",
        "1  the same mission as another offer (merged)",
    ]
    assert "💡 The most frequent reason: a work mode you do not accept (2 of 9)" in text
    assert "p1.profile.yaml" in text


def test_console_omits_keywords_line_without_keywords():
    console = Console(record=True, width=120)
    ConsoleSink(console).emit([], _summary())
    assert "keyword" not in console.export_text().lower()


def test_build_sinks_default_names(tmp_path: Path):
    sinks = build_sinks(["json_files", "console"], _settings(tmp_path))
    assert [s.name for s in sinks] == ["json_files", "console"]


def test_unknown_sink_name(tmp_path: Path):
    with pytest.raises(ConfigError) as exc:
        build_sinks(["json_files", "mystery"], _settings(tmp_path))
    assert [i.field for i in exc.value.issues] == ["sinks.1"]


def test_json_files_records_errored_offers(tmp_path: Path):
    summary = _summary()
    events = [
        *_events(summary)[:-1],
        _offer_event("offer_error", _errored("o9", "LLM step 'score' failed: bad output")),
        _events(summary)[-1],
    ]
    JsonFilesSink(tmp_path).emit(events, summary)

    run_dir = run_dir_for(tmp_path, summary)
    event_lines = (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["type"] for line in event_lines] == [
        "offer_qualified",
        "source_failed",
        "offer_error",
        "run_completed",
    ]
    offers = [
        QualifiedOffer.model_validate_json(line)
        for line in (run_dir / "offers.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    errored = [o for o in offers if o.status is OfferStatus.ERROR]
    assert [(o.offer_id, o.error) for o in errored] == [
        ("o9", "LLM step 'score' failed: bad output")
    ]


def test_console_lists_errored_offers():
    console = Console(record=True, width=160)
    summary = _summary()
    events = [
        *_events(summary)[:-1],
        _offer_event("offer_error", _errored("o9", "LLM step 'score' failed: bad output")),
        _events(summary)[-1],
    ]
    ConsoleSink(console).emit(events, summary)
    text = console.export_text()
    assert "Offers in error" in text
    assert "Broken o9" in text
    assert "LLM step 'score' failed: bad output" in text


def test_console_prints_no_terminal_control_an_offer_carries():
    # A site's text may hold escape sequences (JSON's \u001b, HTML's &#27;): a hidden link, a
    # terminal title, lines erased. Rich drops only a few controls, never ESC.
    hostile = (
        "Dev \x1b]8;;https://elsewhere.example\x1b\\Apply\x1b]8;;\x1b\\"
        " \x1b]0;title\x1b\\ \x1b[1A\x1b[2K \x9b2J \x1bc end"
    )
    terminal = io.StringIO()
    console = Console(file=terminal, force_terminal=True, color_system=None, width=400)
    summary = _summary(failed_sources=["broken_source"])
    qualified = _qualified("o1", hostile, 91)
    qualified = qualified.model_copy(
        update={"urls_by_source": {"demo": f"https://x.example/{hostile}"}}
    )
    errored = _offer("o9", hostile, status=OfferStatus.ERROR, error=hostile)
    failure = _events(summary)[1].model_copy(update={"message": hostile})
    sink = ConsoleSink(console)
    sink.emit_offer(_offer_event("offer_qualified", qualified))
    sink.emit(
        [
            _offer_event("offer_qualified", qualified),
            _offer_event("offer_error", errored),
            failure,
            _events(summary)[-1],
        ],
        summary,
    )
    printed = terminal.getvalue()
    for control in ("\x1b", "\x9b"):
        assert control not in printed
    assert "Dev ]8;;https://elsewhere.example" in printed  # the text itself stays, inert
