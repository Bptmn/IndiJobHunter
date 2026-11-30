#!/bin/bash
# A dump of the app's database, compressed, kept two weeks: what a server runs every day from
# root's crontab (docs/deployment.md, "Backups"). It finds the database's container by the labels
# Compose gives it, so it runs from anywhere on the machine. A dump holds the profile and the
# triage: the folder and its dumps are readable by their owner only.
# Usage: backup-database.sh <Compose project> [folder]
#   project: the name Compose runs the app under (`indijobhunter` by default; with Dokploy, the
#            application's App Name); folder: /var/backups/<project> by default.
set -euo pipefail
project="${1:?the name of the Compose project, such as indijobhunter}"
folder="${2:-/var/backups/$project}"
# Two weeks of daily dumps: a lost day of triage is found in the one before.
DAYS_KEPT=14

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

container=$(docker ps --quiet \
  --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.service=db")
[ -n "$container" ] || { say "no running database container in the project $project" >&2; exit 1; }

umask 077
mkdir -p "$folder"
chmod 700 "$folder"
# A dump cut short by a killed run, never renamed.
rm -f "$folder/$project"-*.sql.gz.part
file="$folder/$project-$(date +%Y-%m-%d-%H%M).sql.gz"
# Written aside, then renamed: a dump cut short never passes for a whole one.
trap 'rm -f "$file.part"' EXIT
docker exec "$container" pg_dump -U indijobhunter indijobhunter | gzip >"$file.part"
mv "$file.part" "$file"
find "$folder" -name "$project-*.sql.gz" -mtime "+$((DAYS_KEPT - 1))" -delete
say "saved $file"
