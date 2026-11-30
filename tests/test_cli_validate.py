from pathlib import Path

import pytest
import yaml
from fakes import FakeSource
from typer.testing import CliRunner

from indijobhunter import cli
from indijobhunter.cli import app

runner = CliRunner()
ROOT = Path(__file__).resolve().parent.parent
PROFILE = str(ROOT / "profiles" / "example.profile.yaml")
SETTINGS = str(ROOT / "settings.example.yaml")


def test_validate_ok():
    result = runner.invoke(app, ["validate", "--profile", PROFILE, "--settings", SETTINGS])
    assert result.exit_code == 0, result.output
    assert "OK: profile 'example'" in result.output


def test_validate_closes_the_sources_it_builds(monkeypatch: pytest.MonkeyPatch):
    built: list[FakeSource] = []

    def build_one_source(config, *, only=None):
        built.append(FakeSource("free_work", supports_keywords=True))
        return built[-1:]

    monkeypatch.setattr(cli, "build_sources", build_one_source)
    result = runner.invoke(app, ["validate", "--profile", PROFILE, "--settings", SETTINGS])
    assert result.exit_code == 0, result.output
    assert [source.closed for source in built] == [True]


def test_validate_reports_errors(tmp_path):
    data = yaml.safe_load(Path(PROFILE).read_text(encoding="utf-8"))
    data["work_mode"]["max_onsite_day_per_week"] = 0
    bad = tmp_path / "bad.profile.yaml"
    bad.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = runner.invoke(app, ["validate", "--profile", str(bad), "--settings", SETTINGS])
    assert result.exit_code == 1
    assert "work_mode.max_onsite_day_per_week" in result.output


def test_validate_reports_what_a_run_needs_of_the_profile(tmp_path):
    data = yaml.safe_load(Path(PROFILE).read_text(encoding="utf-8"))
    data["work_mode"]["accepted"] = ["hybrid"]  # and no home area
    hybrid = tmp_path / "hybrid.profile.yaml"
    hybrid.write_text(yaml.safe_dump(data), encoding="utf-8")
    keywords = Path(PROFILE).with_name("example.keywords.yaml").read_text(encoding="utf-8")
    (tmp_path / "hybrid.keywords.yaml").write_text(keywords, encoding="utf-8")
    result = runner.invoke(app, ["validate", "--profile", str(hybrid), "--settings", SETTINGS])
    assert result.exit_code == 1
    assert "work_mode.home_area" in result.output


def test_validate_reports_both_files(tmp_path):
    missing = tmp_path / "missing.yaml"
    result = runner.invoke(app, ["validate", "--profile", str(missing), "--settings", str(missing)])
    assert result.exit_code == 1
    assert result.output.count("missing.yaml") >= 2


def test_validate_reports_bad_source_options(tmp_path):
    data = yaml.safe_load(Path(SETTINGS).read_text(encoding="utf-8"))
    data["sources"] = {"free_work": {"max_page": 3}, "mystery": {}}
    bad = tmp_path / "bad.settings.yaml"
    bad.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = runner.invoke(app, ["validate", "--profile", PROFILE, "--settings", str(bad)])
    assert result.exit_code == 1
    assert "bad.settings.yaml: sources.free_work.max_page" in result.output
    assert "bad.settings.yaml: sources.mystery" in result.output


def test_validate_reports_unknown_sink(tmp_path):
    data = yaml.safe_load(Path(SETTINGS).read_text(encoding="utf-8"))
    data["sinks"] = ["json_files", "mystery"]
    bad = tmp_path / "bad.settings.yaml"
    bad.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = runner.invoke(app, ["validate", "--profile", PROFILE, "--settings", str(bad)])
    assert result.exit_code == 1
    assert "bad.settings.yaml: sinks.1" in result.output


def test_validate_reports_a_bad_keywords_file_next_to_a_bad_sink(tmp_path):
    data = yaml.safe_load(Path(SETTINGS).read_text(encoding="utf-8"))
    data["sinks"] = ["mystery"]
    bad_settings = tmp_path / "bad.settings.yaml"
    bad_settings.write_text(yaml.safe_dump(data), encoding="utf-8")
    profile = tmp_path / "me.profile.yaml"
    profile.write_text(Path(PROFILE).read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "me.keywords.yaml").write_text("keywords:\n  - ' '\n", encoding="utf-8")
    result = runner.invoke(
        app, ["validate", "--profile", str(profile), "--settings", str(bad_settings)]
    )
    assert result.exit_code == 1
    assert "bad.settings.yaml: sinks.0" in result.output
    assert "me.keywords.yaml: keywords" in result.output


def test_a_profile_file_named_otherwise_is_reported(tmp_path: Path) -> None:
    misnamed = tmp_path / "me.yaml"
    misnamed.write_text(Path(PROFILE).read_text("utf-8"), "utf-8")
    result = runner.invoke(app, ["validate", "--profile", str(misnamed), "--settings", SETTINGS])
    assert result.exit_code == 1
    assert "me.yaml: <file> — a profile file is named <name>.profile.yaml" in result.output
