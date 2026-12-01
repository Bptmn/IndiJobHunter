#!/bin/sh
# The whole app on this machine in one command (docs/deployment.md, "First start"): it checks
# Docker, prepares .env (the two passwords generated, the models' key typed hidden), starts the
# compose file and opens the interface in the browser, then, until a profile exists, .env for the
# app's password. Run it again after an update (a backup, then the latest release checked out:
# docs/deployment.md, "Redeploying"): it rebuilds what changed and keeps the data. It never
# overwrites a value already set and never prints a secret. A person reads what it prints: each
# part apart, with a sign and a bold title, what they must do pointed at in bold, Docker's own
# output kept in a log shown only when the start fails. macOS and Linux; Windows through WSL.
set -eu
cd "$(dirname "$0")"

# What the compose file needs (an `env_file` that may be missing).
MINIMUM_COMPOSE_MINOR=24
# The API refuses a shorter one (MINIMUM_PASSWORD_LENGTH, src/indijobhunter/api/auth.py).
MINIMUM_APP_PASSWORD_LENGTH=15

say() { printf '%s\n' "$@"; }
# A warning or an error: its first line marked, the next ones indented under it.
warn() {
  printf '❗ %s\n' "$1" >&2
  shift
  for line; do printf '   %s\n' "$line" >&2; done
}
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
# A part of what the script does, apart from the one before it: a blank line, a bold title.
section() { printf '\n%s%s%s\n' "$bold" "$1" "$plain"; }

# The new .env, written aside before it replaces the old one: it holds the passwords, so it never
# stays behind, even when the script is interrupted.
temporary=""
trap '[ -z "$temporary" ] || rm -f "$temporary"' EXIT
# Compose, while it builds and starts the app in the background: an interrupted script stops it,
# as a command in the background of a script ignores Ctrl+C.
background=""
stop_background() { [ -z "$background" ] || kill "$background" 2>/dev/null || true; }
# The key is typed with the terminal's echo off: an interruption gives it back.
restore_terminal() { [ ! -t 0 ] || stty echo 2>/dev/null || true; }
trap 'stop_background; restore_terminal; exit 130' INT
trap 'stop_background; restore_terminal; exit 143' TERM

# The value of a key in .env as Compose reads it: its last `KEY=value` line, `export ` and spaces
# around `=` allowed; a quoted value up to its closing quote; an unquoted one without a comment
# after a space nor the spaces around it; a Windows line end ignored.
env_value() {
  [ -f .env ] || return 0
  awk -v key="$1" -v single_quote="'" '
    {
      line = $0
      sub(/\r$/, "", line)
      sub(/^[ \t]*(export[ \t]+)?/, "", line)
      if (index(line, key) != 1) next
      rest = substr(line, length(key) + 1)
      if (rest !~ /^[ \t]*=/) next
      sub(/^[ \t]*=/, "", rest)
      trimmed = rest
      sub(/^[ \t]+/, "", trimmed)
      quote = substr(trimmed, 1, 1)
      if (quote == "\"" || quote == single_quote) {
        value = substr(trimmed, 2)
        end = index(value, quote)
        if (end) value = substr(value, 1, end - 1)
      } else {
        value = rest
        sub(/[ \t]+#.*$/, "", value)
        sub(/^[ \t]+/, "", value)
        sub(/[ \t]+$/, "", value)
      }
      found = 1
    }
    END { if (found) print value }
  ' .env
}

# A password as Compose reads it: from the shell's environment first, else from .env. (The models'
# keys reach the API from .env alone.)
configured_value() {
  eval "from_shell=\${$1:-}"
  if [ -n "$from_shell" ]; then printf '%s\n' "$from_shell"; else env_value "$1"; fi
}

# Set a key in .env: its last line replaced (the one Compose reads), or a line added. The new
# file is written aside, readable by its owner only, then moved over the old one, so a failure
# halfway leaves the old one whole; the value goes through the environment, never on a command
# line another user of the machine could read.
set_env_value() {
  temporary=$(mktemp .env.XXXXXX)
  NEW_VALUE=$2 awk -v key="$1" '
    function is_the_key(line) {
      sub(/\r$/, "", line)
      sub(/^[ \t]*(export[ \t]+)?/, "", line)
      return index(line, key) == 1 && substr(line, length(key) + 1) ~ /^[ \t]*=/
    }
    NR == FNR { if (is_the_key($0)) last = FNR; next }
    FNR == last { print key "=" ENVIRON["NEW_VALUE"]; next }
    { print }
    END { if (!last) print key "=" ENVIRON["NEW_VALUE"] }
  ' .env .env >"$temporary"
  mv "$temporary" .env
  temporary=""
}

random_password() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32; }

# Every model call goes through OpenRouter, with this key.
has_openrouter_key() { [ -n "$(env_value OPENROUTER_API_KEY)" ]; }

# Whether OpenRouter takes the key of .env: `valid`, `refused` (it answers 401, as the app's own
# client reads it: a key revoked or mistyped), or `unknown` (no curl, no network, OpenRouter down,
# a 403 from a firewall on the way), which asks nothing. Reading the key's own details costs no
# credit. The key reaches curl on its input, never on a command line another user of the machine
# could read, and never through a proxy; curl reads none of the user's own configuration (`-q`),
# which could trace the call, its key with it, to a file.
openrouter_key_check() {
  command -v curl >/dev/null 2>&1 || { echo unknown; return 0; }
  key_status=$(env_value OPENROUTER_API_KEY | awk '{ printf "header = \"Authorization: Bearer %s\"\n", $0 }' |
    curl -q --noproxy '*' --proto '=https' --silent --output /dev/null --write-out '%{http_code}' \
      --max-time 10 --config - https://openrouter.ai/api/v1/key 2>/dev/null) || key_status=""
  case $key_status in
    200) echo valid ;;
    401) echo refused ;;
    *) echo unknown ;;
  esac
}

# The key typed at a terminal into `key`, with its echo off before the question shows, so nothing
# typed ever appears; empty when nothing was.
read_openrouter_key() {
  stty -echo 2>/dev/null || true
  # In bold and pointed at: the script waits here, and a person must not miss it.
  printf '\n%s👉 Paste your OpenRouter key, then press Enter (what you type stays hidden):%s ' "$bold" "$plain"
  read -r key || key=""
  restore_terminal
  printf '\n'
}

# Called outside any condition, so a failed write stops the script rather than claim the key saved.
write_openrouter_key() {
  set_env_value OPENROUTER_API_KEY "$key"
  say "   ✓ Key written to .env, readable by you only and never committed."
}

# Whether the local database holds a user's data: a profile, which the onboarding saves first. It
# starts the database alone if needed and asks it through its own socket, with no password; a
# database whose schema the API never applied holds none. `docker compose exec` passes on its
# input: given none, it leaves the terminal to the question that follows.
has_user_data() {
  docker compose up -d --wait db </dev/null >/dev/null 2>&1 || return 1
  [ "$(docker compose exec -T db psql -U indijobhunter -d indijobhunter -tAc \
    'select exists (select from app.profile)' </dev/null 2>/dev/null)" = t ]
}

# Whether the person running the script sits at this machine's desktop: not over SSH, where a Mac
# would open things on its own screen, out of their sight.
has_desktop() {
  [ -z "${SSH_CONNECTION:-}${SSH_TTY:-}" ] || return 1
  [ "$(uname -s)" = Darwin ] ||
    { [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null 2>&1; }
}

# Open the app in the browser, with the desktop's own application. Fails when there is none, as
# over SSH: the caller then prints the address.
open_in_browser() {
  has_desktop || return 1
  if [ "$(uname -s)" = Darwin ]; then open "$1"; else xdg-open "$1" >/dev/null 2>&1; fi
}

# Open a file in the desktop's text editor: `open -t` on macOS, which knows no application for
# `.env`. The caller checks there is a desktop.
open_in_editor() {
  if [ "$(uname -s)" = Darwin ]; then open -t "$1"; else xdg-open "$1" >/dev/null 2>&1; fi
}

printf '%s👋 IndiJobHunter: the whole app on this machine%s\n\n' "$bold" "$plain"

# 1. Docker, answering, with a recent enough Compose.
command -v docker >/dev/null 2>&1 ||
  fail "Docker is not installed." \
    "Install Docker Desktop (https://docs.docker.com/get-started/get-docker/) or Colima," \
    "then run ./start.sh again."
if ! docker_error=$(docker info 2>&1 >/dev/null); then
  reason=$(printf '%s\n' "$docker_error" | grep -v '^[[:space:]]*$' | head -n 1)
  fail "Docker does not answer${reason:+: $reason}" \
    "Start Docker Desktop, or Colima (colima start). On Linux, start Docker's service and" \
    "check that your user may use it (the docker group). Then run ./start.sh again."
fi
compose_version=$(docker compose version --short 2>/dev/null || true)
compose_version=${compose_version#v}
major=${compose_version%%.*}
minor=${compose_version#*.}
minor=${minor%%.*}
case "$major.$minor" in *[!0-9.]* | .* | *.) major=0 minor=0 ;; esac
if [ "$major" -lt 2 ] || { [ "$major" -eq 2 ] && [ "$minor" -lt "$MINIMUM_COMPOSE_MINOR" ]; }; then
  fail "Docker Compose ${compose_version:-is missing}: 2.$MINIMUM_COMPOSE_MINOR or later needed." \
    "Update Docker Desktop or Colima; on Linux, install Docker's Compose plugin." \
    "Then run ./start.sh again."
fi
# Docker Desktop, once removed, may leave its credential helper named in Docker's settings: every
# image download then fails, as seen with Colima.
docker_config="${DOCKER_CONFIG:-${HOME:-}/.docker}/config.json"
if grep -q '"credsStore"[[:space:]]*:[[:space:]]*"desktop"' "$docker_config" 2>/dev/null &&
  ! command -v docker-credential-desktop >/dev/null 2>&1; then
  fail "Docker cannot download images: $docker_config names Docker Desktop's" \
    "credential helper (\"credsStore\": \"desktop\"), which is not installed." \
    "Delete that line, and a comma it leaves before a closing brace, then run ./start.sh again."
fi
say "   ✓ Docker is running (Compose $compose_version)"

# 2. A database password lost while its database is still there: a new one would not open it.
project=${COMPOSE_PROJECT_NAME:-$(env_value COMPOSE_PROJECT_NAME)}
project=${project:-indijobhunter}
# Compose reads its file, so needs a value for each password, even to delete: any one does.
delete_database="INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose down -v"
if [ -z "$(configured_value INDIJOBHUNTER_DATABASE_PASSWORD)" ] &&
  docker volume inspect "${project}_database" >/dev/null 2>&1; then
  # The volume lives in Docker's storage, not in this folder, under a name every copy shares
  # (docs/deployment.md, "Where the data lives"): say where it most likely comes from, and the
  # ways to keep its data before the one that deletes it.
  if [ ! -t 0 ]; then
    fail "INDIJOBHUNTER_DATABASE_PASSWORD is empty, but the database ${project}_database already" \
      "exists on this machine. Docker keeps it outside this folder, so it is most likely another" \
      "copy's of the app, or an earlier install's whose .env was deleted, and it keeps the" \
      "password of its first start. To keep its data, then run ./start.sh again:" \
      "- put its password back in .env;" \
      "- or set a new one through its container (docs/deployment.md, \"Where the data lives\");" \
      "- or give this copy a database of its own: COMPOSE_PROJECT_NAME=<a name> in .env." \
      "To start from nothing and lose its data, run in $PWD: $delete_database"
  fi
  section "💾 A database whose password is lost"
  say "   The database ${project}_database already exists on this machine. Docker keeps it" \
    "   outside this folder, so it is most likely another copy's of the app, or an earlier" \
    "   install's whose .env was deleted. It keeps the password of its first start, and" \
    "   INDIJOBHUNTER_DATABASE_PASSWORD is empty in .env: a new password would not open it." \
    "   Type reset to delete that database and start from zero, or press Enter to stop with" \
    "   nothing changed."
  printf '   Your choice: '
  read -r choice || choice=""
  [ "$choice" = reset ] || fail "Stopped: nothing was changed." \
    "To keep that database's data, then run ./start.sh again:" \
    "- put its password back in .env;" \
    "- or set a new one through its container (docs/deployment.md, \"Where the data lives\");" \
    "- or give this copy a database of its own: COMPOSE_PROJECT_NAME=<a name> in .env."
  INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose down -v \
    >/dev/null 2>&1 || fail "The database could not be deleted. From $PWD: $delete_database"
  say "   ✓ The database is deleted: the app starts again from zero."
fi

# 3. .env, readable by its owner only, and the passwords it lacks.
if [ ! -f .env ]; then
  (umask 077 && cp .env.example .env)
  say "   ✓ .env created from .env.example"
fi
for key in INDIJOBHUNTER_DATABASE_PASSWORD INDIJOBHUNTER_APP_PASSWORD; do
  if [ -z "$(configured_value "$key")" ]; then
    set_env_value "$key" "$(random_password)"
    say "   ✓ $key generated in .env"
  fi
done

# 4. The models' key, typed at a terminal with its echo off and written to .env; with no
# terminal, the user is told to set it there. Then OpenRouter is asked whether it takes the key:
# one it refuses is asked for again at a terminal, until it takes one or the user keeps it.
if ! has_openrouter_key; then
  section "🔐 Your OpenRouter key"
  say "   The AI steps go through OpenRouter: create a key on https://openrouter.ai/keys," \
    "   on an account with a few cents of credit."
  if [ -t 0 ]; then
    read_openrouter_key
    [ -z "$key" ] || write_openrouter_key
  else
    say "   Set OPENROUTER_API_KEY in $PWD/.env."
  fi
  has_openrouter_key ||
    warn "No OpenRouter key in .env: the app starts, but refuses runs, keyword" \
      "generation and the LinkedIn import until you add one and run ./start.sh again."
  say "   Optional, in .env: a LinkedIn session, a proxy, traces, the morning report."
fi
if has_openrouter_key; then
  key_check=$(openrouter_key_check)
  if [ "$key_check" = refused ] && [ -t 0 ]; then
    section "🔐 OpenRouter refuses your key"
    say "   The key in .env was revoked or mistyped: create one on https://openrouter.ai/keys," \
      "   then type it, or press Enter to keep the one in .env."
    while [ "$key_check" = refused ]; do
      read_openrouter_key
      [ -n "$key" ] || break
      write_openrouter_key
      key_check=$(openrouter_key_check)
      [ "$key_check" != refused ] || say "   OpenRouter refuses this one too: type another, or press Enter."
    done
  fi
  case $key_check in
    valid) say "   ✓ OpenRouter accepts the key" ;;
    refused)
      warn "OpenRouter refuses the key in .env: the app starts, but runs, keyword generation and" \
        "the LinkedIn import fail at their first AI step until you replace it and run ./start.sh" \
        "again." ;;
    *) say "   The key could not be checked with OpenRouter now: the first run will tell." ;;
  esac
fi
app_password=$(configured_value INDIJOBHUNTER_APP_PASSWORD)
[ "${#app_password}" -ge "$MINIMUM_APP_PASSWORD_LENGTH" ] ||
  fail "INDIJOBHUNTER_APP_PASSWORD is too short." \
    "The app needs $MINIMUM_APP_PASSWORD_LENGTH characters at least: make it longer, or empty it" \
    "for ./start.sh to generate one."

# 5. Data already there: continue with it, or start again from zero, which deletes the database
# (its volume) and keeps .env, as the Settings page's button does. Asked only of a person at a
# terminal, and only `reset` typed in full deletes.
if [ -t 0 ] && docker volume inspect "${project}_database" >/dev/null 2>&1 && has_user_data; then
  section "💾 Your data"
  say "   This machine already holds IndiJobHunter's data: a profile, its offers and runs." \
    "   Press Enter to continue with it, or type reset to delete it all and start from zero" \
    "   (.env, with its passwords and keys, stays)."
  printf '   Your choice: '
  read -r choice || choice=""
  if [ "$choice" = reset ]; then
    docker compose down -v >/dev/null 2>&1 ||
      fail "The data could not be deleted. From $PWD: docker compose down -v, then ./start.sh."
    say "   ✓ The data is deleted: the app starts again from zero."
  else
    say "   ✓ Continuing with the data already there."
  fi
fi

# 6. The app, built and started; Compose returns once every service answers. The variable keeps
# an unchanged image's id, so a rebuild recreates only what changed (docs/deployment.md). Its
# output, a page of build steps, goes to a log, shown only when the start fails; at a terminal,
# the seconds go by meanwhile.
section "🔨 Building and starting the app (a few minutes the first time)"
log=$(mktemp "${TMPDIR:-/tmp}/indijobhunter-start.XXXXXX")
began=$(date +%s)
BUILDX_NO_DEFAULT_ATTESTATIONS=1 docker compose up -d --build --wait >"$log" 2>&1 &
background=$!
if [ -t 1 ]; then
  while kill -0 "$background" 2>/dev/null; do
    printf '\r   ⏳ %s s' "$(($(date +%s) - began))"
    sleep 1
  done
  printf '\r\033[K'
fi
if wait "$background"; then started=yes; else started=""; fi
background=""
if [ -z "$started" ]; then
  tail -n 30 "$log" >&2
  fail "The app did not start: the lines above, the end of Docker's output, say why." \
    "If port 8080 is taken, set INDIJOBHUNTER_ADDRESS=127.0.0.1:<another port> in .env." \
    "Docker's whole output: $log" \
    "The services' logs, from $PWD: docker compose logs api (or db, web)."
fi
rm -f "$log"
say "   ✓ Started in $(($(date +%s) - began)) s"

# 7. The browser, at the address the interface is published on, and where the app's password is.
address=$(docker compose port web 8080 2>/dev/null || true)
address=${address:-127.0.0.1:8080}
host=${address%:*}
case "$host" in 127.0.0.1 | 0.0.0.0 | "[::]" | "::" | "") host=localhost ;; esac
url="http://$host:${address##*:}"
if open_in_browser "$url"; then
  section "✅ IndiJobHunter runs at $url, opened in your browser"
else
  section "✅ IndiJobHunter runs at $url"
fi
say "   Stop it: docker compose stop, from $PWD." \
  "   Update it: back up the database, check out the latest release, then ./start.sh" \
  "   (docs/deployment.md, \"Redeploying\")."
# The app's password, which the sign-in asks for, is never printed: the line that says where it
# is comes last and stands out. Until the onboarding saved a profile, the user may never have
# signed in (a first start, or its retry after a failed one): read at a terminal on a desktop,
# .env then opens in a text editor once they have had 5 seconds to read where to look.
if [ -t 1 ] && has_desktop && ! has_user_data; then open_env=yes; else open_env=""; fi
printf "\n%s👉 Sign in with the app's password: the value of INDIJOBHUNTER_APP_PASSWORD in .env%s\n" \
  "$bold" "$plain"
if [ -n "$open_env" ]; then
  say "   ($PWD/.env, which opens in 5 seconds)."
else
  say "   ($PWD/.env)."
fi
if [ -n "$open_env" ]; then
  sleep 5
  open_in_editor "$PWD/.env" || say "   .env could not be opened: open $PWD/.env yourself."
fi
