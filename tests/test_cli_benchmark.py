"""`indijobhunter benchmark-models`: a models file it cannot use is reported before any model is
called, and a valid one reaches the benchmark as lists of model names. `collect-sample` closes
the sources it builds. No network: the benchmark and the sources are replaced."""

import shutil
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeSource
from typer.testing import CliRunner

from indijobhunter import cli

runner = CliRunner()
ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: False)  # a local .env must not leak in
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")


def _benchmark(tmp_path: Path, models: Path) -> Any:
    profile = tmp_path / "me.profile.yaml"
    shutil.copy(ROOT / "profiles" / "example.profile.yaml", profile)
    return runner.invoke(
        cli.app,
        [
            "benchmark-models",
            "--profile",
            str(profile),
            "--settings",
            str(ROOT / "settings.example.yaml"),
            "--sample",
            str(tmp_path / "sample.jsonl"),
            "--models",
            str(models),
        ],
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("relevance: [openai/gpt-oss-20b]\n", "reference — Field required"),
        ("", "file is empty"),
        ("reference: [unclosed\n", "invalid YAML at line 2"),  # located, as every file of the app
        # One name where a list goes: each of its characters would be a candidate.
        ("reference: a/ref\nrelevance: openai/gpt-oss-20b\n", "relevance — Input should be"),
        ("reference: a/ref\njson_schema: a/ref\n", "json_schema — Input should be"),
        ("reference: a/ref\nextraction: [b/model]\n", "extraction — Extra inputs"),
    ],
    ids=["no-reference", "empty", "not-yaml", "step-not-a-list", "json-schema-not-a-list", "typo"],
)
def test_a_models_file_it_cannot_use_is_reported_without_a_traceback(
    tmp_path: Path, content: str, message: str
) -> None:
    models = tmp_path / "models.yaml"
    models.write_text(content, encoding="utf-8")
    result = _benchmark(tmp_path, models)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert message in result.output


def test_the_committed_models_file_reaches_the_benchmark_as_lists_of_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    def benchmark(*args: Any, **kwargs: Any) -> str:
        calls.append({"reference": args[3], "candidates": args[4]})
        return "report"

    monkeypatch.setattr(cli, "load_sample", lambda path: [])
    monkeypatch.setattr(cli, "benchmark_models", benchmark)
    monkeypatch.setattr(cli, "format_report", lambda report: report)
    result = _benchmark(tmp_path, ROOT / "evals" / "benchmark-models.yaml")
    assert result.exit_code == 0, result.output
    [call] = calls
    assert "/" in call["reference"]
    assert set(call["candidates"]) == {"relevance", "extract", "score"}
    for names in call["candidates"].values():
        assert names and all(isinstance(name, str) and "/" in name for name in names)


def test_collect_sample_closes_its_sources_whatever_the_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[FakeSource] = []

    def build_one_source(config: Any, *, only: Any = None) -> list[FakeSource]:
        built.append(FakeSource("free_work"))
        return built[-1:]

    def collect() -> Any:
        return runner.invoke(
            cli.app,
            [
                "collect-sample",
                "--profile",
                str(ROOT / "profiles" / "example.profile.yaml"),
                "--settings",
                str(ROOT / "settings.example.yaml"),
                "--out",
                str(tmp_path / "sample.jsonl"),
                "--keyword",
                "LLM",
            ],
        )

    monkeypatch.setattr(cli, "build_sources", build_one_source)
    result = collect()
    assert result.exit_code == 0, result.output

    def fail(*args: Any) -> Any:
        raise RuntimeError("the collection broke")

    monkeypatch.setattr(cli, "collect_sample", fail)
    assert isinstance(collect().exception, RuntimeError)
    assert [source.closed for source in built] == [True, True]
