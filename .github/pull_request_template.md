## What changes and why

<!-- In your own words: what the change does, and the issue it answers. -->

## What it changes in an install's data

<!-- A migration, memory emptied, a step to take, for the next release's notes. "Nothing" if none. -->

## Checks

What each part needs is in [docs/codebase.md](https://github.com/Bptmn/IndiJobHunter/blob/main/docs/codebase.md#tests-and-checks), "Tests and checks".

- [ ] `uv lock --check`, ruff, mypy and `uv run pytest -m "not live"`
- [ ] `src/` or a database test changed: `uv run pytest -m database -rs`, none skipped
- [ ] `web/` changed: its lint, typecheck, `npm run api:types` (`web/src/api/schema.d.ts` unchanged), tests and build
- [ ] An API route or model changed: `uv run indijobhunter openapi`, then `npm run api:types` in `web/`, both committed
- [ ] What goes into an image changed (a Dockerfile, a dependency, `docker-compose.yml`...): `scripts/check-images.sh`
- [ ] The page of `docs/` that describes the part is updated, and a lasting choice is in `docs/decisions.md`
- [ ] Only synthetic data: no real offer, company or person, no key or cookie
- [ ] Written with an AI agent: named here and in the commits' `Co-Authored-By:` trailer
