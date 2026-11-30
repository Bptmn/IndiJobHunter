import signal
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeSink, realistic_llm
from graph_runs import new_offers_source
from langgraph.store.memory import InMemoryStore
from typer.testing import CliRunner

from indijobhunter import cli
from indijobhunter.cli import stopping
from indijobhunter.cli.stopping import stop_on_ctrl_c
from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.parameter_store import RunParameters
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import load_settings
from indijobhunter.domain.output import KeywordYield, RunResult, RunSummary, TriageLearning
from indijobhunter.runner import (
    RunnerError,
    RunOptions,
    SinkError,
    StageProgress,
    run_watch_pass_with_parameters,
)

runner = CliRunner()
ROOT = Path(__file__).resolve().parent.parent
PROFILE = str(ROOT / "profiles" / "example.profile.yaml")
SETTINGS = str(ROOT / "settings.example.yaml")
RUN_ID = "0b7e4c1a-5d3f-4e2b-9a61-7c8d2f1e3b45"


def _summary(failed: list[str] | None = None) -> RunSummary:
    now = datetime.now(UTC)
    return RunSummary(
        run_id=RUN_ID,
        profile_key="example",
        started_at=now,
        finished_at=now,
        dry_run=False,
        items_by_source={"free_work": 9},
        qualified_by_source={"free_work": 1},
        search_keywords=["llm"],
        keywords_by_source={"free_work": {"llm": KeywordYield(found=9, qualified=1)}},
        offers_by_status={"qualified": 2, "excluded": 1},
        merged_count=1,
        already_seen_count=5,
        stopped_by_step={"pre_filter_offers": {"title": 1}},
        failed_sources=failed or [],
        cost_by_step={},
        total_cost_usd=0.0123,
        triage_learning=TriageLearning(outcome="too_few", decisions=0, patterns=0),
    )


def _result(summary: RunSummary) -> RunResult:
    return RunResult(summary=summary, offers=[])


def _announcing(error: BaseException):
    """A `run_watch_pass` stand-in that announces the run id (as the real one does), then fails."""

    def failing(profile: Path, settings: Path, options: RunOptions, **kwargs: Any) -> RunResult:
        kwargs["on_run_started"](RUN_ID, datetime.now(UTC))
        raise error

    return failing


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[RunOptions]:
    seen: list[RunOptions] = []

    def fake_run_watch_pass(
        profile: Path, settings: Path, options: RunOptions, **kwargs: Any
    ) -> RunResult:
        seen.append(options)
        kwargs["on_run_started"](RUN_ID, datetime.now(UTC))
        return _result(_summary())

    monkeypatch.setattr(cli, "run_watch_pass", fake_run_watch_pass)
    return seen


def _run(*extra: str):
    return runner.invoke(cli.app, ["run", "--profile", PROFILE, "--settings", SETTINGS, *extra])


def test_exit_code_when_source_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "run_watch_pass", lambda *a, **k: _result(_summary(["other_source"])))
    result = _run()
    assert result.exit_code == 2
    assert (
        f"Run {RUN_ID} done: 5 listed twice, 1 merged, 2 qualified, 1 excluded, "
        "0 errors, 1 failed sources, $0.0123" in (result.output)
    )


def test_success_exit_code_and_final_line(calls: list[RunOptions]) -> None:
    result = _run()
    assert result.exit_code == 0, result.output
    assert (
        f"Run {RUN_ID} done: 5 listed twice, 1 merged, 2 qualified, 1 excluded, "
        "0 errors, 0 failed sources, $0.0123" in (result.output)
    )


def test_final_line_counts_errored_offers(monkeypatch: pytest.MonkeyPatch) -> None:
    summary = _summary().model_copy(
        update={"offers_by_status": {"qualified": 2, "excluded": 1, "error": 3}}
    )
    monkeypatch.setattr(cli, "run_watch_pass", lambda *a, **k: _result(summary))
    result = _run()
    assert result.exit_code == 0, result.output
    assert (
        f"Run {RUN_ID} done: 5 listed twice, 1 merged, 2 qualified, 1 excluded, "
        "3 errors, 0 failed" in result.output
    )


def test_options_are_forwarded(calls: list[RunOptions]) -> None:
    result = _run("--source", "free_work", "--source", "other_source", "--limit", "5")
    assert result.exit_code == 0, result.output
    (options,) = calls
    assert options.only_sources == ["free_work", "other_source"]
    assert options.limit == 5
    assert options.dry_run is True


def test_a_run_without_options_reads_every_source_without_limit(calls: list[RunOptions]) -> None:
    result = _run()
    assert result.exit_code == 0, result.output
    (options,) = calls
    assert (options.only_sources, options.limit, options.dry_run) == (None, None, False)


@pytest.mark.parametrize(
    "error",
    [
        ConfigError(Path("settings.yaml"), [ConfigIssue(field="sources", message="bad")]),
        RunnerError("a run is already in progress"),
        SinkError("console", RuntimeError("disk full")),
    ],
)
def test_configuration_and_sink_errors_exit_1_without_traceback(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def failing(*_: Any, **__: Any) -> RunSummary:
        raise error

    monkeypatch.setattr(cli, "run_watch_pass", failing)
    result = _run()
    assert result.exit_code == 1
    assert "Traceback" not in result.output
    assert str(error) in result.output


def test_run_id_is_announced_on_stderr_before_the_result(calls: list[RunOptions]) -> None:
    result = _run()
    assert result.exit_code == 0, result.output
    assert f"Run {RUN_ID} started" in result.stderr
    assert "started" not in result.stdout


def test_ctrl_c_stops_the_run_at_its_next_step(
    monkeypatch: pytest.MonkeyPatch, profile: Profile
) -> None:
    """Ctrl+C while offers are being rated: the ratings going end, no offer goes on to its
    extraction or score nor starts its rating, nothing is remembered, and the exit code is 130."""
    store = InMemoryStore()
    llm = realistic_llm(profile)
    rate = llm.handlers["relevance"]
    stops: list[threading.Event] = []
    first_rating = threading.Lock()
    ratings: list[int] = []

    def rate_with_a_ctrl_c(schema: Any, messages: Any) -> Any:
        with first_rating:
            ratings.append(1)
            first = len(ratings) == 1
        if first:
            signal.raise_signal(signal.SIGINT)  # the user's Ctrl+C, while the branches go
        stops[0].wait(5)  # each rating going ends once the run is asked to stop
        return rate(schema, messages)

    llm.handlers["relevance"] = rate_with_a_ctrl_c
    offers = 40  # more than the branches that go at once

    def run_on_fakes(profile_path: Path, settings_path: Path, options: RunOptions, **kwargs: Any):
        stops.append(kwargs["stop_requested"])
        parameters = RunParameters(
            profile_key="me",
            profile=profile,
            settings=load_settings(Path(SETTINGS)),
            search_keywords=["RAG"],
        )
        return run_watch_pass_with_parameters(
            parameters,
            options,
            llm=llm,
            sources=[new_offers_source(offers)],
            sinks=[FakeSink()],
            store=store,
            **kwargs,
        )

    monkeypatch.setattr(cli, "run_watch_pass", run_on_fakes)
    result = _run()
    assert result.exit_code == 130, result.output
    assert "Stopping: each source ends at its next request, each offer ends its current" in (
        result.stderr
    )
    assert "Run stopped: no result written" in result.stderr
    assert {step for step, _ in llm.calls} == {"relevance"}  # no extraction nor score after it
    assert len(llm.calls) < offers  # the offers not started were never rated
    assert store.search(("me",), limit=1000) == []  # no offer, cursor nor keyword remembered
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler  # Python's, back


class _Quit(Exception):
    """`os._exit` in a test: the process would end there."""


def test_a_second_ctrl_c_quits_at_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """LangGraph's executor and Python's exit both wait for the threads going: a second press
    ends the process without waiting for them."""

    def quit_now(code: int) -> None:
        raise _Quit(code)

    monkeypatch.setattr(stopping.os, "_exit", quit_now)
    with stop_on_ctrl_c() as ctrl_c, pytest.raises(_Quit) as quit_:
        signal.raise_signal(signal.SIGINT)
        assert ctrl_c.stop.is_set()
        signal.raise_signal(signal.SIGINT)
    assert quit_.value.args == (130,)
    err = capsys.readouterr().err
    assert "Ctrl+C again to quit at once." in err
    assert "Quitting now: what the run already wrote stays" in err


def test_a_ctrl_c_once_the_run_writes_its_results_says_it_ends_once_they_are_written(
    capsys: pytest.CaptureFixture[str],
) -> None:
    shown: list[str] = []
    with stop_on_ctrl_c() as ctrl_c:
        show = ctrl_c.watching(lambda progress: shown.append(progress.node))
        show(StageProgress(node="emit_and_commit", event="started", at=datetime.now(UTC)))
        signal.raise_signal(signal.SIGINT)
    assert shown == ["emit_and_commit"]  # the progress still shown
    err = capsys.readouterr().err
    assert "The run is writing its results: it ends once they are written." in err
    assert "nothing else starts" not in err


def test_a_run_that_ends_after_a_late_ctrl_c_says_its_results_are_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run_asked_to_stop_too_late(
        profile: Path, settings: Path, options: RunOptions, **kwargs: Any
    ) -> RunResult:
        kwargs["stop_requested"].set()  # as a press while the run writes its results
        return _result(_summary())

    monkeypatch.setattr(cli, "run_watch_pass", run_asked_to_stop_too_late)
    result = _run()
    assert result.exit_code == 0, result.output
    assert "Asked to stop as the run was writing its results: they are written." in result.stderr
    assert f"Run {RUN_ID} done" in result.stdout
