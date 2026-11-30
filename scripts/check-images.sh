#!/bin/bash
# Builds the images and starts the whole app with the compose file, as a deployment does, with
# throwaway values, then checks what a deployment relies on: in CI on every pull request
# (.github/workflows/ci.yml, its images job), and by hand before pushing a change to what goes into
# the images or the compose file:
# - the database gives the app a login of its own, not a superuser, and the superuser no password,
#   and ends a transaction left open;
# - the API runs as its unprivileged user, applied its migration, and refuses a request without a
#   session with its Content-Security-Policy and HSTS headers, through the interface's /api/;
# - its health check reaches it directly, never through the HTTP_PROXY a deployment may set;
# - the interface serves its strict headers, and the session's cookie is Secure over HTTPS only.
# Usage: scripts/check-images.sh, from anywhere in the repository. The project's name and port are
# this run's own, so sessions sharing the machine never meet; everything goes at the end.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
run="ijh-check-$$"
work=$(mktemp -d)
headers="$work/headers"
# A database password with what a URL would choke on: the API reads it apart from its URL.
cat >"$work/check.env" <<'ENV'
INDIJOBHUNTER_DATABASE_PASSWORD=a/database+password=for%the@check
INDIJOBHUNTER_APP_PASSWORD=a-password-for-this-check
INDIJOBHUNTER_ADDRESS=127.0.0.1:
ENV
# The checkout's own `.env` stays out: its keys would reach this check's API (a real model key, a
# real morning report).
cat >"$work/no-env.yml" <<'YAML'
services:
  api:
    env_file: !reset []
    # A proxy that refuses every connection: the API is healthy only if its check goes around it.
    environment:
      HTTP_PROXY: http://127.0.0.1:9
YAML
compose() {
  docker compose -f docker-compose.yml -f "$work/no-env.yml" --env-file "$work/check.env" \
    -p "$run" "$@"
}
cleanup() {
  compose down -v --rmi local >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
# A check that fails says which, with the headers it read.
expect() {
  grep -qi "$1" "$headers" || { echo "missing: $1" >&2; cat "$headers" >&2; exit 1; }
}

# The API's health checks say why it stayed unhealthy, which its logs never tell.
health_checks() {
  docker inspect --format '{{range .State.Health.Log}}{{.Output}}{{end}}' "$(compose ps -aq api)"
}
compose up -d --build --wait --quiet-pull >"$work/up.log" 2>&1 \
  || { cat "$work/up.log" >&2; compose logs >&2; health_checks >&2 || true
       echo "the app did not start" >&2; exit 1; }
web="http://127.0.0.1:$(compose port web 8080 | sed 's/.*://')"

logins=$(compose exec -T db psql -U postgres -tA -c \
  "select rolname, rolsuper, rolpassword is null from pg_authid
   where rolname in ('postgres', 'indijobhunter') order by rolname")
[ "$logins" = $'indijobhunter|f|f\npostgres|t|t' ] \
  || { echo "unexpected database logins: $logins" >&2; exit 1; }
idle=$(compose exec -T db psql -U indijobhunter -d indijobhunter -tA \
  -c "show idle_in_transaction_session_timeout")
[ "$idle" = "5min" ] || { echo "a transaction left open lasts $idle" >&2; exit 1; }
echo "Database: the app's own login, not a superuser; the superuser without a password; a"
echo "transaction left open ends after 5 minutes."

uid=$(compose exec -T api id -u)
[ "$uid" = "10001" ] || { echo "the API runs as uid $uid, not 10001" >&2; exit 1; }
api_log=$(compose logs api 2>&1)
grep -q "Applied the migration 0001_schema.sql" <<<"$api_log" \
  || { echo "the API did not apply its migration" >&2; echo "$api_log" >&2; exit 1; }
curl -s -o /dev/null -D "$headers" "$web/api/profile"
expect "^HTTP/[0-9.]* 401"
expect "content-security-policy: default-src 'none'; frame-ancestors 'none'"
expect "strict-transport-security"
echo "API: unprivileged, its migration applied, 401 without a session through /api/, CSP, HSTS."

curl -sfI "$web/offers" >"$headers"
expect "content-security-policy: default-src 'self'; script-src 'self';"
expect "connect-src 'self';"
expect "strict-transport-security"
expect "cross-origin-opener-policy: same-origin"
# A sign-in: the cookie is Secure when the browser came over HTTPS (a proxy in front says so),
# and only then.
sign_in() {
  curl -s -o /dev/null -D "$headers" "$@" -H 'Content-Type: application/json' \
    -d '{"password": "a-password-for-this-check"}' "$web/api/session"
}
sign_in -H 'X-Forwarded-Proto: https'
expect "^set-cookie: indijobhunter_session=.*; Secure"
sign_in
expect "^set-cookie: indijobhunter_session="
if grep -qi "^set-cookie:.*secure" "$headers"; then
  echo "the cookie is Secure over plain HTTP" >&2; cat "$headers" >&2; exit 1
fi
echo "Interface: its Content-Security-Policy, HSTS and COOP; the cookie Secure over HTTPS only."
