# Contributing

Thank you for helping. IndiJobHunter is a personal tool, one user per install, kept by one person
in their spare time: answers come on a best-effort basis, and a small, focused change is the
quickest to review. To find your way, start from [the guide](docs/README.md);
[docs/index.md](docs/index.md) maps every page and folder.

## Before you start

- **A bug**: open an issue with what you ran (the CLI, the compose file, the commit), what
  happened, what you expected and the shortest steps that reproduce it; its form asks for each. Remove what is yours
  from logs and screenshots first: your profile, keys and session cookies, real offers.
- **A feature, a new source or a new setting**: open an issue first, so we agree on it before you
  write the code. Some directions are set on purpose and their reasons are in
  [docs/decisions.md](docs/decisions.md): one user, no accounts; no hosted service; no option
  nobody needs yet; a run's eliminatory decisions made by code, not by a model.
- **A vulnerability**: never in an issue. Report it privately, as [SECURITY.md](SECURITY.md)
  says.

## Working with an AI coding agent

Agents are welcome: the project itself is written with them ([docs/agents.md](docs/agents.md)).

- **Run your agent from the repository's root**, so it reads [AGENTS.md](AGENTS.md): the
  commands, the architecture rules, the conventions. Before it edits a part, it reads that part's
  rule in [.claude/rules/](.claude/rules/) (Claude Code loads them on its own).
- **You answer for every line.** Read the diff, understand it, run the checks, and describe the
  change in your own words. A pull request or an issue no person has read is closed.
- **Say which agent wrote it.** A commit an agent wrote ends with a `Co-Authored-By:` trailer
  naming it, as `AGENTS.md` asks; say so in the pull request too.

## Only synthetic data

The repository holds no real offer, company or person: the tests' fixtures and the example
profiles are made up. Never commit `.env`, `settings.yaml`, a real profile or its keywords, a
run's output, a SQLite file or a session cookie. An answer recorded from a site for a test keeps
its shape, with its offers, companies and people replaced by invented ones.

## Setting up and checking

Python 3.12 or later with [uv](https://docs.astral.sh/uv/), and Node 22.12 or later for the
interface.

```bash
uv sync
uv lock --check
uv run pytest -m "not live"
uv run ruff check . && uv run ruff format --check .
uv run mypy
cd web && npm ci && npm run lint && npm run typecheck && npm run api:types && npm test && npm run build
```

`npm run api:types` must leave `web/src/api/schema.d.ts` unchanged. The tests run offline, on fakes
and recorded answers. What each part needs before a commit or a push, the database tests and the
images included, is in [docs/codebase.md](docs/codebase.md), "Tests and checks". A real run calls the
sites and paid models with your own keys, a `--limit` run too: `--limit` keeps it short, it
does not make it free.

## A pull request

- From a branch of your fork into `main`: one change per pull request, a commit per point, with a
  conventional subject (`fix(sources): ...`, `docs: ...`).
- The checks pass: CI runs them all on every pull request (a first-time contributor's run waits
  until a maintainer approves it).
- The page of `docs/` that describes the part is updated in the same pull request, in English; a
  lasting choice goes to `docs/decisions.md` with its reason.
- A change to what an install stores (a migration, memory emptied) says so in the pull request,
  for the next release's notes ([decision](docs/decisions.md#what-an-update-does-to-an-installs-data)).
- A new source, or a new way of reading a site, follows the
  [add-source](.claude/skills/add-source/SKILL.md) procedure: the real site analysed first, its
  parameters measured in `docs/sources.md`, a conformance case on recorded answers.
- It is merged as one commit once CI passes and the review is done.

## Licence

By contributing, you agree that your contribution is licensed under the project's
[MIT licence](LICENSE).
