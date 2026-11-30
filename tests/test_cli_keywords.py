import shutil
from pathlib import Path

import pytest
from fakes import ScriptedLLM
from langchain_core.messages import BaseMessage
from pydantic import BaseModel
from typer.testing import CliRunner

from indijobhunter import cli
from indijobhunter.analysis.search_keywords import SearchKeywordsOutput
from indijobhunter.config.keywords import load_search_keywords
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMStepError

runner = CliRunner()
ROOT = Path(__file__).parent.parent
EXAMPLE_PROFILE = ROOT / "profiles" / "example.profile.yaml"
SETTINGS = ROOT / "settings.example.yaml"


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: False)  # a local .env must not leak in
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")


@pytest.fixture
def profile_path(tmp_path: Path) -> Path:
    """A copy of the example profile, without a keywords file next to it."""
    path = tmp_path / "me.profile.yaml"
    shutil.copy(EXAMPLE_PROFILE, path)
    return path


def _keywords_file(profile_path: Path) -> Path:
    return profile_path.with_name("me.keywords.yaml")


def _keywords(profile_path: Path, *extra: str):
    return runner.invoke(
        cli.app, ["keywords", "--profile", str(profile_path), "--settings", str(SETTINGS), *extra]
    )


def _llm(keywords: list[str]) -> ScriptedLLM:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return SearchKeywordsOutput(
            keywords=keywords,
            title_exclusions=["Télévendeur"],
            rationale="Covers the agent market.",
        )

    return ScriptedLLM({"search_keywords": handler}, cost_usd=0.0004)


def _forbidden(models: object) -> ScriptedLLM:
    raise AssertionError("the LLM must not be called")


# Showing the file -----------------------------------------------------------------------


def test_without_a_file_says_how_to_create_it(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "RoutedLLMClient", _forbidden)
    result = _keywords(profile_path)
    assert result.exit_code == 0, result.output
    assert "No keywords file yet" in result.output
    assert "--generate" in result.output
    assert not _keywords_file(profile_path).exists()


def test_shows_the_keywords_of_the_file(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "RoutedLLMClient", _forbidden)
    _keywords_file(profile_path).write_text("keywords: [RAG, agent IA]\n", encoding="utf-8")
    result = _keywords(profile_path)
    assert result.exit_code == 0, result.output
    assert "  RAG\n  agent IA\n" in result.output


def test_an_invalid_file_is_reported(profile_path: Path) -> None:
    _keywords_file(profile_path).write_text("keywords: [RAG, rag]\n", encoding="utf-8")
    result = _keywords(profile_path)
    assert result.exit_code == 1
    assert "listed twice" in result.output


# Generating it --------------------------------------------------------------------------


def test_generate_writes_an_editable_file(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "RoutedLLMClient", lambda models: _llm([" RAG ", "rag", "MCP"]))
    result = _keywords(profile_path, "--generate")

    assert result.exit_code == 0, result.output
    path = _keywords_file(profile_path)
    assert load_search_keywords(path) == ["RAG", "MCP"]
    assert path.read_text("utf-8").startswith("# Search keywords of profile")
    assert "Rationale: Covers the agent market." in result.output
    assert "title_exclusions" in result.output and "  Télévendeur" in result.output  # printed only
    assert "Cost: $0.0004" in result.output


def test_generate_writes_the_first_ten_and_prints_the_others(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file holds 10 keywords at most (`MAX_KEYWORDS`): of the 20 the step may propose, the most
    useful come first and are written, the others printed to swap in by hand."""
    proposed = [f"keyword {n}" for n in range(14)]
    monkeypatch.setattr(cli, "RoutedLLMClient", lambda models: _llm(proposed))
    result = _keywords(profile_path, "--generate")

    assert result.exit_code == 0, result.output
    assert load_search_keywords(_keywords_file(profile_path)) == proposed[:10]
    assert "past the 10 a file holds" in result.output
    assert all(f"  {keyword}" in result.output for keyword in proposed[10:])


def test_generate_never_replaces_a_file_without_overwrite(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _keywords_file(profile_path)
    path.write_text("keywords: [mine]\n", encoding="utf-8")
    monkeypatch.setattr(cli, "RoutedLLMClient", _forbidden)
    result = _keywords(profile_path, "--generate")
    assert result.exit_code == 1
    assert "--overwrite" in result.output
    assert load_search_keywords(path) == ["mine"]

    monkeypatch.setattr(cli, "RoutedLLMClient", lambda models: _llm(["RAG"]))
    result = _keywords(profile_path, "--generate", "--overwrite")
    assert result.exit_code == 0, result.output
    assert load_search_keywords(path) == ["RAG"]


def test_generate_checks_credentials_first(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    result = _keywords(profile_path, "--generate")
    assert result.exit_code == 1
    assert "OPENROUTER_API_KEY" in result.output


def test_a_failed_generation_writes_nothing(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unpriced = StepCost(step="search_keywords", model="m", input_tokens=10, output_tokens=0)

    def failing(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        raise LLMStepError("search_keywords", ValueError("unparseable"), [unpriced])

    monkeypatch.setattr(
        cli, "RoutedLLMClient", lambda models: ScriptedLLM({"search_keywords": failing})
    )
    result = _keywords(profile_path, "--generate")
    assert result.exit_code == 1
    assert "search_keywords" in result.output
    assert "Cost: $0.0000" in result.output  # an unknown cost counts as zero, not a crash
    assert not _keywords_file(profile_path).exists()


def test_generate_rejects_keywords_emptied_by_post_processing(
    profile_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "RoutedLLMClient", lambda models: _llm(["   ", "y" * 80]))
    result = _keywords(profile_path, "--generate")
    assert result.exit_code == 1
    assert "No usable keyword" in result.output
    assert not _keywords_file(profile_path).exists()


def test_generate_reports_an_invalid_profile(tmp_path: Path) -> None:
    broken = tmp_path / "broken.profile.yaml"
    broken.write_text("looking_for: x\n", encoding="utf-8")
    result = _keywords(broken, "--generate")
    assert result.exit_code == 1
