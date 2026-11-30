"""scripts/backup-database.sh, a server's daily dump, run against a stand-in `docker` command: it
finds the database by its project, keeps a whole dump only, readable by its owner, and two weeks
of them."""

import gzip
import os
import stat
import subprocess
import time
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "backup-database.sh"
# `docker ps` names the project's database, `docker exec` dumps it.
DOCKER = """#!/bin/bash
case "$1" in
  ps) if [[ "$*" == *"com.docker.compose.project=indijobhunter "* ]]; then echo db-container; fi ;;
  exec) %s ;;
esac
"""
DUMP = 'echo "CREATE TABLE public.probe ();"'


def _backup(
    tmp_path: Path, project: str = "indijobhunter", dump: str = DUMP
) -> subprocess.CompletedProcess[str]:
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir(exist_ok=True)
    docker = bin_folder / "docker"
    docker.write_text(DOCKER % dump, "utf-8")
    docker.chmod(0o755)
    env = {"PATH": f"{bin_folder}:/usr/bin:/bin"}
    folder = tmp_path / "dumps"
    return subprocess.run(
        ["bash", str(SCRIPT), project, str(folder)], env=env, capture_output=True, text=True
    )


def _dumps(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "dumps").glob("indijobhunter-*.sql.gz"))


def _aged(path: Path, days: int) -> None:
    then = time.time() - days * 86_400
    os.utime(path, (then, then))


def test_a_dump_is_kept_whole_and_readable_by_its_owner_only(tmp_path: Path) -> None:
    done = _backup(tmp_path)
    assert done.returncode == 0, done.stderr
    [dump] = _dumps(tmp_path)
    assert gzip.decompress(dump.read_bytes()).decode() == "CREATE TABLE public.probe ();\n"
    assert stat.S_IMODE(dump.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "dumps").stat().st_mode) == 0o700


def test_an_unknown_project_writes_nothing(tmp_path: Path) -> None:
    done = _backup(tmp_path, project="another-app")
    assert done.returncode == 1
    assert "no running database container in the project another-app" in done.stderr
    assert not (tmp_path / "dumps").exists()


def test_a_dump_that_fails_leaves_no_file_and_deletes_no_older_one(tmp_path: Path) -> None:
    (tmp_path / "dumps").mkdir()
    old = tmp_path / "dumps" / "indijobhunter-2000-01-01-0330.sql.gz"
    old.write_bytes(gzip.compress(b"an old dump"))
    _aged(old, days=20)
    done = _backup(tmp_path, dump='echo "CREATE TABLE half"; exit 1')
    assert done.returncode != 0
    assert _dumps(tmp_path) == [old]
    assert list((tmp_path / "dumps").glob("*.part")) == []


def test_two_weeks_of_dumps_are_kept_and_nothing_else_is_touched(tmp_path: Path) -> None:
    folder = tmp_path / "dumps"
    folder.mkdir()
    recent, expired = (folder / f"indijobhunter-2000-01-{day}-0330.sql.gz" for day in ("02", "01"))
    other_app = folder / "another-app-2000-01-01-0330.sql.gz"
    left_by_a_killed_run = folder / "indijobhunter-2000-01-03-0330.sql.gz.part"
    for path, days in ((recent, 13), (expired, 14), (other_app, 30), (left_by_a_killed_run, 1)):
        path.write_bytes(b"")
        _aged(path, days)
    (folder / "notes.txt").write_text("kept", "utf-8")
    assert _backup(tmp_path).returncode == 0
    names = {path.name for path in folder.iterdir()}
    assert recent.name in names and expired.name not in names
    assert {other_app.name, "notes.txt"} <= names
    assert left_by_a_killed_run.name not in names
