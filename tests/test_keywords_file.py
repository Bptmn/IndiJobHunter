from pathlib import Path

import pytest

from indijobhunter.config.errors import ConfigError
from indijobhunter.config.keywords import (
    keywords_path_for,
    load_search_keywords,
    write_search_keywords,
)

ROOT = Path(__file__).parent.parent


def test_keywords_file_sits_next_to_its_profile() -> None:
    assert keywords_path_for(Path("profiles/me.profile.yaml")) == Path("profiles/me.keywords.yaml")
    assert keywords_path_for(Path("x/other.yaml")) == Path("x/other.keywords.yaml")


def test_the_example_profile_has_valid_keywords() -> None:
    assert load_search_keywords(keywords_path_for(ROOT / "profiles" / "example.profile.yaml"))


def test_keywords_are_stripped(tmp_path: Path) -> None:
    path = tmp_path / "a.keywords.yaml"
    path.write_text("keywords: ['  RAG ', agent IA]\n", encoding="utf-8")
    assert load_search_keywords(path) == ["RAG", "agent IA"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("keywords: []\n", "at least 1"),
        ("keywords: [RAG, '  ']\n", "blank"),
        ("keywords: [RAG, rag]\n", "listed twice"),
        (f"keywords: [{'x' * 41}]\n", "longer than 40"),
        (f"keywords: [{', '.join(f'k{n}' for n in range(11))}]\n", "at most 10"),
        ("keyword: [RAG]\n", "keyword"),
    ],
)
def test_invalid_files_are_reported_with_their_field(
    tmp_path: Path, content: str, message: str
) -> None:
    path = tmp_path / "a.keywords.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_search_keywords(path)


def test_a_missing_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        load_search_keywords(tmp_path / "none.keywords.yaml")


def test_written_file_reads_back(tmp_path: Path) -> None:
    path = tmp_path / "a.keywords.yaml"
    write_search_keywords(path, ["IA générative", "RAG"], "me")
    assert load_search_keywords(path) == ["IA générative", "RAG"]
    assert "IA générative" in path.read_text("utf-8")  # readable, not escaped
