"""start.sh, the whole app in one command, run against stand-in `docker`, `curl`, `open`,
`xdg-open` and `sleep` commands: it prepares `.env` (both passwords generated, never one
overwritten, never printed), asks for the models' key, asks whether to continue with the data
already there or start again from zero, starts the compose file, opens the browser at its address
and, at a terminal until a profile exists, `.env` for the app's password. Each test runs under the
machine's `sh` and, where it is installed, under dash, the smallest POSIX shell."""

import contextlib
import os
import platform
import pty
import re
import select
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parent.parent
PASSWORDS = ("INDIJOBHUNTER_APP_PASSWORD", "INDIJOBHUNTER_DATABASE_PASSWORD")
# A start takes a second or two here. Past this, the script waits for something that never comes
# (an answer, a child): the test kills it and fails with what it showed, instead of holding up the
# whole suite. Counted on the monotonic clock, which stops while the machine sleeps.
SCRIPT_TIMEOUT = 30
# The tools the script needs beside docker; Docker itself is installed elsewhere.
SYSTEM_PATH = "/usr/bin:/bin"
SHELLS = ["sh", *(["dash"] if shutil.which("dash") else [])]
# Each call is logged with the build variable the script sets, so a test reads what ran and how.
DOCKER = """#!/bin/bash
echo "BUILDX=${BUILDX_NO_DEFAULT_ATTESTATIONS:-} $*" >>"$LOG"
case "$*" in
  info) [ -z "${DOCKER_INFO_ERROR:-}" ] || { echo "$DOCKER_INFO_ERROR" >&2; exit 1; } ;;
  "compose version --short") echo "${COMPOSE_VERSION:-2.40.3}" ;;
  "volume inspect "*) [ "${VOLUME_EXISTS:-}" = "$3" ] ;;
  "compose up -d --build --wait")
    echo "#1 [api build 1/8] FROM python:3.12-slim"
    [ "${COMPOSE_UP_EXIT:-0}" = 0 ] || echo "Bind for 127.0.0.1:8080: port is already allocated" >&2
    exit "${COMPOSE_UP_EXIT:-0}" ;;
  "compose up -d --wait db") ;;
  "compose exec -T db psql "*)
    # As docker compose exec would, it reads its input: a terminal's would be lost to the question.
    cat >/dev/null
    [ "${USER_DATA:-f}" != error ] || exit 1; echo "${USER_DATA:-f}" ;;
  "compose port web 8080") echo "${PUBLISHED_ADDRESS:-127.0.0.1:8080}" ;;
  # Compose reads its file first: without a value for each password, it refuses even to delete.
  "compose down -v")
    db=${INDIJOBHUNTER_DATABASE_PASSWORD:-$(sed -n 's/^INDIJOBHUNTER_DATABASE_PASSWORD=//p' .env)}
    app=${INDIJOBHUNTER_APP_PASSWORD:-$(sed -n 's/^INDIJOBHUNTER_APP_PASSWORD=//p' .env)}
    [ -n "$db" ] && [ -n "$app" ] || exit 1 ;;
esac
"""
OPENER = '#!/bin/bash\necho "opened $*" >>"$LOG"\n'
# A wait passes at once, logged: a test reads it and never waits.
SLEEP = '#!/bin/bash\necho "slept $*" >>"$LOG"\n'
# OpenRouter's key check: the key comes on curl's input, as its configuration, never in its
# arguments. It answers 401 for the key REFUSED_KEY names, 200 for any other, and nothing at all
# while OpenRouter is unreachable.
CURL = """#!/bin/bash
echo "curl $*" >>"$LOG"
config=$(cat)
key=${config#*Bearer }
key=${key%\\"*}
echo "key checked: $key" >>"$LOG"
[ -z "${OPENROUTER_UNREACHABLE:-}" ] || { printf 000; exit 7; }
[ -z "${FIREWALL_403:-}" ] || { printf 403; exit 0; }
if [ "$key" = "${REFUSED_KEY:-}" ]; then printf 401; else printf 200; fi
"""


def kill_process_group(script: subprocess.Popen[Any]) -> None:
    """Kill the script's process group, the script with whatever it started, then reap it. Once
    they all ended there is nothing left to kill: no group (ProcessLookupError), or on macOS a
    group whose processes ended but are not reaped yet (PermissionError)."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(script.pid, signal.SIGKILL)
    script.wait()


class Repository:
    """The script and `.env.example` copied to a folder of their own, where `.env` lands."""

    def __init__(self, tmp_path: Path, shell: str) -> None:
        self.shell = shell
        self.folder = tmp_path / "repository"
        self.folder.mkdir()
        shutil.copy(ROOT / "start.sh", self.folder / "start.sh")
        shutil.copy(ROOT / ".env.example", self.folder / ".env.example")
        self.env_file = self.folder / ".env"
        self.log = tmp_path / "calls.log"
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name, script in (
            ("docker", DOCKER),
            ("curl", CURL),
            ("open", OPENER),
            ("xdg-open", OPENER),
            ("sleep", SLEEP),
        ):
            (self.bin / name).write_text(script, "utf-8")
            (self.bin / name).chmod(0o755)
        self.elsewhere = tmp_path / "elsewhere"
        self.elsewhere.mkdir()
        self.docker_config = tmp_path / "docker-config"
        self.docker_config.mkdir()

    def launch_script(self, docker: dict[str, str], **popen: Any) -> subprocess.Popen[Any]:
        """Start the script from another folder, in a process group of its own, which the
        processes it starts share and `kill_process_group` kills whole. Not a session of its own:
        on macOS, a session leader whose terminal holds output nobody reads (the echo of what was
        typed) cannot end while that terminal stays open."""
        # A display, so on Linux the script opens with xdg-open as on a desktop.
        env = {
            "PATH": f"{self.bin}:{SYSTEM_PATH}",
            "LOG": str(self.log),
            "DISPLAY": ":0",
            # Docker's settings of the test's own, never the machine's.
            "DOCKER_CONFIG": str(self.docker_config),
            **docker,
        }
        return subprocess.Popen(
            [self.shell, str(self.folder / "start.sh")],
            cwd=self.elsewhere,
            env=env,
            process_group=0,
            **popen,
        )

    def start(self, typed: str | None = None, **docker: str) -> subprocess.CompletedProcess[str]:
        """Run the script with no terminal, as a test has none; or, given what a person `typed`,
        with a terminal that already holds it."""
        if typed is None:
            return self.run_to_end(docker, stdin=subprocess.DEVNULL)
        terminal, script_side = pty.openpty()
        try:
            os.write(terminal, typed.encode())
            return self.run_to_end(docker, stdin=script_side)
        finally:
            # The terminal's side first: on macOS the script's side, closed first, would wait
            # 0.6 s for someone to read the echo of what was typed.
            os.close(terminal)
            os.close(script_side)

    def run_to_end(self, docker: dict[str, str], stdin: int) -> subprocess.CompletedProcess[str]:
        """The script run to its end, its output kept apart from the terminal it may read."""
        script = self.launch_script(
            docker, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        try:
            stdout, stderr = script.communicate(timeout=SCRIPT_TIMEOUT)
        except subprocess.TimeoutExpired:
            kill_process_group(script)
            try:
                stdout, stderr = script.communicate(timeout=5)
            except subprocess.TimeoutExpired:  # held open by a process that left the group
                stdout, stderr = "(its output still held open)", ""
            pytest.fail(
                f"start.sh, under {self.shell}, or a process it started, still ran after "
                f"{SCRIPT_TIMEOUT} s and was killed. Its output:\n{stdout}{stderr}"
            )
        finally:
            kill_process_group(script)
        return subprocess.CompletedProcess(script.args, script.returncode, stdout, stderr)

    def converse(self, question: str, answer: str, **docker: str) -> tuple[int, str]:
        """Run the script at a terminal, as a person would: once `question` shows, type `answer`.
        Returns the exit code and everything the terminal showed, the echo of what was typed
        included."""
        terminal, script_side = pty.openpty()
        script = self.launch_script(
            docker, stdin=script_side, stdout=script_side, stderr=script_side
        )
        os.close(script_side)
        shown, answered = b"", False
        deadline = time.monotonic() + SCRIPT_TIMEOUT
        try:
            while time.monotonic() < deadline:
                ready, _, _ = select.select([terminal], [], [], 0.1)
                if ready:
                    try:
                        chunk = os.read(terminal, 4096)
                    except OSError:  # Linux: the script ended and closed the terminal
                        break
                    if not chunk:  # macOS: the same
                        break
                    shown += chunk
                    if not answered and question.encode() in shown:
                        os.write(terminal, answer.encode())
                        answered = True
                elif script.poll() is not None:
                    break
            try:
                # The terminal closed, or the time is up: the script ends now, if it ever does.
                code = script.wait(timeout=max(deadline - time.monotonic(), 1))
            except subprocess.TimeoutExpired:
                waiting = "the answer typed" if answered else f"{question!r} never shown"
                pytest.fail(
                    f"start.sh, under {self.shell}, still ran after {SCRIPT_TIMEOUT} s and was "
                    f"killed ({waiting}). The terminal showed:\n{shown.decode(errors='replace')}"
                )
            return code, shown.decode(errors="replace")
        finally:
            kill_process_group(script)
            os.close(terminal)

    def calls(self) -> list[str]:
        return self.log.read_text("utf-8").splitlines() if self.log.exists() else []

    def opened(self) -> list[str]:
        return [call.removeprefix("opened ") for call in self.calls() if call.startswith("opened")]

    def value(self, key: str) -> str:
        [line] = [
            line
            for line in self.env_file.read_text("utf-8").splitlines()
            if line.startswith(f"{key}=")
        ]
        return line.split("=", 1)[1]


@pytest.fixture(params=SHELLS)
def repository(tmp_path: Path, request: pytest.FixtureRequest) -> Repository:
    return Repository(tmp_path, request.param)


def test_the_script_runs_as_the_readme_says() -> None:
    assert os.access(ROOT / "start.sh", os.X_OK)


def test_a_first_start_generates_both_passwords_asks_for_the_key_and_opens_the_app(
    repository: Repository,
) -> None:
    done = repository.start()
    assert done.returncode == 0, done.stderr
    assert stat.S_IMODE(repository.env_file.stat().st_mode) == 0o600
    app_password, database_password = (repository.value(key) for key in PASSWORDS)
    for password in (app_password, database_password):
        assert re.fullmatch(r"[A-Za-z0-9]{32}", password)
        assert password not in done.stdout + done.stderr
    assert app_password != database_password
    # Every other line of the example is kept as it was.
    example = (ROOT / ".env.example").read_text("utf-8").splitlines()
    written = repository.env_file.read_text("utf-8").splitlines()
    assert [line for line in written if not line.startswith(PASSWORDS)] == [
        line for line in example if not line.startswith(PASSWORDS)
    ]
    # No terminal to type the key in: where to set it, and what the app refuses without it.
    assert "Set OPENROUTER_API_KEY in" in done.stdout
    assert "No OpenRouter key" in done.stderr
    assert "BUILDX=1 compose up -d --build --wait" in repository.calls()
    # The app; with no terminal, nobody reads where the password is, so .env stays closed.
    assert repository.opened() == ["http://localhost:8080"]


def test_the_key_typed_at_the_terminal_is_written_to_env_and_never_shown(
    repository: Repository,
) -> None:
    """Typed once the question shows, as a person types it: the terminal echoes nothing of it."""
    code, shown = repository.converse("what you type stays hidden", "sk-or-typed-key\n")
    assert code == 0, shown
    assert repository.value("OPENROUTER_API_KEY") == "sk-or-typed-key"
    assert stat.S_IMODE(repository.env_file.stat().st_mode) == 0o600
    assert "sk-or-typed-key" not in shown
    assert "Key written to .env" in shown
    assert "No OpenRouter key" not in shown


def test_a_first_start_at_a_terminal_opens_env_for_the_app_s_password(
    repository: Repository,
) -> None:
    """The password is never printed: the line that says where it is stands out, and .env opens
    in a text editor once the user has had 5 seconds to read it."""
    code, shown = repository.converse("what you type stays hidden", "sk-or-typed-key\n")
    assert code == 0, shown
    assert "👉 Paste your OpenRouter key" in shown
    assert "👉 Sign in with the app's password" in shown
    assert "which opens in 5 seconds" in shown
    assert repository.value("INDIJOBHUNTER_APP_PASSWORD") not in shown
    calls = repository.calls()
    [env_opened] = [call for call in calls if call.startswith("opened") and call.endswith("/.env")]
    assert env_opened.endswith(f"{repository.folder.name}/.env")
    # macOS's `open` knows no application for .env: -t names the text editor.
    assert env_opened.startswith("opened -t ") == (platform.system() == "Darwin")
    assert calls.index("slept 5") < calls.index(env_opened)
    assert calls.index("opened http://localhost:8080") < calls.index(env_opened)


SET_ENV = (
    "OPENROUTER_API_KEY=a-key\n"
    "INDIJOBHUNTER_APP_PASSWORD=chosen by the user\n"
    "INDIJOBHUNTER_DATABASE_PASSWORD='set at the first start'\n"
)


def test_a_start_again_before_any_profile_opens_env_too(repository: Repository) -> None:
    """A first start that failed (a port taken, Ctrl+C during the build) left .env written: the
    start that works, its retry, is still the user's first sign-in."""
    repository.env_file.write_text(SET_ENV, "utf-8")
    code, shown = repository.converse("never asked", "")
    assert code == 0, shown
    assert "which opens in 5 seconds" in shown
    assert repository.opened()[-1].endswith("/.env")


def test_once_a_profile_exists_the_password_line_opens_only_the_app(
    repository: Repository,
) -> None:
    repository.env_file.write_text(SET_ENV, "utf-8")
    code, shown = repository.converse("never asked", "", USER_DATA="t")
    assert code == 0, shown
    assert "👉 Sign in with the app's password" in shown
    # Where to stop it from, named in full: the script may run from another folder.
    assert re.search(rf"docker compose stop, from /\S+/{repository.folder.name}\.", shown)
    assert "opens in 5 seconds" not in shown
    assert repository.opened() == ["http://localhost:8080"]
    assert "slept 5" not in repository.calls()


def test_over_ssh_nothing_opens_on_the_machine_s_own_screen(repository: Repository) -> None:
    """On a Mac reached over SSH, `open` would show the app, and .env with its secrets, on the
    Mac's own screen, out of the user's sight: the script prints the address instead."""
    repository.env_file.write_text(SET_ENV, "utf-8")
    code, shown = repository.converse(
        "never asked", "", SSH_CONNECTION="192.0.2.1 50000 192.0.2.2 22"
    )
    assert code == 0, shown
    assert "IndiJobHunter runs at http://localhost:8080" in shown
    assert "opened in your browser" not in shown
    assert "opens in 5 seconds" not in shown
    assert repository.opened() == []


def test_no_key_typed_starts_the_app_and_says_what_it_refuses(repository: Repository) -> None:
    done = repository.start("\n")
    assert done.returncode == 0, done.stderr
    assert repository.value("OPENROUTER_API_KEY") == ""
    assert "No OpenRouter key" in done.stderr


def test_values_already_set_are_kept_and_nothing_is_asked(repository: Repository) -> None:
    repository.env_file.write_text(
        "OPENROUTER_API_KEY=a-key\n"
        "INDIJOBHUNTER_APP_PASSWORD=chosen by the user\n"
        "INDIJOBHUNTER_DATABASE_PASSWORD='set at the first start'\n",
        "utf-8",
    )
    before = repository.env_file.read_bytes()
    done = repository.start(
        PUBLISHED_ADDRESS="0.0.0.0:8095", VOLUME_EXISTS="indijobhunter_database"
    )
    assert done.returncode == 0, done.stderr
    assert repository.env_file.read_bytes() == before
    assert repository.opened() == ["http://localhost:8095"]
    assert "chosen by the user" not in done.stdout + done.stderr


@pytest.mark.parametrize(
    "empty", ['""', "''", "   ", " # a comment", "''  # with a comment"], ids=repr
)
def test_empty_quoted_and_commented_values_count_as_unset(
    repository: Repository, empty: str
) -> None:
    repository.env_file.write_text(
        'OPENROUTER_API_KEY="a-key"\r\n'
        f"INDIJOBHUNTER_APP_PASSWORD={empty}\r\n"
        "# INDIJOBHUNTER_DATABASE_PASSWORD=an old one, commented out\r\n",
        "utf-8",
    )
    done = repository.start()
    assert done.returncode == 0, done.stderr
    for key in PASSWORDS:
        assert re.fullmatch(r"[A-Za-z0-9]{32}", repository.value(key))
    assert "# INDIJOBHUNTER_DATABASE_PASSWORD=an old one" in repository.env_file.read_text("utf-8")
    # The key counts: it is not asked for.
    assert "Your OpenRouter key" not in done.stdout


@pytest.mark.parametrize("empty_key", ["''", " # mine", "  "], ids=repr)
def test_an_empty_key_however_written_is_asked_for(repository: Repository, empty_key: str) -> None:
    repository.env_file.write_text(f"OPENROUTER_API_KEY={empty_key}\n", "utf-8")
    done = repository.start()
    assert done.returncode == 0, done.stderr
    assert "Your OpenRouter key" in done.stdout
    assert "No OpenRouter key" in done.stderr


def test_values_set_the_ways_compose_reads_them_are_kept(repository: Repository) -> None:
    repository.env_file.write_text(
        "export OPENROUTER_API_KEY = a-key   # mine\n"
        "  export INDIJOBHUNTER_APP_PASSWORD=long enough, with spaces\n"
        'INDIJOBHUNTER_DATABASE_PASSWORD = "kept, with a # inside"\n',
        "utf-8",
    )
    before = repository.env_file.read_bytes()
    done = repository.start(VOLUME_EXISTS="indijobhunter_database")
    assert done.returncode == 0, done.stderr
    assert repository.env_file.read_bytes() == before
    assert repository.opened() == ["http://localhost:8080"]


def test_passwords_from_the_shell_count_as_set(repository: Repository) -> None:
    # Compose reads the shell's variables before .env, as AGENTS.md's command for a worktree does.
    repository.env_file.write_text("OPENROUTER_API_KEY=a-key\n", "utf-8")
    before = repository.env_file.read_bytes()
    done = repository.start(
        INDIJOBHUNTER_APP_PASSWORD="from the shell, long enough",
        INDIJOBHUNTER_DATABASE_PASSWORD="from the shell",
        VOLUME_EXISTS="indijobhunter_database",
    )
    assert done.returncode == 0, done.stderr
    assert repository.env_file.read_bytes() == before


def test_an_existing_env_is_rewritten_whole_and_for_its_owner_only(repository: Repository) -> None:
    # As an editor may leave it: readable by all, without a final newline.
    repository.env_file.write_text("OPENROUTER_API_KEY=a-key\nLANGSMITH_TRACING=false", "utf-8")
    repository.env_file.chmod(0o644)
    done = repository.start()
    assert done.returncode == 0, done.stderr
    assert stat.S_IMODE(repository.env_file.stat().st_mode) == 0o600
    lines = repository.env_file.read_text("utf-8").splitlines()
    assert lines[:2] == ["OPENROUTER_API_KEY=a-key", "LANGSMITH_TRACING=false"]
    assert [line.split("=")[0] for line in lines[2:]] == list(reversed(PASSWORDS))
    # No copy holding the passwords is left beside it.
    assert sorted(path.name for path in repository.folder.iterdir()) == [
        ".env",
        ".env.example",
        "start.sh",
    ]


def keys_checked(repository: Repository) -> list[str]:
    return [
        call.removeprefix("key checked: ")
        for call in repository.calls()
        if call.startswith("key checked")
    ]


def test_a_key_openrouter_refuses_is_asked_again_at_a_terminal(repository: Repository) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=revoked-key\n", "utf-8")
    done = repository.start("new-key\n", REFUSED_KEY="revoked-key")
    assert done.returncode == 0, done.stderr
    assert "OpenRouter refuses your key" in done.stdout
    assert "OpenRouter accepts the key" in done.stdout
    assert repository.value("OPENROUTER_API_KEY") == "new-key"
    assert keys_checked(repository) == ["revoked-key", "new-key"]
    # The key reaches curl on its input, never among its arguments, nor through a proxy.
    curl_calls = [call for call in repository.calls() if call.startswith("curl ")]
    assert curl_calls and not any("revoked-key" in call or "new-key" in call for call in curl_calls)
    assert all("--noproxy *" in call for call in curl_calls)


def test_a_refused_key_kept_with_enter_starts_the_app_with_a_warning(
    repository: Repository,
) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=revoked-key\n", "utf-8")
    done = repository.start("\n", REFUSED_KEY="revoked-key")
    assert done.returncode == 0, done.stderr
    assert repository.value("OPENROUTER_API_KEY") == "revoked-key"
    assert "OpenRouter refuses the key in .env" in done.stderr
    assert "BUILDX=1 compose up -d --build --wait" in repository.calls()


def test_a_refused_key_with_no_terminal_warns_and_starts_the_app(repository: Repository) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=revoked-key\n", "utf-8")
    done = repository.start(REFUSED_KEY="revoked-key")
    assert done.returncode == 0, done.stderr
    assert "OpenRouter refuses the key in .env" in done.stderr
    assert repository.value("OPENROUTER_API_KEY") == "revoked-key"
    assert "BUILDX=1 compose up -d --build --wait" in repository.calls()


@pytest.mark.parametrize(
    "answer",
    [{"OPENROUTER_UNREACHABLE": "1"}, {"FIREWALL_403": "1"}],
    ids=["out of reach", "a 403 on the way"],
)
def test_a_key_that_cannot_be_checked_asks_nothing_and_starts_the_app(
    repository: Repository, answer: dict[str, str]
) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=a-key\n", "utf-8")
    # A terminal with nothing typed: asking for a key would wait, and the test would time out.
    done = repository.start("", **answer)
    assert done.returncode == 0, done.stderr
    assert "could not be checked" in done.stdout
    assert "refuses" not in done.stdout + done.stderr
    assert repository.value("OPENROUTER_API_KEY") == "a-key"
    assert "BUILDX=1 compose up -d --build --wait" in repository.calls()


def test_a_lost_database_password_with_its_volume_still_there_stops_everything(
    repository: Repository,
) -> None:
    repository.env_file.write_text(
        "OPENROUTER_API_KEY=a-key\nINDIJOBHUNTER_DATABASE_PASSWORD=\n", "utf-8"
    )
    before = repository.env_file.read_bytes()
    done = repository.start(VOLUME_EXISTS="indijobhunter_database")
    assert done.returncode == 1
    assert "indijobhunter_database" in done.stderr
    # It says where such a database comes from, and the ways to keep its data come first.
    stopped = " ".join(done.stderr.split())
    assert "outside this folder" in stopped
    assert stopped.index("set a new one through its container") < stopped.index("lose its data")
    # The way to delete it names a value for each password, which Compose needs to read its file.
    command = (
        "INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose down -v"
    )
    assert command in " ".join(done.stderr.split())
    assert repository.env_file.read_bytes() == before
    assert not any("compose up" in call for call in repository.calls())


def test_a_lost_database_password_is_deleted_with_its_database_on_reset(
    repository: Repository,
) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=a-key\n", "utf-8")
    done = repository.start("reset\n", VOLUME_EXISTS="indijobhunter_database")
    assert done.returncode == 0, done.stderr
    assert "The database is deleted" in done.stdout
    calls = repository.calls()
    assert calls.index("BUILDX= compose down -v") < calls.index(
        "BUILDX=1 compose up -d --build --wait"
    )
    assert re.fullmatch(r"[A-Za-z0-9]{32}", repository.value("INDIJOBHUNTER_DATABASE_PASSWORD"))


def test_a_lost_database_password_stops_on_enter_with_nothing_changed(
    repository: Repository,
) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=a-key\n", "utf-8")
    before = repository.env_file.read_bytes()
    done = repository.start("\n", VOLUME_EXISTS="indijobhunter_database")
    assert done.returncode == 1
    # The question says where such a database comes from, the stop how to keep it or step aside.
    assert "outside this folder" in " ".join(done.stdout.split())
    assert "Stopped: nothing was changed." in done.stderr
    assert "set a new one through its container" in " ".join(done.stderr.split())
    assert "COMPOSE_PROJECT_NAME=<a name>" in done.stderr
    assert repository.env_file.read_bytes() == before
    assert not any("compose down" in call or "compose up" in call for call in repository.calls())


def test_the_project_name_of_env_names_the_volume(repository: Repository) -> None:
    repository.env_file.write_text("COMPOSE_PROJECT_NAME=mine\nOPENROUTER_API_KEY=a-key\n", "utf-8")
    done = repository.start(VOLUME_EXISTS="mine_database")
    assert done.returncode == 1
    assert "mine_database" in done.stderr
    # Another clone shares the default name: the way out that keeps its data comes first.
    assert "COMPOSE_PROJECT_NAME" in done.stderr


@pytest.mark.parametrize("short", ["too-short", "too-short   # a comment long enough"], ids=repr)
def test_a_short_app_password_stops_before_compose(repository: Repository, short: str) -> None:
    repository.env_file.write_text(
        f"OPENROUTER_API_KEY=a-key\nINDIJOBHUNTER_APP_PASSWORD={short}\n", "utf-8"
    )
    done = repository.start()
    assert done.returncode == 1
    assert "15 characters at least" in done.stderr
    assert "too-short" not in done.stdout + done.stderr
    assert not any("compose up" in call for call in repository.calls())


@pytest.mark.parametrize(
    ("docker", "message"),
    [
        (
            {"DOCKER_INFO_ERROR": "permission denied while trying to connect to the daemon"},
            "Docker does not answer: permission denied while trying to connect to the daemon",
        ),
        ({"COMPOSE_VERSION": "2.23.9"}, "2.24"),
        ({"COMPOSE_VERSION": "v1.29.2"}, "2.24"),
    ],
)
def test_docker_stopped_or_too_old_says_what_to_do(
    repository: Repository, docker: dict[str, str], message: str
) -> None:
    done = repository.start(**docker)
    assert done.returncode == 1
    assert message in done.stderr
    assert not repository.env_file.exists()


@pytest.mark.skipif(
    shutil.which("docker", path=SYSTEM_PATH) is not None, reason="Docker is installed in /usr/bin"
)
def test_docker_missing_says_where_to_get_it(repository: Repository) -> None:
    (repository.bin / "docker").unlink()
    done = repository.start()
    assert done.returncode == 1
    assert "https://docs.docker.com" in done.stderr
    assert not repository.env_file.exists()


def test_docker_desktops_helper_left_behind_is_named_before_anything_is_built(
    repository: Repository,
) -> None:
    (repository.docker_config / "config.json").write_text(
        '{\n  "credsStore": "desktop",\n  "currentContext": "colima"\n}\n', "utf-8"
    )
    done = repository.start()
    assert done.returncode == 1
    assert '"credsStore": "desktop"' in done.stderr
    assert not repository.env_file.exists()
    assert not any("compose up" in call for call in repository.calls())


def test_a_failed_start_points_to_the_address_and_the_logs(repository: Repository) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=a-key\n", "utf-8")
    done = repository.start(COMPOSE_UP_EXIT="1")
    assert done.returncode == 1
    # The end of Docker's output, which says why, then where the whole of it is.
    assert "port is already allocated" in done.stderr
    [log] = re.findall(r"Docker's whole output: (\S+)", done.stderr)
    assert "port is already allocated" in Path(log).read_text("utf-8")
    Path(log).unlink()
    assert "INDIJOBHUNTER_ADDRESS" in done.stderr
    assert "docker compose logs" in done.stderr
    assert repository.opened() == []


def test_a_start_keeps_dockers_build_steps_out_of_the_way(repository: Repository) -> None:
    repository.env_file.write_text("OPENROUTER_API_KEY=a-key\n", "utf-8")
    done = repository.start()
    assert done.returncode == 0, done.stderr
    assert "FROM python" not in done.stdout + done.stderr
    assert re.search(r"✓ Started in \d+ s", done.stdout)
    assert "✅ IndiJobHunter runs at http://localhost:8080" in done.stdout


# Data already there ------------------------------------------------------------------------------

READY = (
    "OPENROUTER_API_KEY=a-key\n"
    "INDIJOBHUNTER_APP_PASSWORD=long enough to sign in\n"
    "INDIJOBHUNTER_DATABASE_PASSWORD=set at the first start\n"
)
WITH_DATA = {"VOLUME_EXISTS": "indijobhunter_database", "USER_DATA": "t"}


def test_reset_typed_deletes_the_data_before_the_start_and_keeps_env(
    repository: Repository,
) -> None:
    repository.env_file.write_text(READY, "utf-8")
    done = repository.start("reset\n", **WITH_DATA)
    assert done.returncode == 0, done.stderr
    assert "already holds IndiJobHunter's data" in done.stdout
    calls = repository.calls()
    asked = "compose exec -T db psql -U indijobhunter -d indijobhunter -tAc"
    assert f"BUILDX= {asked} select exists (select from app.profile)" in calls
    assert calls.index("BUILDX= compose down -v") < calls.index(
        "BUILDX=1 compose up -d --build --wait"
    )
    # .env keeps its key and the passwords it had: the new database takes the same one.
    assert repository.env_file.read_text("utf-8") == READY


@pytest.mark.parametrize("typed", ["\n", "y\n", "RESET\n", "\x04"], ids=repr)
def test_anything_but_reset_continues_with_the_data(repository: Repository, typed: str) -> None:
    repository.env_file.write_text(READY, "utf-8")
    done = repository.start(typed, **WITH_DATA)
    assert done.returncode == 0, done.stderr
    assert "Continuing with the data already there" in done.stdout
    assert "BUILDX= compose down -v" not in repository.calls()


@pytest.mark.parametrize(
    "docker",
    [
        {},
        {"VOLUME_EXISTS": "indijobhunter_database", "USER_DATA": "f"},
        {"VOLUME_EXISTS": "indijobhunter_database", "USER_DATA": "error"},
    ],
    ids=["no database", "no profile", "no schema"],
)
def test_no_question_without_a_user_s_data(repository: Repository, docker: dict[str, str]) -> None:
    repository.env_file.write_text(READY, "utf-8")
    done = repository.start("reset\n", **docker)
    assert done.returncode == 0, done.stderr
    assert "already holds" not in done.stdout
    assert "BUILDX= compose down -v" not in repository.calls()


def test_no_question_nor_deletion_without_a_terminal(repository: Repository) -> None:
    repository.env_file.write_text(READY, "utf-8")
    done = repository.start(**WITH_DATA)
    assert done.returncode == 0, done.stderr
    assert not any("db" in call.split() for call in repository.calls())
