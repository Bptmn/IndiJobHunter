# Codebase

How the code is organised and checked: the project's vocabulary, the layers and the rules between them, the tests and checks that guard them, and the project's site. Where each part lives is in the [index](index.md#layout). The code, the documentation and the conversations use the glossary's words as they are; when LangGraph already has a word for a concept, the project uses it.

Guiding principle: **modules plugged in and out by configuration.** The core only knows interfaces; what it is given (sources, models, outputs, storage, origin of the parameters) is chosen without changing it.

## Glossary

| Term | French | Name in the code | What it is | LangGraph equivalent |
|---|---|---|---|---|
| **Core** | cœur | `graph/`, `analysis/`, `domain/`, `dedup.py`, `memory.py` | The run graph and its analysis steps. A plain workflow that knows no user, site, database or interface. | compiled `StateGraph` |
| **Run** | passage | `run` (`run_id`) | One execution of the core. | a trace, whose id is the `run_id` |
| **Step** | étape | node (`summarize_triage`, `plan_collection`...) | One stage of a run. | node |
| **Branch** | branche | `Send` | The same step started in parallel, once per source or per offer. The next step waits for every branch; an offer's branch (`analyse_offer`) goes through its own steps without waiting for the others. | `Send` |
| **State** | état | `RunState` | What the steps pass to each other during a run. | state |
| **Context** | contexte | `RunContext` | Everything the core is given for a run: parameters, modules and run options. Never saved. | `context_schema`, `Runtime.context` |
| **Parameters** | paramètres | `RunParameters` | The **data** a run is for: profile, keywords, the settings that apply, and the user's recent triage (`recent_triage`, the database's only). Checked before the run. | in the context |
| **Settings** | réglages (pages Sources et Settings, et le score minimum affiché dans Offers) | `config/settings.py` (`Settings`): `settings.yaml` for the CLI, `app.settings` for the API | How the app runs and what the user chooses around the runs: sources and their options, a model per step, the relevance threshold, the daily run and its time, lowest score shown, when offers move to the archive, the time zone; for the CLI, its outputs. Every one has a default in the code (`config/defaults/settings.yaml`, each source's options model, the fields of `Settings`); only what differs is stored (`overrides_of`), read laid over the defaults (`settings_from`). | none |
| **Run options** | options du passage | `RunOptions` | How to start this run: dry run, limit, sources, how many days back a source with nothing read yet reads (`lookback_days`, the last day unless a first run, the onboarding's or the inbox's fresh start, asks for more), its id when the caller names it, whether it keeps memory and checkpoints in the database (`memory_in_database`, the API's runs) and whether it takes up a run a restart cut short (`resume`, with the run's start). | none |
| **Module** | module | `SourceSpec` registry, sink registry, `LLMClient` | **Code** plugged in or out by configuration. Each family has a contract and a registry. | none |
| Source module | module source | `sources/<site>.py`, `Source` contract | Reads one site: `fetch_offers` and, when needed, `fetch_offer_details`. Speaks the common format. | none |
| Model module | module modèles | `llm/` (`LLMClient`, `RoutedLLMClient`, `OpenRouterCatalog`) | Gives access to the LLMs through OpenRouter: one model per step, its fallback, the cost; OpenRouter's list of models for the Settings page. | `ChatOpenRouter` |
| Output module | module de sortie | `sinks/` (`Sink` contract) | Sends the results somewhere: JSON files, the console or the database. Optional. | none |
| **Common format** | format commun | `domain/` (`RawItem`, `SourceFacts`, `QualifiedOffer`...) | The vocabulary modules and core share. | none |
| **Origin of the parameters** | origine des paramètres | `config/parameter_store.py` (`ParameterStore`) | Where the parameters come from: YAML files for the CLI (`FileParameterStore`), the database for the API (`PostgresParameterStore`). | none |
| **Memory** | mémoire | `memory.py` (`Memory`) over a `BaseStore` | What the runs learned, per profile, under its key (`RunParameters.profile_key`: the profile file's name, or `profile` in the database, which holds one): offers seen (their dedup keys, and the profile that excluded an excluded one), source cursors, what each source last read its whole window with (the profile, and its keywords), the last summary of the triage. | store (long-term memory) |
| **Storage** | stockage | `memory_backends.py` | Where memory lives: the API's database for the API's runs, with their checkpoints; for a CLI run, RAM (nothing kept). | `PostgresStore`, `InMemoryStore` |
| **Schema** | schéma | `database/` (`apply_migrations`, `migrations/`) | The tables of the API's database: numbered migrations the API applies at its start, each once, recorded in `public.schema_migrations`; part of the assembly. | none |
| **Checkpoints** | points de reprise | `memory_backends.open_checkpointer`, `graph/build.py` (`state_version`, `checkpointed_types`) | What is saved of a run while it goes, after each step and each branch, so that a run a restart paused (pause, `RunPausedError`) is taken up where it was (resume); only for the API's runs, deleted when the run ends. | checkpointer (`PostgresSaver`), thread (`thread_id`: the run id) |
| **Result** | résultat | `RunResult` | What a run returns: its summary and its offers, best first. | final state |
| **Progress** | avancement | `StageProgress`, `on_stage_progress`; `SourceProgress`, `on_source_progress` | What a run streams while it goes: each branch of each step as it starts and as it finishes, with what it wrote, and each source's share of the steps that read the sites (its collection, the detail pages it went through). The API makes of it the step running now and the live funnel, for the interface, and readable lines in its logs; the CLI prints the branches step by step. | `graph.stream(stream_mode=["tasks", "updates", "custom"])`, `runtime.stream_writer` |
| **Assembly** | assemblage | `runner.py` | Builds the modules, checks the parameters, plugs in the storage, runs the core, returns the result and streams the progress. | none |
| **Entry points** | points d'entrée | `cli/`, `api/` (its scheduler starts the daily run: `api/scheduler.py`) | The ways to trigger the assembly. | none |
| **Interface** | interface | `web/` | The web application. It only talks to the API. | none |
| **User** | utilisateur | none in the code: the app has one, and no table, run or memory key names them; `require_session` in `api/services.py` checks their session | Whoever installs the app and signs in with the app's password, with every right: runs, keyword generations and imports without limit, the daily run, their own accounts (LinkedIn's signed-in search; the proxy, `HTTP_PROXY`, that a source's requests switch to when a site blocks them, or refuses them for now three times in a row, LinkedIn's signed-in search never) and the links to an offer's traces. Bounded only by the caps the models validate (10 keywords, 5 countries, a week read back) and the requests per minute of an address. | none |
| **Session** | session | `AppPassword` in `api/auth.py`, the routes of `api/routes/session.py` | What signing in with the app's password opens: a cookie of 30 days the page's scripts cannot read, its end date signed with a key drawn from the password, so nothing is stored and a new password ends every session. | none |
| **Daily run** | passage quotidien | `api/scheduler.py` (`DailyRunScheduler`) | The run the API starts each day once the profile exists, at the time the settings say, when it is on. | none |
| **Run manager** | gestionnaire des passages | `api/run_manager.py` (`RunManager`) | Runs the API's runs, each in a thread of its own, one at a time; it lives in the API process, its runs recorded in the database so that a restart takes them up. | none |
| **Inbox** | boîte de réception (page Offers) | `reporting/inbox.py` (`PostgresInbox`) | The qualified offers of a profile across runs, with the user's tracking status. | none |
| **Tracking status** | statut de suivi | `TrackingStatus`, the `tracking_*` columns of `app.offers` | The user's decision on an offer (to review, interested, applied, dismissed), the reason a dismissal gives, and its note; a run never writes it. | none |
| **Archive** | archives | `is_archived` in `reporting/inbox.py`, `app.offers.archived_at` | The inbox's tab of the offers found more than the user's `archive_after_days` ago (15 at most, counted from the run that found them), whatever their status, and of the applications the user archived by hand; read at each listing, the decision kept. | none |
| **Offer retention** | conservation des offres | `api/offer_retention.py` | Offers leave the database 30 days after their publication unless the user applied to them; memory keeps them as seen until it forgets them, after 30 days too. | none |
| **Morning report** | rapport du matin | `api/health_report.py` (`HealthReporter`) | The email the API sends the user once a day: the API is up and the database answers. Its absence is the alert. | none |
| **Utility** | utilitaire | `sources/http.py`, `sources/html.py`, `sources/amounts.py`, `sources/values.py`, `domain/text.py` | Shared code that modules call (polite HTTP client, HTML to text, amounts written by people, the values a site's answer holds, text folding). | none |
| **Command** | commande | `indijobhunter keywords --generate`... | A command-line tool that is not a run. | none |
| **Tool** | outil | none | Reserved for its LangChain meaning: a function an LLM agent decides to call. The core is a workflow, not an agent: it has no tool, and sources are not tools. | tool |

Two distinctions matter:

- **Parameters and memory.** Parameters are what the user decides (profile, keywords). Memory is what the runs accumulated (offers seen, cursors). With the API both live in its database, but they have neither the same life cycle nor the same owner.
- **Data and modules.** Parameters are data: they can travel in a request. Modules are code running in the process: a request only carries their name and options, and the assembly builds them.

## Layers

```
Entry points         CLI · API (with the daily-run scheduler) · MCP server
        │
Assembly (runner)    builds the modules → checks the parameters → plugs in the storage
        │            → runs the core → returns the result and streams the progress
        ▼
Core (graph)         steps ── call ──────> source modules · model module
        │            read and write ─────> memory (store, per profile; ephemeral if absent)
        ▼
Result               returned to the caller ──> output modules (optional)

Origin of the parameters: files (CLI, MCP server) · the database (API)
Storage of memory: in RAM (CLI) · Postgres (API) · SQLite (MCP server)
Schema of the database: database/ (its migrations, which the API applies at its start)
```

Rules, checked by `tests/test_layers.py` on the imports of every module:

- **The core only knows interfaces.** It imports no source or output module, no storage backend, neither the assembly nor an entry point, nor an HTTP client or a database driver. It makes no network call of its own and reads no file but its own prompts, shipped in the package.
- **Modules know neither the core nor each other.** A source imports neither the graph, the analysis, the memory nor LangGraph; it uses the common format and the utilities.
- **Only entry points know entry points.**

Beside them, `runner.py` checks the parameters before the first step: the core receives valid objects and never fails halfway on a configuration error.

## Tests and checks

How to run each part locally is on its own page: the [CLI](cli.md), the [whole app](deployment.md#first-start) and [working on its code](api.md#working-on-the-code), the [database tests](database.md#the-test-database), the [interface](interface.md#run-it).

### Python tests

```bash
uv run pytest -m "not live"      # every test but the live ones; the database ones skip without their database
uv run pytest -m database        # against a throwaway Postgres (INDIJOBHUNTER_TEST_DATABASE_URL)
uv run pytest -m live            # real API keys, paid model calls
```

The markers are declared in `pyproject.toml`:

- **Unmarked** tests are offline: no key, no network, no database. Models and sites are faked, so they cost nothing and give the same result every time.
- **`database`** tests run against a throwaway Postgres named by `INDIJOBHUNTER_TEST_DATABASE_URL` ([database](database.md#the-test-database)), and skip without it; what they cover is listed there.
- **`live`** tests call real models through OpenRouter and skip without `OPENROUTER_API_KEY`. They are billed: run them only on purpose.

What the offline tests lean on:

- **Test doubles** in [`tests/fakes.py`](../tests/fakes.py): `ScriptedLLM`, an `LLMClient` that answers each step from a handler with no network call, and `realistic_llm(profile)`, whose answers depend on words of the offer title; `FakeSource`, a source that returns given items or raises; `FakeSink`, an output that records what it receives or fails. Beside them, `tests/conftest.py` gives every test the example profile (`profile`), `tests/graph_runs.py` builds and runs the graph on fakes for the tests that need a whole run, and `tests/linkedin_pdf.py` holds a synthetic LinkedIn PDF.
- **Mocked sites**: sources read synthetic fixtures (`tests/fixtures/`, no real offer, company or person) through `httpx.MockTransport`, and never sleep between requests.
- **No tracing**: `tests/conftest.py` turns LangSmith tracing off for the whole session, whatever `.env` says.

Some tests guard the project's own rules:

- **The source conformance kit** ([`tests/test_source_conformance.py`](../tests/test_source_conformance.py)) checks every registered source the same way: its name, logo and one-sentence description declared, every option a number with both bounds and its label and hint, its switch in the defaults of the settings (`config/defaults/settings.yaml`), built without network, offers in the common format with the `SourceFacts` fields its case declares, its own URLs recognised, details completed or left unchanged, every client it opens closed by `close()`, failures (a site down, unreachable or answering something else) turned into `SourceError` or into a partial result that holds the cursor. A registered source without a case fails ([sources](sources.md#add-a-source)).
- **The layers** (`tests/test_layers.py`) check the imports of every module against the rules of [layers](codebase.md#layers).
- **The documentation** (`tests/test_docs.py`): every zone of the [architecture diagram](architecture.excalidraw) has its section in the [guide](README.md) and its page in `docs/`, under the same name; the guide links every page, its contents link every section, and it stays under 12,500 words; every internal link and anchor of `docs/`, the README, `SECURITY.md`, `AGENTS.md`, `CLAUDE.md` and `.claude/` resolves, and so does every heading a file of the repository names in prose (`` `docs/api.md`, "Restarts" ``, in a comment, a docstring or a rule); every file `AGENTS.md` and `CLAUDE.md` name exists; every command quoted exists and every command of `EXPECTED_COMMANDS` is shown somewhere; the README names every node of the run graph in order, in a list rather than a diagram, lists every registered source with its logo, every image it shows exists, and it stays under 1,100 words, the sources' table aside; the [run graph](run-graph.md) page and the guide name every node too; and the diagram's image the README links, `architecture.svg`, draws the same elements, in the same order, as `architecture.excalidraw`.
- **The API's schema** (`tests/test_openapi_export.py`): the committed `web/src/api/openapi.json` is the one the API exports.
- **The sign-in on every route** (`tests/test_api_auth.py`): every route of the application but signing in and out refuses a request without a session.

### Database tests

The schema has its own tests, `tests/test_database_schema.py`: its constraints (the checks that keep rows valid), an index for every foreign key, a migration that applies once, and a database a newer version updated refused before anything applies. They run with the other `database` tests on a throwaway Postgres whose name ends with `_test`: the migrations are applied once, the tables emptied before each test ([database](database.md#the-test-database)):

```bash
INDIJOBHUNTER_TEST_DATABASE_URL=postgresql://app_test:test@127.0.0.1:55440/indijobhunter_test uv run pytest -m database -rs
docker rm -f -v indijobhunter-test-db   # once done: the container with its volume
```

The login `app_test` owns the database without being a superuser, as the app's does ([database](database.md#the-test-database) says how to create it).

### Interface tests

The tests in `web/` check what calls the API, not the design: the client (the API called at the interface's own address with the session's cookie, an API refusal turned into an `ApiError` with the problem of each field, a `401` bringing back the sign-in page), the text of each error, the sign-in page (the password sent, a wrong one, too many attempts, another failure), the menu's sign-out, and the queries and actions of the screens (the route, its parameters and its body). They run with Vitest in a browser-like document (jsdom), against a fake API that records every request and answers what the test decides (`web/src/test/fake-api.ts`), each test starting signed in (`web/src/test/setup.ts`).

```bash
cd web && npm test
```

### Before a commit and a push

The lockfile check, ruff, ruff format and mypy pass before every commit, whatever it changes, and the lint, typecheck and API types of `web/` when it changed (generated from the committed schema and left unchanged): a few seconds, so a commit per point stays cheap. Before every push, the same pass again with the offline tests, which take more than a minute (70 seconds on an 8-core laptop, 2026-12-01; some Python tests read files of `web/`, its API schema and nginx configuration among them), and the tests and build of `web/` when the branch changed it. A hook of the contributor's own agent can run them before each `git commit` and each `git push` and block it when one fails ([agents](agents.md#checked-on-every-change)):

```bash
# before a commit
uv lock --check
uv run ruff check . && uv run ruff format --check .
uv run mypy
cd web && npm run lint && npm run typecheck && npm run api:types && git diff --exit-code src/api/schema.d.ts
# before a push, also
uv run pytest -m "not live"
cd web && npm test && npm run build
```

### After changing the API

The interface's types come from the API's OpenAPI schema ([web interface](interface.md#the-api-client)). After changing a route or a model of the API, export the schema, then generate the types, and commit both:

```bash
uv run indijobhunter openapi
cd web && npm run api:types
```

A Python test fails when the committed schema is not the API's, and the interface's checks fail when the types were not generated from it.

### In CI

Every pull request and every push to `main` runs `.github/workflows/ci.yml` ([decision](decisions.md#checks-before-each-commit-and-push-and-in-ci)): the checks above, in a `test` and a `web` job, and, in jobs of their own, what they leave out. Run them locally before pushing when their part changed:

| When it changed | What runs |
|---|---|
| `src/` (whose SQL is tested only against Postgres) or a database test | `pytest -m database -rs` on a throwaway Postgres, with none skipped ([tests above](#database-tests)). |
| What goes into an image or how the app is started (`Dockerfile`, `.dockerignore`, `pyproject.toml`, `uv.lock`, a new package imported by `src/`; `web/Dockerfile`, `web/.dockerignore`, `web/nginx/**`, `web/package*.json`; `docker-compose.yml`) | `scripts/check-images.sh`, with no argument: builds the images and starts the whole compose file with throwaway values, under a project name and a port of its own, then checks that the database gives the app a login of its own, not a superuser, and the superuser no password; that the API runs as its unprivileged user (uid 10001), applied its migration and, through the interface's `/api/`, refuses a request without a session with its Content-Security-Policy and HSTS headers; that it turns healthy with an `HTTP_PROXY` that refuses every connection, so its health check goes around the proxy; that the database cuts a transaction left idle after five minutes; that the interface serves its strict headers, COOP among them; the API and the interface starting with every capability dropped; and that the session's cookie is Secure over HTTPS only. Everything goes at the end (`down -v --rmi local`). `tests/test_compose.py` checks the file offline with the other tests: only the interface published, the API's alias matching nginx, its database URL and login, the login script's mode spelled so a YAML 1.2 rewrite keeps it, the start order by health, the stop grace period above `PAUSE_WAIT_SECONDS`, the restart policies, every capability dropped and a read-only filesystem for the API and the interface, no privilege gained in the database's container, and the database password kept off psql's command line. Under Colima, a `credsStore: desktop` left in `~/.docker/config.json` by Docker Desktop makes `docker build` fail until it is removed (`./start.sh` says so before it builds). |
| An API route or model | The schema and the types regenerated ([after changing the API](#after-changing-the-api)). |

`main` takes a change only through a pull request, merged as one commit once the four jobs (`test`, `database`, `web`, `images`) pass and its branch holds the latest `main`, and refuses a force push and its own deletion: a ruleset of the repository's settings on GitHub, which binds the maintainer and the agents too. A deployment that follows `main` is redeployed at each merge: a run going there when the API restarts is paused, then taken up ([redeploying](deployment.md#redeploying)).

### Dependency updates

Dependabot ([`.github/dependabot.yml`](../.github/dependabot.yml)) opens its version-update pull requests once a month, into `main`, GitHub's default branch, for the Python dependencies (`uv`), the interface's (`npm`), the Docker images: those of both Dockerfiles and the compose file's Postgres, each pinned by its digest beside its tag, so a tag rebuilt upstream comes as a pull request too (the CI's Postgres follows a new digest by hand, and its uv a new tag of uv's image, `tests/test_compose.py` failing until they do), and the actions the workflows pin by commit (`github-actions`). The minor and patch updates of each ecosystem come grouped in one pull request (`python`, `web`, `images`, `database`); a major one comes alone. A release is proposed only once it is a week old (`cooldown`, version updates only). A few are held back, each with its reason in the file: TypeScript 7, a new major of Postgres (its data needs a dump and a restore), and a new Python in the API's image, which moves by hand with the whole project ([decisions](decisions.md#dependency-updates)). A fix for a published flaw comes at once, as Dependabot's security update, and the actions the workflows pin by commit are proposed with the rest ([security](security.md#supply-chain)).

## The project's site

One page presents the project to a visitor, served by GitHub Pages at https://indijobhunter.bvelabs.dev/: what the app is for, its features, a run's steps, how code and the models share the work, the sources, a day's cost, the architecture and how the project is built with agents, the security, with two calls to action, the repository on GitHub first and the [demo](deployment.md#a-demo-instance) beside it, then a card about its author ([decision](decisions.md#the-projects-site-on-github-pages)).

- **One static page**: `site/index.html` and `site/style.css`, without a script, in the interface's colours, its typeface served beside it (`site/fonts/`, with its licence), so its Content-Security-Policy admits only its own files. Light or dark follows the visitor's system. Its links to GitHub and the demo open in a new tab (`rel="noopener"`, without `noreferrer`, so GitHub still counts the site among the repository's referrers). The features' and the security's cards take as many columns as fit, three at most, none narrower than 296px where the window allows, so each card's text holds in three lines at every width from 320px; the four cards of how the project is built take four columns, two below 1100px and one below 560px, for the same reason.
- **Its images live once in the repository**: `scripts/build-site.sh <folder>` copies `site/` into a new folder with the logo, its dark version, the README's animation, the social preview and the sources' logos, each taken from where the README takes it.
- **Published by `.github/workflows/pages.yml`**: at each push to `main` that changes the site, the script or an image it copies, or by hand from the Actions tab, it builds into `_site` and deploys that folder. The repository's owner turns Pages on once, in the repository's settings (Pages, its source GitHub Actions), and names the site's domain there; the domain's DNS holds a CNAME record pointing to `bptmn.github.io`, and the repository no `CNAME` file, which a deployment by Actions ignores. The page's `og:image` must be an absolute address, so it names that domain. No image of the app is built from these files: a change to the site restarts nothing.
- **Its text follows the README's rules** (`.claude/rules/docs.md`): every figure backed by its page in `docs/` and linked to it, no count that grows with the project, the project presented rather than its author (who has one card, after the closing call to action, with only the contacts they chose), and synthetic offers only. The block on how the project is built, under the stack, names only what the repository holds: its written rules (`AGENTS.md`), its CI, its tests and the [benchmark](models-and-costs.md#model-benchmark) of its offer steps' models; the tests' number is a floor ("Over 2,000", 2,012 collected on 2026-12-11), true as they grow, raised by hand if ever, here and in the README's author section. `tests/test_docs.py` checks that it names the run graph's steps in order and every source with its logo, that the author's card follows the closing call to action with outlined buttons only and that no email address shows, that the built folder holds every file the page and its style name, and that its links to the repository's pages and their headings resolve.
- **A preview**: `rm -rf _site && scripts/build-site.sh _site`, then `python3 -m http.server 4000 --bind 127.0.0.1 --directory _site` and http://127.0.0.1:4000 in a browser (Git ignores `_site/`); the `site` configuration of `.claude/launch.json` does both.
