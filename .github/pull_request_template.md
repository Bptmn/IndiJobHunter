## What changes and why

<!-- In your own words: what the change does, and the issue it answers. -->

## What it changes in an install's data

<!-- A migration, memory emptied, a step to take, for the next release's notes. "Nothing" if none. -->

## Checks

- [ ] `uv lock --check`, ruff, mypy and `uv run pytest -m "not live"`
- [ ] `src/` or a database test changed: `uv run pytest -m database -rs`, none skipped
- [ ] `web/` changed: its lint, typecheck, `npm run api:types` (`src/api/schema.d.ts` unchanged), tests and build
- [ ] An image or the compose file changed: `scripts/check-images.sh`
- [ ] The page of `docs/` that describes the part is updated
- [ ] Only synthetic data: no real offer, company or person, no key or cookie
- [ ] Written with an AI agent: named here and in the commits' `Co-Authored-By:` trailer
