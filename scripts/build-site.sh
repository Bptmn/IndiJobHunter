#!/bin/bash
# Builds the project's site, one static page that GitHub Pages serves (docs/codebase.md, "The
# project's site"): the files of site/, and the images it shows, copied from where the README
# takes them, so each lives once in the repository.
# Usage: scripts/build-site.sh <folder>, from any folder, into a folder that does not exist yet:
# .github/workflows/pages.yml builds into _site, and so does a local preview
# (`rm -rf _site && scripts/build-site.sh _site`, then serve _site).
set -euo pipefail
if [ $# -ne 1 ]; then
  echo "usage: scripts/build-site.sh <folder that does not exist yet>" >&2
  exit 2
fi
# Two statements, so a parent folder that does not exist stops the script (set -e sees only the
# last command substitution of an assignment).
parent=$(cd "$(dirname "$1")" && pwd)
out="$parent/$(basename "$1")"
# The repository is the script's parent folder, wherever it is called from.
cd "$(dirname "${BASH_SOURCE[0]}")/.."
mkdir "$out"
cp -R site/. "$out/"
cp web/public/favicon.svg "$out/logo.svg"
cp docs/logo-dark.svg docs/screenshots/demo.gif docs/social-preview.png "$out/"
cp -R src/indijobhunter/sources/logos "$out/logos"
