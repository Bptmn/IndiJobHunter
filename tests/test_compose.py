"""The compose file (docs/deployment.md): what a deployment relies on, checked without Docker
(`scripts/check-images.sh` starts it for real). Only the interface is published, on this machine
by default; the API answers to the name the interface's nginx sends /api/ to; the database gives
the app a login of its own, through a script whose mode survives a YAML 1.2 rewrite; a run going
has the time to pause before the API stops; the CI tests on the same Postgres, with the uv the
API's image is built with; the interface shows the version the API is built with."""

import json
import re
import tomllib
from pathlib import Path

import yaml

from indijobhunter.api.periodic_check import STOP_WAIT_SECONDS
from indijobhunter.api.run_manager import PAUSE_WAIT_SECONDS
from indijobhunter.cli import REQUEST_DRAIN_SECONDS

ROOT = Path(__file__).parent.parent
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))
SERVICES = COMPOSE["services"]


def test_only_the_interface_is_published_and_on_this_machine_by_default() -> None:
    assert "ports" not in SERVICES["db"]
    assert "ports" not in SERVICES["api"]
    assert SERVICES["web"]["ports"] == ["${INDIJOBHUNTER_ADDRESS:-127.0.0.1:8080}:8080"]


def test_the_api_answers_to_the_name_the_interface_sends_api_to() -> None:
    nginx = (ROOT / "web" / "nginx" / "default.conf").read_text("utf-8")
    [host] = re.findall(r"proxy_pass http://([a-z-]+):8000", nginx)
    assert SERVICES["api"]["networks"]["default"]["aliases"] == [host]


def test_the_api_reaches_the_database_with_the_apps_own_login() -> None:
    environment = SERVICES["api"]["environment"]
    assert (
        environment["INDIJOBHUNTER_DATABASE_URL"]
        == "postgresql://indijobhunter@db:5432/indijobhunter"
    )
    # Apart from the URL, so the password holds any character.
    assert environment["PGPASSWORD"] == "${INDIJOBHUNTER_DATABASE_PASSWORD}"
    assert "INDIJOBHUNTER_APP_PASSWORD" in environment  # required: the API does not start without
    [mounted] = SERVICES["db"]["configs"]
    assert mounted["target"].startswith("/docker-entrypoint-initdb.d/")
    init = COMPOSE["configs"][mounted["source"]]["content"]
    assert "create role indijobhunter login password :'password';" in init
    assert "create database indijobhunter owner indijobhunter;" in init
    assert "alter role postgres password null;" in init
    assert "superuser" not in init


def test_the_database_login_script_keeps_its_mode_when_a_tool_rewrites_the_file() -> None:
    # Compose and YAML 1.2 tools (Dokploy rewrites the file to add its domain) read `0o555` alike;
    # `0555` is octal to Compose but the decimal 555 to YAML 1.2, an unreadable script. PyYAML
    # (YAML 1.1) leaves `0o555` as text.
    [mounted] = SERVICES["db"]["configs"]
    assert mounted["mode"] == "0o555"


def test_the_api_starts_once_the_database_answers_and_the_interface_once_the_api_does() -> None:
    assert SERVICES["api"]["depends_on"]["db"]["condition"] == "service_healthy"
    assert SERVICES["web"]["depends_on"]["api"]["condition"] == "service_healthy"
    for name in ("db", "api"):
        # Often while it starts, then rarely: each check of the API writes a line in its log.
        check = SERVICES[name]["healthcheck"]
        assert (check["start_interval"], check["interval"]) == ("2s", "60s")


def test_a_transaction_left_open_ends_but_an_idle_connection_stays() -> None:
    command = SERVICES["db"]["command"]
    assert "idle_in_transaction_session_timeout=5min" in command
    # A run's lock is held by a connection that sits idle for the run's length.
    assert not any("idle_session_timeout" in part for part in command)


def test_a_run_going_has_the_time_to_pause_before_the_api_stops() -> None:
    # On SIGTERM: the requests held, the three background tasks, then the runs' pause.
    stopping = REQUEST_DRAIN_SECONDS + 3 * STOP_WAIT_SECONDS + PAUSE_WAIT_SECONDS
    grace = SERVICES["api"]["stop_grace_period"]
    assert grace.endswith("s") and int(grace[:-1]) > stopping


def test_the_api_and_the_interface_hold_no_privilege() -> None:
    for name in ("api", "web"):
        assert SERVICES[name]["cap_drop"] == ["ALL"]
        assert SERVICES[name]["security_opt"] == ["no-new-privileges:true"]
        assert SERVICES[name]["read_only"] is True
        assert SERVICES[name]["tmpfs"] == ["/tmp"]


def test_the_database_gains_no_privilege_once_it_dropped_to_its_user() -> None:
    assert SERVICES["db"]["security_opt"] == ["no-new-privileges:true"]


def test_the_database_password_never_reaches_a_command_line() -> None:
    script = COMPOSE["configs"]["create-app-login"]["content"]
    assert "\\getenv password INDIJOBHUNTER_DATABASE_PASSWORD" in script
    assert "-v password=" not in script


def test_every_service_starts_again_with_the_machine() -> None:
    assert {service["restart"] for service in SERVICES.values()} == {"unless-stopped"}


def test_ci_tests_the_database_on_the_compose_files_postgres() -> None:
    """The CI's database service is the image a deployment runs, digest included: a Dependabot
    update of the compose file fails here until the workflow follows."""
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    assert workflow["jobs"]["database"]["services"]["postgres"]["image"] == SERVICES["db"]["image"]


def test_ci_installs_the_api_images_uv() -> None:
    """The CI's uv is the one the API's image is built with, never the latest release: a
    Dependabot update of the image fails here until the workflow follows."""
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    image = re.search(r"ghcr\.io/astral-sh/uv:([\d.]+)@", (ROOT / "Dockerfile").read_text("utf-8"))
    assert image is not None
    installs = [
        step["with"]["version"]
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if step.get("uses", "").startswith("astral-sh/setup-uv@")
    ]
    assert installs and set(installs) == {image.group(1)}


def test_the_interface_shows_the_version_the_api_is_built_with() -> None:
    """The two images come from one commit: the menu shows `web/package.json`'s version
    (`web/vite.config.ts`), which a release moves with `pyproject.toml`'s, the package's."""
    package = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    interface = json.loads((ROOT / "web" / "package.json").read_text("utf-8"))["version"]
    assert interface == package
