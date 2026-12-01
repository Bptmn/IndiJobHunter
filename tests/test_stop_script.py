"""stop.sh, which stops the whole app ./start.sh started, run against a stand-in `docker`: it stops
the three services and keeps everything, says when a run going pauses, stops nothing when the app
or Docker is not running, and deletes nothing. Each test runs under the machine's `sh` and, where
it is installed, under dash, the smallest POSIX shell."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT_TIMEOUT = 30
# The tools the script needs beside docker; Docker itself is installed elsewhere.
SYSTEM_PATH = "/usr/bin:/bin"
SHELLS = ["sh", *(["dash"] if shutil.which("dash") else [])]
# Each call is logged with the folder it ran in and the database's password Compose was given.
DOCKER = """#!/bin/bash
echo "in=$PWD password=${INDIJOBHUNTER_DATABASE_PASSWORD:-} $*" >>"$LOG"
case "$*" in
  info) [ -z "${DOCKER_DOWN:-}" ] || { echo "Cannot connect to the Docker daemon" >&2; exit 1; } ;;
  "compose ps --quiet --status running --status restarting")
    [ -z "${PS_FAILS:-}" ] || exit 1
    [ -z "${RUNNING:-}" ] || echo "$RUNNING" ;;
  "compose exec -T db psql "*) cat >/dev/null; echo "${RUN_GOING:-f}" ;;
  "compose stop")
    [ "${STOP_EXIT:-0}" = 0 ] || echo "Error response from daemon: cannot stop container" >&2
    exit "${STOP_EXIT:-0}" ;;
esac
"""


class Folder:
    """The script copied to a folder of its own, beside a .env, run from another folder."""

    def __init__(self, tmp_path: Path, shell: str) -> None:
        self.shell = shell
        self.path = tmp_path / "repository"
        self.path.mkdir()
        shutil.copy(ROOT / "stop.sh", self.path / "stop.sh")
        (self.path / ".env").write_text("OPENROUTER_API_KEY=a-key\n", "utf-8")
        self.log = tmp_path / "calls.log"
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(DOCKER, "utf-8")
        (self.bin / "docker").chmod(0o755)
        self.elsewhere = tmp_path / "elsewhere"
        self.elsewhere.mkdir()

    def stop(self, **docker: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.shell, str(self.path / "stop.sh")],
            cwd=self.elsewhere,
            env={"PATH": f"{self.bin}:{SYSTEM_PATH}", "LOG": str(self.log), **docker},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=SCRIPT_TIMEOUT,
        )

    def calls(self) -> list[str]:
        return self.log.read_text("utf-8").splitlines() if self.log.exists() else []

    def commands(self) -> list[str]:
        """What docker was asked, without the folder and password each call is logged with."""
        return [call.split(" ", 2)[2] for call in self.calls()]


@pytest.fixture(params=SHELLS)
def folder(tmp_path: Path, request: pytest.FixtureRequest) -> Folder:
    return Folder(tmp_path, request.param)


def test_the_script_is_executable() -> None:
    assert os.access(ROOT / "stop.sh", os.X_OK)


def test_a_running_app_stops_and_keeps_everything(folder: Folder) -> None:
    done = folder.stop(RUNNING="0123456789ab")
    assert done.returncode == 0, done.stderr
    assert folder.commands()[-1] == "compose stop"
    # Nothing removed: no container, no network, no volume.
    assert not [command for command in folder.commands() if " down" in command or "rm" in command]
    assert "IndiJobHunter is stopped" in done.stdout
    assert "even after the computer restarts, until ./start.sh" in done.stdout
    assert "no daily run takes place until then" in done.stdout
    assert f"Start it again: ./start.sh, in {folder.path}." in done.stdout
    assert "A run is going" not in done.stdout


def test_compose_runs_in_the_script_s_folder_with_placeholder_passwords(folder: Folder) -> None:
    """Run from anywhere; .env may have lost the passwords Compose requires to read its file."""
    folder.stop(RUNNING="0123456789ab")
    compose_calls = [call for call in folder.calls() if " compose " in call]
    assert compose_calls
    for call in compose_calls:
        assert call.startswith(f"in={folder.path} password=- ")


def test_a_run_going_is_said_to_pause_and_start_again(folder: Folder) -> None:
    done = folder.stop(RUNNING="0123456789ab", RUN_GOING="t")
    assert done.returncode == 0, done.stderr
    assert "A run is going: it pauses now and starts again where it was" in done.stdout
    assert "up to a minute" in done.stdout
    assert folder.commands()[-1] == "compose stop"


def test_an_app_not_running_is_left_alone(folder: Folder) -> None:
    done = folder.stop()
    assert done.returncode == 0, done.stderr
    assert "The app is not running: nothing to stop." in done.stdout
    assert "compose stop" not in folder.commands()


@pytest.mark.parametrize("docker", ["stopped", "missing"])
def test_without_docker_nothing_is_stopped(folder: Folder, docker: str) -> None:
    if docker == "missing":
        (folder.bin / "docker").unlink()
    done = folder.stop(DOCKER_DOWN="1")
    assert done.returncode == 0, done.stderr
    assert "Docker is not running, so neither is the app" in done.stdout
    assert [command for command in folder.commands() if command.startswith("compose")] == []


def test_when_compose_cannot_tell_what_runs_the_stop_goes_ahead(folder: Folder) -> None:
    done = folder.stop(PS_FAILS="1")
    assert done.returncode == 0, done.stderr
    assert folder.commands()[-1] == "compose stop"


def test_a_failed_stop_shows_docker_s_output(folder: Folder) -> None:
    done = folder.stop(RUNNING="0123456789ab", STOP_EXIT="1")
    assert done.returncode == 1
    assert "cannot stop container" in done.stderr
    assert "The app could not be stopped" in done.stderr
    assert "IndiJobHunter is stopped" not in done.stdout
