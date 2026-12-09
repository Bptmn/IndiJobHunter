from collections.abc import Callable

import psycopg
import pytest
import uvicorn
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from indijobhunter import cli
from indijobhunter.api.demo import SECRETS_A_DEMO_REFUSES
from indijobhunter.database import DatabaseNewerThanCodeError


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    *arguments: str,
    migrations: Callable[[str], list[str]] = lambda url: [],
) -> tuple[object, dict]:
    """The command run up to the server's start, with `migrations` as the schema's update (no
    database is reached)."""
    served: dict = {}

    def fake_run(app, host: str, port: int, timeout_graceful_shutdown: int) -> None:
        served.update(app=app, host=host, port=port, drain=timeout_graceful_shutdown)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    monkeypatch.setattr("indijobhunter.database.apply_migrations", migrations)
    result = CliRunner().invoke(cli.app, ["api", *arguments])
    return result, served


def _set_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDIJOBHUNTER_DATABASE_URL", "postgresql://api@127.0.0.1:54322/postgres")
    monkeypatch.setenv("INDIJOBHUNTER_APP_PASSWORD", "a-password-of-the-app")
    monkeypatch.delenv("INDIJOBHUNTER_LANGSMITH_PROJECT_URL", raising=False)


def test_the_api_needs_its_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in cli.API_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    result, served = _serve(monkeypatch)
    assert result.exit_code == 1
    assert "INDIJOBHUNTER_DATABASE_URL, INDIJOBHUNTER_APP_PASSWORD" in result.output
    assert served == {}


def test_the_api_does_not_start_with_a_short_password(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_environment(monkeypatch)
    monkeypatch.setenv("INDIJOBHUNTER_APP_PASSWORD", "too short")
    result, served = _serve(monkeypatch)
    assert result.exit_code == 1
    assert "INDIJOBHUNTER_APP_PASSWORD: the app's password needs 15 characters" in result.output
    assert "too short" not in result.output
    assert served == {}


def test_the_api_listens_on_this_machine_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_environment(monkeypatch)
    result, served = _serve(monkeypatch, "--port", "8123")
    assert result.exit_code == 0, result.output
    assert (served["host"], served["port"]) == ("127.0.0.1", 8123)
    # Requests held at a stop are not waited for without end: the runs' pause comes after.
    assert served["drain"] == cli.REQUEST_DRAIN_SECONDS


def test_the_api_refuses_requests_without_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_environment(monkeypatch)
    result, served = _serve(monkeypatch, "--host", "0.0.0.0")
    assert result.exit_code == 0, result.output
    assert served["host"] == "0.0.0.0"
    assert TestClient(served["app"]).get("/profile").status_code == 401


def _set_demo_environment(monkeypatch: pytest.MonkeyPatch, database_is_someones: bool) -> None:
    """A demo's environment, without keys, over a database a demo wrote or someone's own."""
    _set_environment(monkeypatch)
    monkeypatch.setenv("INDIJOBHUNTER_DEMO", "true")
    for name in SECRETS_A_DEMO_REFUSES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: False)  # a local .env must not leak in
    monkeypatch.setattr(
        "indijobhunter.api.demo.holds_data_a_demo_did_not_write", lambda url: database_is_someones
    )


def test_a_demo_starts_without_keys_and_writes_its_data_again_every_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_demo_environment(monkeypatch, database_is_someones=False)
    resets: list[str] = []
    monkeypatch.setattr("indijobhunter.api.demo.reset_demo", resets.append)
    result, served = _serve(monkeypatch)
    assert result.exit_code == 0, result.output
    services = served["app"].state.services
    assert services.demo is True
    # Starting again from zero writes the demo's data again, rather than leaving it empty.
    services.delete_all_data()
    assert resets == ["postgresql://api@127.0.0.1:54322/postgres"]
    # The daily reset waits for no run to go, as starting again does.
    through_the_runs: list[object] = []
    monkeypatch.setattr(services.runs, "delete_all_data_while_idle", through_the_runs.append)
    assert services.demo_reset.reset_if_due() is True
    assert len(through_the_runs) == 1 and len(resets) == 1
    through_the_runs[0]()  # type: ignore[operator]
    assert len(resets) == 2


def test_a_demo_does_not_start_on_a_database_holding_someone_s_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_demo_environment(monkeypatch, database_is_someones=True)
    result, served = _serve(monkeypatch)
    assert result.exit_code == 1
    assert "give the demo a database of its own" in result.output
    assert served == {}


def test_a_demo_does_not_start_with_a_key_in_its_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_environment(monkeypatch)
    monkeypatch.setenv("INDIJOBHUNTER_DEMO", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-a-key-of-the-owner")
    result, served = _serve(monkeypatch)
    assert result.exit_code == 1
    assert (
        "A demo opens the app to anyone, so it starts without OPENROUTER_API_KEY" in result.output
    )
    assert "sk-or-a-key-of-the-owner" not in result.output
    assert served == {}


def test_the_api_is_no_demo_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_environment(monkeypatch)
    monkeypatch.delenv("INDIJOBHUNTER_DEMO", raising=False)
    result, served = _serve(monkeypatch)
    assert result.exit_code == 0, result.output
    services = served["app"].state.services
    assert (services.demo, services.demo_reset) == (False, None)


def test_the_api_refuses_a_langsmith_address_that_is_no_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_environment(monkeypatch)
    monkeypatch.setenv("INDIJOBHUNTER_LANGSMITH_PROJECT_URL", "https://eu.smith.langchain.com/o/x")
    migrated: list[str] = []
    result, served = _serve(monkeypatch, migrations=lambda url: migrated.append(url) or [])
    assert result.exit_code == 1
    assert "INDIJOBHUNTER_LANGSMITH_PROJECT_URL" in result.output
    assert served == {}
    assert migrated == []  # refused before the schema is touched


def test_the_api_keeps_the_langsmith_project_for_the_offers_links(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_environment(monkeypatch)
    project = "https://eu.smith.langchain.com/o/org/projects/p/project"
    monkeypatch.setenv("INDIJOBHUNTER_LANGSMITH_PROJECT_URL", project)
    result, served = _serve(monkeypatch)
    assert result.exit_code == 0, result.output
    assert served["app"].state.services.langsmith_project_url == project


def test_the_api_reads_no_settings_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its settings are in its database, edited in the interface: no file to name or to break."""
    _set_environment(monkeypatch)
    result, served = _serve(monkeypatch, "--settings", "settings.yaml")
    assert result.exit_code == 2
    assert "No such option" in result.output
    assert served == {}


def test_the_api_brings_the_schema_up_to_date_before_it_listens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_environment(monkeypatch)
    asked: list[str] = []

    def migrations(url: str) -> list[str]:
        asked.append(url)
        return ["0001_schema.sql"]

    result, served = _serve(monkeypatch, migrations=migrations)
    assert result.exit_code == 0, result.output
    assert asked == ["postgresql://api@127.0.0.1:54322/postgres"]
    assert "Applied the migration 0001_schema.sql" in result.output
    assert served


def test_the_api_does_not_start_on_a_database_a_newer_version_updated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_environment(monkeypatch)

    def newer(url: str) -> list[str]:
        raise DatabaseNewerThanCodeError(["0009_from_a_newer_version.sql"])

    result, served = _serve(monkeypatch, migrations=newer)
    assert result.exit_code == 1
    assert "The API does not start: the database was updated by a newer version" in result.output
    assert "0009_from_a_newer_version.sql" in result.output
    assert served == {}


def test_the_api_does_not_listen_without_its_database(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_environment(monkeypatch)

    def unreachable(url: str) -> list[str]:
        raise psycopg.OperationalError("connection refused")

    result, served = _serve(monkeypatch, migrations=unreachable)
    assert result.exit_code == 1
    assert "The database's schema could not be brought up to date" in result.output
    assert served == {}
