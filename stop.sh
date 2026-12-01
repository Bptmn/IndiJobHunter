#!/bin/sh
# Stops the whole app that ./start.sh started (docs/deployment.md, "Stopping, and changing a
# password"): its three services stop and everything stays, the database's volume included. The
# app then stays stopped, even after the computer restarts, until ./start.sh. It deletes nothing:
# deleting the data is the Settings page's "Start again from zero", or `reset` at ./start.sh. A
# person reads what it prints, as start.sh's. macOS and Linux; Windows through WSL.
set -eu
cd "$(dirname "$0")"

say() { printf '%s\n' "$@"; }
fail() {
  printf '✗ %s\n' "$1" >&2
  shift
  for line; do printf '  %s\n' "$line" >&2; done
  exit 1
}
# Bold at a terminal only: a log or a pipe gets plain text.
if [ -t 1 ]; then
  bold=$(printf '\033[1m') plain=$(printf '\033[0m')
else
  bold="" plain=""
fi

# Compose reads the whole file, which requires both passwords even to stop: placeholders, which a
# stop sends nowhere, let it stop the app from a folder whose .env lost them (docs/deployment.md,
# "Where the data lives"). The project's name still comes from .env.
compose() { INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose "$@"; }

printf '%s🛑 IndiJobHunter: stopping the app on this machine%s\n\n' "$bold" "$plain"

# Without Docker, nothing of the app runs. Docker not answering is not a stop: stopped, it starts
# the app again when it starts (`restart: unless-stopped`), and refused (a user not in the docker
# group), the app may be running.
if ! command -v docker >/dev/null 2>&1; then
  say "   ✓ Docker is not installed, so the app is not running: nothing to stop."
  exit 0
fi
if ! docker_error=$(docker info 2>&1 >/dev/null); then
  reason=$(printf '%s\n' "$docker_error" | grep -v '^[[:space:]]*$' | head -n 1)
  fail "Docker does not answer${reason:+: $reason}" \
    "The app is not stopped: when Docker starts again, so does the app. Start Docker Desktop," \
    "or Colima (colima start); on Linux, check that your user may use Docker (the docker" \
    "group). Then run ./stop.sh again."
fi
# A service restarting after a crash counts as running: it would start again by itself. When
# Compose cannot tell, the stop goes ahead and says what fails.
running=$(compose ps --quiet --status running --status restarting 2>/dev/null) || running=unknown
if [ -z "$running" ]; then
  say "   ✓ The app is not running: nothing to stop."
  exit 0
fi

# A run going pauses at the stop, and the next start takes it up (docs/api.md, "Restarts"); the
# API may take up to the compose file's stop grace period, two minutes, to let it pause. Asked of
# the database through its own socket, with no password, as start.sh asks it whether a profile
# exists.
run_going=$(compose exec -T db psql -U indijobhunter -d indijobhunter -tAc \
  "select exists (select from app.runs where state = 'running')" </dev/null 2>/dev/null || true)
if [ "$run_going" = t ]; then
  say "   A run is going: it pauses now, and the next ./start.sh takes it up." \
    "   Stopping can take up to two minutes."
fi

# Docker's own output goes to a log, shown only when the stop fails.
say "   ⏳ Stopping the app…"
log=$(mktemp "${TMPDIR:-/tmp}/indijobhunter-stop.XXXXXX")
if ! compose stop >"$log" 2>&1; then
  tail -n 20 "$log" >&2
  fail "The app could not be stopped: the lines above, the end of Docker's output, say why." \
    "Docker's whole output: $log"
fi
rm -f "$log"

printf '\n%s✅ IndiJobHunter is stopped%s\n' "$bold" "$plain"
say "   Its data stays. It stays stopped, even after the computer restarts, until ./start.sh," \
  "   and no daily run takes place until then." \
  "   Start it again: ./start.sh, in $PWD."
