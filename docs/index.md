# Index

The agents' map of the project: what each page of the documentation is for, how the project is built, and where each folder lives. An agent reads this page first, then opens only the pages its task needs; a person starts from the [guide](README.md), which explains each part and links its page. The words used everywhere are those of the [glossary](codebase.md#glossary).

## The documentation

The three levels use the same names: the [architecture diagram](architecture.excalidraw) for the view at a glance, the [guide](README.md), written for a person, to understand each part without its full reference, and one page per part below for the full reference, exhaustive on purpose so that an agent finds every detail.

| Page | What it is for | Open it to |
|---|---|---|
| [README.md](README.md) | The guide, the page a person reads, which GitHub shows when the folder is opened: the whole project, one section per part explained well enough to be understood alone, with the choices that shape it. | Get the big picture, or the summary of a part before its page. |
| [architecture.excalidraw](architecture.excalidraw) | The diagram: one zone per part, each linked to its section of the guide. [architecture.svg](architecture.svg) is its export, linked from the README and shown in the guide. | Change a zone or a flow (then follow the diagram's editing rules, and export it again). |
| [cli.md](cli.md) | The commands: `run`, `validate`, `keywords`, the benchmark's (the developers' tools, on files), `api`, `openapi`. | Run or change a command. |
| [mcp-server.md](mcp-server.md) | The MCP server: running the search from an AI client on the user's machine, its tools, the setup, the judgements' queue, the workers, the report and the data folder. | Change the MCP server, its tools, the plugin or its report. |
| [api.md](api.md) | The FastAPI routes, sign-in, working on the code with the API and the interface from the checkout, the limits, the runs and their restarts, the daily run and the background tasks. | Add or change a route, a limit, the scheduler; run the API and the interface from the checkout. |
| [interface.md](interface.md) | The web interface: pages, design rules, texts, how to run it. | Change a screen, a text, the look. |
| [parameters.md](parameters.md) | Profile, keywords and settings: formats, the settings' defaults and what is stored over them, validation, where they come from. | Add or change a parameter or a setting. |
| [run-graph.md](run-graph.md) | The run: the assembly, each node, the filters, the summary of the user's triage, deduplication, relevance, extraction, score. | Change a step of the run or its rules. |
| [sources.md](sources.md) | The source contract and each site: how it is read, its parameters as measured. | Fix or add a source. |
| [models-and-costs.md](models-and-costs.md) | The LLM client, models per step, prompts, costs, traces in LangSmith, the labelled test, the model benchmark. | Change a model, a prompt, tracing, or measure a cost. |
| [memory.md](memory.md) | What runs remember (seen offers and the profile that excluded each excluded one, cursors, what each source read its window with, the last triage summary) and where it is stored. | Change what a run remembers or its storage. |
| [outputs.md](outputs.md) | The output modules and the output contract (`QualifiedOffer`). | Add or change an output. |
| [database.md](database.md) | The API's Postgres: schemas and tables, access, the migrations the API applies at its start, the test database, deleting offers or everything. | Write a migration or a query, run the database tests. |
| [deployment.md](deployment.md) | The whole app from one compose file, on a laptop or a server: what it runs, the variables, first start, updates, backups, logs, a reverse proxy with HTTPS. | Run the app, deploy it, or change how it starts. |
| [codebase.md](codebase.md) | The glossary, the layers and their import rules, the tests and the checks before a commit or a push and in CI, the project's site. | Name a concept, place a module, run the checks, change the site. |
| [security.md](security.md) | What is protected, against what, and each measure in place. | Touch sign-in, data access, the limits, web headers, offer text. |
| [privacy.md](privacy.md) | What stays local and what goes to the models, the sources and LangSmith. | Send new data out of the machine. |
| [decisions.md](decisions.md) | Each lasting choice, dated, with its reason. | Know why something is so, or record a new choice. |
| [agents.md](agents.md) | How the project is built with AI agents: the rules any agent follows, the checks, the review, and a contributor's own setup kept out of the repository. | Work on the project with an agent, or change its rules. |

Outside `docs/`:

- `README.md`: the project for a visitor: what it is for, why use it, how a run works, its architecture and stack, how to run it, its security. `SECURITY.md`: how to report a vulnerability. `CONTRIBUTING.md`: what an issue and a pull request need, with an agent or without.
- `AGENTS.md`: how an agent works on the repository: the commands, the architecture rules, the conventions, Git. `CLAUDE.md` imports it for Claude Code. `.claude/`: the rules of each part and the `add-source` skill, which every agent follows ([built with agents](agents.md)).
- `settings.example.yaml` and `profiles/example*.yaml`: the CLI's parameters, commented, to copy by hand (the settings' file holds only what differs from the defaults of the code).
- `.env.example`: the variables of `.env` a user sets, the secrets and personal values that the whole app (and the CLI) read, a line of comment each; every variable: [the variables](deployment.md#the-variables).
- `docker-compose.yml`: the whole app (Postgres, the API, the interface), the same on a laptop and on a server ([deployment](deployment.md)).
- `start.sh`: the whole app in one command: Docker checked, `.env` prepared with its passwords generated, the app started and opened in the browser ([first start](deployment.md#first-start)).
- `stop.sh`: the whole app stopped, everything kept, until `./start.sh` ([stopping](deployment.md#stopping-and-changing-a-password)).
- `site/`: the project's site, one static page for a visitor that GitHub Pages serves, outside the app ([the site](codebase.md#the-projects-site)).

## The architecture in brief

- **Entry points** (the CLI, the API, the MCP server) call the **assembly** (`runner.py`), which builds the modules, checks the parameters, plugs in storage and runs the **core**.
- **The core** is the run graph and what its nodes call: sources, analysis steps, the LLM client, memory, outputs. It knows only interfaces, never the CLI, the API or the database ([layers](codebase.md#layers), checked by `tests/test_layers.py`).
- **Modules are plugged in by configuration**, behind a registry or an interface: sources, outputs, memory backends, parameter stores, a model per step.
- **The interface talks only to the API**; the API alone reaches the database (Postgres), as its owner, and applies its migrations at its start.
- **A run** goes `summarize_triage` → `plan_collection` → `collect_offers` → `pre_filter_offers` → `rate_relevance` → `fetch_offer_details` → `qualify_offer` → `emit_and_commit` ([run graph](run-graph.md)).

## Layout

```
src/indijobhunter/
  config/     parameter formats (profile, keywords file, settings): Pydantic models, YAML
              loading, field-level errors; parameter_store.py: where parameters come from (files),
              postgres_parameter_store.py (the database); defaults/: the settings' defaults
              (settings.yaml); own_profile.py: the defaults a new profile is built on;
              onboarding.py: the onboarding's steps, kept with the profile
  domain/     common format (RawItem, OfferCandidate, SourceFacts), results, output events,
              triage.py (the user's recent decisions as a run reads them), places.py (country
              and region codes), cities.py (the home area's cities and an offer's place, read in
              cities.tsv.gz, GeoNames' cities of 15,000 people or more), money.py (amounts in
              euros, dollars and pounds brought to euros),
              text.py (case- and accent-insensitive matching, shared by analysis and sources)
  sources/    one standalone module per site, base.py (contract and registry), http.py (shared
              polite client), html.py (HTML to Markdown), amounts.py and values.py (values read
              from a site's answer), logos/ (each site's icon)
  analysis/   per-offer steps (pipeline.py chains them): the filters (one module each),
              relevance, extraction, score (scoring.py over criteria.py); the summary of the
              triage at a run's start (triage_summary.py); the steps outside a run: keyword
              generation (search_keywords.py), the LinkedIn import (profile_import.py), the
              application draft (application_draft.py) and the tailored CV's content
              (cv_tailoring.py);
              prompts/ are the Markdown prompts, which prompting.py loads as ChatPromptTemplates
  llm/        RoutedLLMClient (model per step, retry, fallback), cost accounting and
              OpenRouter's list of models (openrouter_catalog.py); delegated.py: the MCP
              server's client, each call a judgement its AI client answers
  graph/      LangGraph run graph: state.py, nodes.py, build.py, progress.py (what the steps that
              read the sites tell of each source while they go)
  sinks/      outputs (json_files, console, postgres_results)
  reporting/  inbox.py: the results read back from the database; cv_document.py and cv.typ:
              the tailored CV drawn as a PDF or an image of its page (Typst), fitted to one page
  api/        FastAPI app for the web interface, every route signed in but on a demo: app.py
              (create_app) and services.py (what it is given), routes/ (thin routes over the
              core, session.py among them: signing in and out, step_models.py: OpenRouter's list,
              tailored_cv.py: the CV of an offer; a
              body serving one route module sits beside its routes) and models.py (error
              bodies and shared responses),
              auth.py (the app's password and its session), run_manager.py (the
              runs, one at a time), run_recovery.py (the runs a restart cut short)
              and run_log.py, the background tasks over periodic_check.py (scheduler.py: the
              daily run, health_report.py: the morning report, offer_retention.py), limits.py
              (requests, sign-in attempts and body sizes), same_origin.py (writes from the
              interface's own page only), data_reset.py (starting again from zero), offer_deletion.py (deleting
              offers with what memory knows of them), trace_links.py, demo.py (a demo instance:
              its hourly reset) and demo_data.py (its synthetic data)
  evals/      model benchmark only (sample from the sources, comparison with a reference model;
              no labelled dataset, no LangSmith experiment)
  dedup.py    exact keys and similar-title matching
  memory.py   the memory facade (core); memory_backends.py: the API's memory in Postgres, the MCP server's in SQLite (the CLI's is in RAM)
  database/   the schema: migrations/ (numbered SQL files, never edited once a deployed branch holds
              them) and __init__.py (apply_migrations, run by the API at its start)
  runner.py   the assembly: builds modules, checks parameters, plugs storage, runs the core
  cli/        Typer commands, the developers' tools over parameter files and the API's start;
              run_progress.py: a run's steps; stopping.py: Ctrl+C stops a run at its next step
  mcp_server/ the MCP server for an AI client (`indijobhunter mcp`): server.py (its tools),
              setup.py (the questions and the data folder), search.py (a search in a thread),
              report.py (the report laid out by code)
tests/       offline and database tests, conftest.py (the shared profile), fakes.py (test
             doubles), graph_runs.py (a whole run on fakes), sign_in.py, linkedin_pdf.py and
             svg_bounds.py (helpers), fixtures/ (synthetic), the source conformance kit
             (codebase.md)
evals/       benchmark-models.yaml (the benchmark's models); data/real/ (ignored by Git)
plugins/     indijobhunter/: the Claude Code plugin (the MCP server, its judging agents, the
             daily-search skill), listed by .claude-plugin/marketplace.json
profiles/    example profiles and keywords only (real ones are never committed)
web/         the web interface (React, Vite, shadcn/ui): src/pages/ one folder per page with its
             own pieces, src/components/ what several pages share (ui/ are shadcn files
             adjusted to the design, each local edit marked `IndiJobHunter:`),
             src/messages.ts holds every visible text,
             src/index.css the design tokens; Dockerfile and nginx/ serve it with its
             Content-Security-Policy (no inline script), and the API behind its address
             under /api/
docker-compose.yml   the whole app: db (Postgres, with its first-start script: the app's own
             login), api, web (the interface, the one published port)
start.sh     the whole app in one command: .env prepared, the compose file started, the browser
             opened
stop.sh      the whole app stopped, everything kept, until ./start.sh
Dockerfile   the API's image, at the repository root (.dockerignore beside it)
.github/     workflows/ci.yml, the checks of every pull request (Python, the database, the
             interface, the images); workflows/pages.yml, the site's publication on GitHub
             Pages; Dependabot's monthly updates (dependabot.yml); the forms of an issue
             (ISSUE_TEMPLATE/) and of a pull request (pull_request_template.md)
scripts/     backup-database.sh: a server's daily dump of the database, from its crontab;
             check-images.sh: builds the images and starts the whole compose file with throwaway
             values, then checks the database's logins, the API, /api/, the headers and the cookie;
             build_city_table.py: the city table from GeoNames' files (domain/cities.tsv.gz);
             build-site.sh: the site's folder, site/ with the images it shows
site/        the project's site: index.html, style.css, fonts/ (its typeface and licence)
.mcp.json    the LangChain documentation servers for the agents' sessions
docs/        this documentation (README.md, the guide; index.md, this map); screenshots/demo.gif, the README's animation; logo-dark.svg, the
             README's logo on GitHub's dark theme; social-preview.png, the
             repository's preview image to upload on GitHub
.claude/     the agents' rules: rules/ (each loaded with the files of its part, by its paths:
             header), skills/add-source/, launch.json (the interface's development server and
             the site's preview)
```
