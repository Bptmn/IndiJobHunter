# The guide to IndiJobHunter

**Start here: this page is the one to read.** It explains what the project does and how it is built, then each part in a section of its own, readable alone, with the names you will meet in the code.

> [!NOTE]
> **The other pages of `docs/` are exhaustive on purpose.** They hold every mechanism, setting, measurement and reason, because the AI agents that work on the project do better with the many details a classic developer documentation would leave out. You do not need to read them: each section below ends with a link to its page, for when you want the details. [index.md](index.md) is the agents' map of them.

Each part of the [architecture diagram](architecture.svg) has a section here under the same name, and a page in `docs/`; the diagram's zones link to their sections.

## Contents

**The whole project**

- [What it does](#what-it-does), and [a run in numbers](#a-run-in-numbers)
- [A user's journey](#a-users-journey)
- [The architecture in brief](#the-architecture-in-brief), and [how the parts talk during a run](#how-the-parts-talk-during-a-run)
- [The choices that shape it](#the-choices-that-shape-it)
- [The life of a run](#the-life-of-a-run): [where an offer can stop](#where-an-offer-can-stop), [inside the graph](#inside-the-graph)
- [An offer, step by step](#an-offer-step-by-step)
- [Where to start reading the code](#where-to-start-reading-the-code)

**The parts**, as on the diagram

- Entry points and screens: [CLI](#cli) · [API](#api) · [MCP server](#mcp-server) · [Interface](#interface)
- The run: [Parameters](#parameters) · [Run graph](#run-graph) · [Sources](#sources) · [Models and costs](#models-and-costs) · [Memory](#memory) · [Outputs](#outputs)
- Storage and running it: [Database](#database) · [Deployment](#deployment)

**Around the code**

- [Index](#index) · [Codebase](#codebase) · [Security](#security) · [Privacy](#privacy) · [Decisions](#decisions) · [Agents](#agents)

## What it does

Finding freelance missions means checking several boards every day, reading each offer and discarding most of them: on site when you want remote, a permanent job when you want a mission, a trade that is not yours. IndiJobHunter does that pass once a day, for one profile:

- it **collects** the offers published since its last run on every site it reads (LinkedIn, Free-Work, Collective.work, Codeur.com, freelancermap, Himalayas, Welcome to the Jungle, Upwork);
- it **removes** the offers it has already seen, and the same mission listed twice;
- it **excludes in code** what the profile rules out on what the sites state: a title word, a language, a work mode, a place too far from home, a country, a contract, a duration, a rate or a budget;
- a light model **rates** whether each remaining offer is the kind of work the user looks for, and drops the off-topic ones;
- it reads the **full page** of a relevant offer listed as a summary, a model **extracts** its facts, the same filters apply to them, and another model **scores** it out of 100, criterion by criterion, each with its reason;
- it **emits** the qualified offers, best first: to the console and JSON files from the command line, to the database and the web interface in the app;
- in the app, it **learns from the user's triage**: what they kept and dismissed lately is summed up at the next run's start, a hint the score reads ([how](#run-graph)).

The same core serves two uses:

- **The CLI** runs it on files, with no database, for the developers and the agents who work on the project.
- **The app**, which one compose file starts on a laptop or a server, runs it from an API over Postgres, for the user of a web interface. Whoever installs it is its one user, with every right.

Nothing about the user is hard-coded: who they are, what they look for and the rules that set an offer aside live in a profile. The repository holds only synthetic data.

### A run in numbers

Orders of magnitude from the author's instance in November 2026, each kept with its conditions on the page linked, where a new measurement lands first:

- **Volume.** A day's run collects 300 to 600 items over about the last 24 hours, 480 on average, some 200 of which reach the models, and qualifies 10 to 35 of them (2026-11-17 to 28, [costs](models-and-costs.md#costs)). About nine new offers in ten are excluded, most by the free code filters or the light relevance step ([stored offers](decisions.md#only-qualified-offers-are-stored)); LinkedIn supplies most offers ([which sites](decisions.md#which-sites-and-how-they-are-read)).
- **Cost.** $0.05 to $0.09 of model calls for such a run, $0.07 on average (2026-11-17 to 28): about $0.0004 for each new offer the code filters let through, 40 % for relevance, 45 % for the score and 15 % for the extraction. The triage summary is one call a run at most, about $0.002.
- **A first run.** With the caps of a run (10 keywords, 5 places, a week read back), what the sites publish keeps it around a dollar, under $8 if every offer passed every filter ([costs](models-and-costs.md#costs)).
- **Duration.** 5 to 15 minutes ([how long](models-and-costs.md#costs)), spent waiting on the sites more than on the models:
  - the sources are read in parallel, so a collection lasts about its slowest source: 31 seconds for Collective.work's searches on 2026-11-26 ([collection time](sources.md#collection-time-measured));
  - LinkedIn's detail pages, read one at a time, are the longest stretch: 131 pages took 8 minutes 37 seconds on 2026-11-23 ([its own way](decisions.md#each-offer-goes-its-own-way)).
- **The database** holds a few hundred offers, which the inbox reads whole at each request ([the inbox's filters](decisions.md#the-inboxs-filters-counted-by-the-api)).

## A user's journey

The app, from the first sign-in to the daily routine.

1. **Signing in.** Without a session, the app shows its sign-in page (`web/src/pages/sign-in-page.tsx`). It asks for the app's password, `INDIJOBHUNTER_APP_PASSWORD` in `.env`, which `./start.sh` generates, and opens a session of 30 days, kept in a cookie ([how](#api)).

2. **The onboarding.** Without a profile (`GET /profile` answers `404`), `ProfileGate` sends the user to `/onboarding`, which builds their profile in four steps:
   - the LinkedIn PDF export, read by one model call that fills the identity and guesses the missions the person would want and avoid (or the same fields filled by hand);
   - the search criteria;
   - the keywords, which the AI proposes in the background as soon as the profile says what the user looks for;
   - the sources.

   `POST /onboarding/own-profile` saves it; going back and forth keeps what was typed, and the API keeps the step the user is on (`GET`, `PUT /onboarding`), so a reload or another page brings them back to it until the onboarding ends. A fifth step chooses how far back the first run reads, the last day to a week, beside a note that each day adds to its cost, and offers the daily run and its time.

3. **The first run.** That step, or "Run now" later, starts a run in the API's process (`POST /runs`, with the days chosen for the first). The banner polls `GET /last-run` every two seconds: the step running now and, under "See live details", the run's funnel, what each step kept or set aside, with each source's share. Each qualified offer reaches the inbox as soon as its way ends; "Stop the run" ends it at its next step, the offers shown staying.

4. **Sorting the inbox.** The Offers page (`GET /offers`) lists the qualified offers above the user's lowest score, set from a button beside the filters on the To review tab, best first, 50 at a time, with a "New" mark, eight filters whose choices show how many offers each would leave, and a search by keywords that the list follows at each key. An offer shows its facts, its text, the sites that list it and its score per criterion with the reasons. The user sets its status (`PUT /offers/{offer_id}/tracking`): interested, applied, or dismissed with a reason in one click and an optional note. To apply, they can ask the AI for a draft of their message to the client, from their profile against the offer, kept with it for them to change and copy. Some days after a run found it (15 by default and at most), an offer moves to the Archived tab, except an application, which the user archives by hand.

5. **The next run learns.** It starts by summing up the user's decisions of the last two weeks (`summarize_triage`, [how](#run-graph)), a hint the score reads; the funnel shows what was learned as its first step, live and in History.

6. **Tuning.** Profile, Search criteria, Keywords, Sources and Settings each save themselves through the API, which validates them with the core's own models ([parameters](#parameters)). A change applies from the next run, which judges again the offers of the last day that a former profile excluded.

7. **Every day.** The daily run starts off, as a run spends the user's model credit; once switched on, it starts at the time the user set (07:00 by default), in their time zone. At 09:00 the API emails the user that it is up, when the deployment gives a Resend key. Offers leave the database 30 days after their publication unless the user applied to them.

## The architecture in brief

[![The architecture diagram: the run graph in the middle, the modules it calls, the entry points, the deployment and the external services around it](architecture.svg)](architecture.svg)

The layers, from the entry points down to the modules:

```
Entry points       CLI (developers)             API (the app, with the daily-run scheduler)
                     │ parameters: files           │ parameters: Postgres
                     ▼                             ▼
Assembly           runner.py: builds the modules the settings name, checks the parameters,
                   plugs in the storage of memory, runs the core, streams its progress
                     ▼
Core               the run graph (LangGraph): eight steps, from the triage summary to results
                     │ calls                        │ reads and writes
                     ▼                              ▼
Modules            sources · LLM client · outputs   memory (a LangGraph store)
```

- **Entry points** (`cli/`, `api/`) only call the assembly; they hold no business logic.
- **The assembly** (`runner.py`) is the one place that knows both the configuration and the core: it turns settings into objects, refuses a bad parameter before the first step, and returns the run's result.
- **The core** (`graph/`, `analysis/`, `domain/`, `dedup.py`, `memory.py`) knows only interfaces: never a source, an output, a storage backend, the API or the database. `tests/test_layers.py` checks it on every import.
- **Modules** are plugged in by configuration, each behind a contract and a registry: a source per site, a model per LLM step, the outputs, memory's backends, and where the parameters come from (`ParameterStore`: files or the database).

**Three places a run writes to**, with three lives:

- **Memory** (a LangGraph store, behind `memory.py`): every offer the runs saw, excluded ones included, with its deduplication keys, and each source's cursor, so the next run reads only what is new. Kept from run to run in the app, an offer forgotten 30 days after it was last seen; a CLI run's lasts the run ([memory](#memory)).
- **The results**: with the API, `app.offers` holds the qualified offers, one row each with the user's decision, and `app.runs` each run with its summary; with the CLI, a folder of JSON files per run ([outputs](#outputs)).
- **The checkpoints** (LangGraph's `PostgresSaver`, the API's runs only): a run's state while it goes, so a restart takes it up where it was; deleted when it ends ([run graph](#run-graph)).

Memory is what the runs learned, the results what the user sees and decides on, and the checkpoints only bridge a restart.

**A request's path.** The browser reaches the interface's nginx, the one published port (`127.0.0.1:8080` by default), which serves the built interface and sends `/api/` to the API (`indijobhunter api`, port 8000 on the compose network, alias `indijobhunter-api`). Only the API reaches Postgres (schemas `app` and `langgraph`) and, outward, the sites, OpenRouter, LangSmith and Resend ([deployment](#deployment)).

**Inside the API's process**, each run goes in a thread of its own, one at a time, and the background tasks run beside the routes ([API](#api)).

### How the parts talk during a run

A run started from the interface, step by step, with the code each step lives in:

1. **The click.** `useStartRun` (`web/src/lib/queries.ts`) sends `POST /runs`, the browser adding the session's cookie.
2. **The route.** `start_run` (`api/routes/runs.py`) checks the session, then `PostgresParameterStore.load_run_parameters` reads the profile, the keywords, the settings (laid over the defaults of the code) and the recent triage, and validates them into `RunParameters`; a refusal answers the click at once. The run goes to `RunManager.start_run` (`api/run_manager.py`) with the output that writes to the database (`PostgresResultsSink`), and the answer, `202`, carries its id.
3. **The run manager** runs each run in its own thread, one at a time, a second one refused while the first goes. Its `RunRecord` keeps the run's state, its steps and their counts.
4. **The assembly.** `run_watch_pass_with_parameters` (`runner.py`) builds the LLM client (`RoutedLLMClient`), the sources (`build_sources`) and the outputs. It takes the profile's advisory lock, opens memory and the run's checkpoints in the database (`memory_backends.py`) and the run's LangSmith trace, then streams the graph with the parameters and modules as its context (`RunContext`).
5. **The graph** runs its eight steps ([the life of a run](#the-life-of-a-run)): the sources are called through their contract, every LLM call goes through `LLMClient.invoke_structured`, memory is read by the non-parallel nodes, and `emit_and_commit` sends the events to the outputs, then commits memory.
6. **The progress.** Each branch that starts or ends becomes a `StageProgress`, and each source's share a `SourceProgress`, added to the run's record and logged (`api/run_log.py`). The banner polls `GET /last-run`, served from that record, then from the stored row once the process forgot the run.
7. **The results.** `PostgresResultsSink` writes each qualified offer to `app.offers` as soon as its way ends (`emit_offer`). At the end, it writes the run, its summary and its offers' average score to `app.runs`, and every offer again with the sources merged into it, without touching the user's decision.
8. **The inbox.** Each time the run qualifies an offer, and once it ends, the interface reads `GET /offers` again: `PostgresInbox` (`reporting/inbox.py`) reads the offers, merges each one's facts, filters and counts them for the screen.

A CLI run loads its parameters with `FileParameterStore`, then takes the same path from step 4, with the outputs of its settings, and prints its progress in the terminal (`cli/run_progress.py`).

## The choices that shape it

Each is kept with its reasons, and the alternatives set aside, in [decisions](decisions.md):

1. **A LangGraph workflow, not an agent**: a fixed sequence of stages with a known cost each, using LangGraph's store, `Send` and runtime context rather than home-made equivalents ([workflow](decisions.md#a-langgraph-workflow-not-an-agent)).
2. **Code decides, models read**: every exclusion on the profile's rules is code; the models extract facts and rate criteria, and the weighted score is computed in code ([exclusions in code](decisions.md#eliminatory-decisions-are-code)).
3. **Modules plugged in by configuration**, so the core runs alone on files or inside the API on a user's data ([modules](decisions.md#modules-plugged-in-by-configuration)).
4. **User parameters are not graph steps**: profile, keywords and settings reach the run as context; keywords are proposed on demand, never by a run ([keywords out of the graph](decisions.md#one-node-per-run-stage-keywords-out-of-the-graph)).
5. **The interface talks only to the API**, served behind its address, and the database stays behind the API ([the API in between](decisions.md#the-interface-talks-only-to-the-api)).
6. **One way to score for everyone**: fixed criteria, made personal by what the user writes they look for, and the recent triage as a hint ([scoring](decisions.md#one-way-to-score-for-everyone), [triage](decisions.md#the-recent-triage-is-a-hint-to-the-score)).
7. **Models through OpenRouter, chosen by a benchmark** against a strong reference model, not by taste ([models](decisions.md#models-through-openrouter-chosen-by-a-benchmark)).
8. **One user, the person who installs it**, with every right, behind one password of the app ([one user](decisions.md#one-user-one-compose-file), [the password](decisions.md#one-password-of-the-app-a-session-in-a-cookie)).
9. **LangSmith holds real runs only**, one trace per run ([traces](decisions.md#runs-only-in-langsmith)), and no quality figure is published ([no quality figure](decisions.md#no-quality-figure-published-a-labelled-test-kept-internal)).

## The life of a run

| Step | What happens | Zones it calls |
|---|---|---|
| `summarize_triage` | A model sums up the offers the user kept or dismissed in the last two weeks, a hint for scoring; reused from memory while the triage is the same; none in a CLI run. | [Models and costs](#models-and-costs), [Memory](#memory) |
| `plan_collection` | Reads in memory where each source picks up: its cursor, or 24 hours back on a first run, or after a change of the profile or the keywords. | [Memory](#memory) |
| `collect_offers` | Searches every site at once, one branch per source; a source that fails becomes an event, and the others carry on. | [Sources](#sources) |
| `pre_filter_offers` | Skips the offers already seen, merges duplicates, and excludes in code what the profile rules out on what the sites state. | [Memory](#memory), [Parameters](#parameters) |
| `analyse_offer` | Sends each new offer its own way through the three steps below, one branch per offer, without waiting for the others; a qualified offer reaches the inbox at once. | [Outputs](#outputs) |
| `rate_relevance` | A light model rates the offer as listed, 0 to 10; below the threshold, it is excluded. | [Models and costs](#models-and-costs) |
| `fetch_offer_details` | Reads the detail page of a relevant offer listed with only a summary, or the facts a site states only there (Upwork's location, a closed job), one page at a time per site. | [Sources](#sources) |
| `qualify_offer` | Checks the language and the budget on the full text, rates again an offer rated on a summary, extracts the facts, applies the filters to them, counts a fixed price's days of work, scores. | [Models and costs](#models-and-costs) |
| `emit_and_commit` | Builds the result and the run's summary, sends the events to the outputs, then commits memory (unless it is a dry run). | [Outputs](#outputs), [Memory](#memory) |

The [CLI](#cli) or the [API](#api) starts a run, the [run graph](#run-graph) runs it, and [an offer, step by step](#an-offer-step-by-step) follows one offer through it with the shape of its data.

### Where an offer can stop

Every exclusion records its stage (`excluded_at`), so the run's funnel can say what stopped where:

- **At the pre-filter, free**: already seen (not counted as new), merged into another offer, or excluded on what its source states:
  - a title word, or its text's language;
  - a refused work mode, a hybrid or on-site offer outside the home area, or one not said remote outside the countries searched;
  - a refused contract or duration, a daily rate under the minimum, or a fixed price under the minimum budget for an offer listed in full.
- **At the relevance filter**: rated under the settings' threshold; an offer listed as a summary is rated on its card, then again on its full text once its page is read.
- **At qualification**: an Upwork job private or filled, the language or the budget read on the full page, or a place its source names once its details are read (where an Upwork client wants its freelancers), then what the extraction read: a refused work mode or place, a remote offer reserved to residents of other countries, a refused contract or duration, a rate under the minimum (a monthly pay's over 20 working days included), a budget only the text states under the minimum, a time zone the user cannot work in; then a fixed price that pays under the minimum daily rate over the fewest days a model counts in its work ([the fixed-price filter](parameters.md#the-fixed-price-filter)).
- **At the score**: under 50 (`MIN_SCORE_KEPT`), an offer is never stored nor shown, but it is remembered as seen, so it is never scored again.
- **Kept with a badge**: an offer that leaves its work mode, contract or duration unstated is kept and says so (`unconfirmed_requirements`), and the inbox filters on "not stated"; a mission that states no duration and is no fixed-price project is listed with the long ones, still kept with its badge ([why](decisions.md#a-mission-that-states-no-duration)). An offer whose model step failed is emitted as an error and retried by the next run.

### Inside the graph

- **The state** (`RunState`, `graph/state.py`) is what the steps pass to each other, grouped by the node that writes it. A field parallel branches write has a reducer (`operator.add` for lists, `merge_dicts` for the cursors and the collection costs), so their writes add up.
- **The branches** are started by `Send`: `send_to_sources` and `send_offers_to_analyse` return one `Send` per source or offer, with its own payload (`CollectPayload`, `OfferPayload`). The next node is the barrier: it runs once, after every branch, and sorts what they wrote.
- **An offer's branch**, `analyse_offer`, is a graph of its own (`build_offer_graph`, its state `OfferState`), whose steps follow one another for that offer alone. A site's pages wait for its lock (`RunContext.page_locks`), and at most 32 branches go at once.
- **The context** (`RunContext`) carries what never changes during the run: the profile and settings, the keywords, the modules, the run's options and the user's recent triage. A node reads it through `runtime.context`, memory through `runtime.store`.
- **The stream**: the assembly streams the graph in LangGraph's typed format (`version="v2"`, modes `tasks`, `updates` and `custom`, with `subgraphs`), so each branch is reported as it starts and ends, each source's share comes on the `custom` stream, and each offer whose way ended goes to the outputs at once.
- **The stop**: every node and branch first calls `RunContext.raise_if_stopped_or_paused`. A stop from another thread (the API's, or Ctrl+C in the CLI) ends the run with `RunStoppedError` before anything is committed; a pause, with `RunPausedError`, keeps its checkpoints.

## An offer, step by step

The steps pass each offer on as Pydantic models of `domain/`, the common format every part shares; `domain/` has no zone of its own, as it is the vocabulary of all of them. One offer, from a site's answer to the inbox:

| Stage | Shape | What it holds | Defined in |
|---|---|---|---|
| Collected | `RawItem` | the source and the site's id (`native_id`), the address, `published_at`, the title, the text as Markdown, `facts`, whether it is listed in full (`has_full_details`), the keywords that found it, `found_signed_in` | `domain/items.py` |
| The site's values | `SourceFacts` | company, locality and country code, work mode (`remote_policy`), contract types, currency, rate or budget, skills, language, duration bucket and its words, and `extra` labels (a key ending in `_label` is the poster's free label, which the text overrides) | `domain/items.py` |
| Deduplicated | `OfferCandidate` | the same fields, identified as `{source}:{native_id}` (`candidate_id`); a copy of a known offer becomes an `OfferMergedEvent` instead | `domain/items.py`, `dedup.py` |
| Rated | `RelevanceVerdict`, in an `OfferInProgress` | the rating 0 to 10, its reason, `passed`, and whether it read the full text (`read_full_text`) | `domain/results.py` |
| Extracted | `ExtractedOffer` | client, budget (as written, and as numbers when the source states none), duration (taken as long when none is stated, but for a fixed price), the days a week and their workload, language, location, rate with its currency (daily, hourly or monthly), stack, contract types, `WorkMode` (mode, country, the regions a remote offer is limited to, the place of work, with the words quoted) and `TimeZoneRequirement`; the source's facts are laid over it | `domain/items.py` |
| Filtered | `WorkModeVerdict` | `kept`, `uncertain` or `excluded`, its reasons and what is missing | `domain/results.py` |
| Counted, a fixed price only | `EffortEstimate` | what the model counted in the work, then the fewest and the most days it takes, which code divides the price by | `domain/results.py`, `analysis/effort.py` |
| Scored | `ScoreResult` | each criterion's rating 0 to 10 with its weight and explanation (work fit 4, skills 2, role and level 2, clarity 1), the 0-100 score weighed in code | `domain/results.py`, `analysis/criteria.py` |
| Emitted | `QualifiedOffer` (`schema_version` 1.0) | `offer_id` (16 hex characters drawn from its strongest key), `run_id`, every source and its address, the candidate, `status`, `excluded_at`, each step's verdict, `unconfirmed_requirements`, costs | `domain/output.py` |
| Stored | a row of `app.offers` | the latest `QualifiedOffer` as JSON, `score` and `published_at` for the order, the first and last run, and the user's decision: `tracking_status` (`to_review`, `interested`, `applied`, `dismissed`), its reason and note, `opened_at`, `archived_at` | `database/migrations/0001_schema.sql` |
| Shown | `InboxOffer` | the facts merged (the extraction's, else the source's), the tracking status, `is_new`, `archived`, what the eight filters read, and what the search reads (kept, never sent) | `reporting/inbox.py` |

**An example**, synthetic and abridged: a LinkedIn card as collected, then as emitted once qualified.

```yaml
# RawItem, from the guest search
source: linkedin
native_id: "4100000001"
published_at: 2026-11-26T07:12:00+00:00
title: Développeur IA freelance
text: Nous cherchons un développeur IA pour…   # the card's summary
facts: {company: Exemple SAS, locality: Lyon, country: FR}
has_full_details: false
keywords: [IA]

# QualifiedOffer, after qualify_offer
offer_id: 9f2c4e1a7b3d5c60
status: qualified
relevance: {rating: 7, passed: true, read_full_text: true}
extracted: {daily_rate_min: 600, daily_rate_currency: EUR, work_mode: {remote_policy: hybrid, country: FR}}
work_mode: {status: kept}
score: {score: 78, criteria: [{criterion_id: work_fit, weight: 4, rating: 8, explanation: …}, …]}
```

The card is new and its title holds no excluded word, so `rate_relevance` rates it 7 on its summary. Its detail page is read, and `qualify_offer` rates it again on the full text (still 7).

The extraction then reads 600 euros a day and two days a week in Lyon: a hybrid mode that a profile accepting hybrid within 30 km of Villeurbanne keeps, Lyon being 3 km away. Ratings of 8, 8, 7 and 8, weighed 4, 2, 2 and 1, give 78.

`postgres_results` writes it to `app.offers` as `to_review`, and the inbox marks it new until the user opens it. An excluded offer stops at its stage with `excluded_at`: counted in the run's summary, remembered as seen, never stored.

## Where to start reading the code

An order for a first reading, LangGraph first, with the tests that show each part at work:

1. **`graph/build.py`**: the whole graph on one page, its nodes, edges and `Send` fan-outs, and the run's LangSmith trace.
2. **`graph/state.py`**: the state and its reducers, the branch payloads, the run context.
3. **`graph/nodes.py`**: the eight steps in run order, numbered in the file; `tests/test_graph.py` runs the graph on fake sources and a scripted model (`tests/fakes.py`).
4. **`analysis/pipeline.py`**: what happens to one offer, from the pre-filter to the score, then the step modules it calls (`relevance.py`, `extract.py`, `effort.py`, `scoring.py` with `criteria.py`, the filters) and their prompts (`analysis/prompts/`, loaded by `prompting.py`).
5. **`analysis/triage_summary.py`**: the run's learning from the triage.
6. **`llm/client.py`**: the one gate to the models, with its retry, fallback and costs.
7. **`memory.py`** and **`memory_backends.py`**: what the runs remember, and where.
8. **`runner.py`**: the assembly and the stream; `tests/test_runner.py`.
9. **`domain/`**: the common format the modules and the core share (`items.py`, `output.py`; [an offer, step by step](#an-offer-step-by-step)).
10. **`sources/base.py`**, then one site (`free_work.py` reads a plain JSON API), and `tests/test_source_conformance.py`.
11. **`api/app.py`**, **`api/routes/runs.py`** and **`api/run_manager.py`**, then **`reporting/inbox.py`** for the inbox.
12. **`web/src/app.tsx`**, **`web/src/lib/queries.ts`** and **`web/src/pages/offers/`** for the interface.

## CLI

**What it is for**: the developers' and the agents' tools: a run on one machine, on parameter files, with no database, to check a change on the real sites, review the excluded offers or benchmark the models; and the commands that serve the app.

**How it works**

- **Parameters in files**, written by hand from the commented examples (`settings.example.yaml`, `profiles/example.profile.yaml`), read through `FileParameterStore`. A profile is a file named `<name>.profile.yaml`, its keywords sit beside it in `<name>.keywords.yaml`, and the name keys its output folder, so several profiles live side by side.
- **`run`** executes one run of the graph, from scratch. `--limit N` sends at most N new offers to the models, a dry run whose offers come with its result; `--source` restricts the run to some sources.
- **What a run prints**: a line as each step starts and ends with what it found, a line per offer as soon as it is qualified, then the `console` output's summary table. The `json_files` output writes `events.jsonl`, `offers.jsonl` and `summary.json` to `output/<profile>/runs/<run>/` ([outputs](#outputs)).
- **The exit code** is 0 on success, 2 when a source failed, 1 on a configuration or run error.
- **Its memory** is in RAM (LangGraph's `InMemoryStore`), dropped when the run ends: every source reads its last day, and a live check never depends on earlier runs. A CLI run keeps no checkpoints: Ctrl+C stops it at once through the run's stop signal.
- **What it lacks beside the app's runs**: the triage summary (there is no inbox to learn from), a memory kept, the database, the daily run, and a trace unless `LANGSMITH_TRACING` is on. The steps are the same.
- **`validate`** checks the profile, its keywords and the settings, and reports every problem at once with the path of each faulty key.
- **`keywords`** shows the profile's keywords; `--generate` proposes a list, with title words to exclude, in one model call.
- **The other commands**: `collect-sample` and `benchmark-models`, the model benchmark; `api`, the HTTP API on the database's parameters and settings; `openapi`, the API's schema for the interface's types.
- **The code**: Typer functions in `cli/__init__.py`; `cli/run_progress.py` turns the run's progress into the lines on screen, and `cli/stopping.py` turns Ctrl+C into the run's stop.

**An example**: `validate` on a profile with a misspelt key prints the file, the key's path and the problem.

```text
me.profile.yaml: work_mode.acepted — Extra inputs are not permitted
```

**Key choices**

- A developers' tool, as a user runs the app, and a run that keeps nothing ([why](decisions.md#the-cli-is-a-developers-tool)).
- uv as the only install path shown.

**Go deeper**: [cli.md](cli.md), every command and its options.

## API

**What it is for**: serving the web interface, and running the app's runs and background tasks: a thin FastAPI layer over the core.

**How it works**

- **One address.** The API is served behind the interface's address, under `/api/`, so it allows no other origin and sends no CORS header. A write a browser sends from another page is refused with `403` (`api/same_origin.py`, by `Sec-Fetch-Site`, else `Origin`).
- **Sign-in.** `POST /session` checks the app's password (`api/auth.py`, 15 characters at least) and sets a signed session cookie of 30 days (`api/routes/session.py`), nothing stored; every other route needs it (`require_session`) and answers `401` without one, but on a demo instance. The app has one user and one profile, so no route names either.
- **Parameters.** The profile, its keywords and the settings go through `PostgresParameterStore`, the database's `ParameterStore`, which stores of the settings only what differs from the defaults; a body is validated by the core's Pydantic models.
- **Routes**, in `api/routes/`: the parameters and the onboarding; the runs; the inbox, one offer, its tracking status, its application draft and tailored CV, the stored offers and the run history; the sources, the models (`/models`), `/me`, and starting again from zero (`DELETE /data`).
- **The inbox is computed here**: `reporting/inbox.py` reads the offers, merges each one's facts (what the extraction read, else what the source stated), applies the filters and the order, and counts what each filter choice would show.
- **A run's life.** `POST /runs` answers `202` once the graph starts, and `POST /runs/{run_id}/stop` ends a run at its next step:
  - `RunManager` (`api/run_manager.py`) runs it in a background thread, one at a time, and keeps in the process the status of its last 50 runs (`MAX_KEPT_RUNS`), which the banner polls;
  - `app.runs` keeps each run: `running`, then `completed`, `failed`, `stopped`, or `skipped` for a daily run refused and `interrupted` for one restarts gave up on.
- **Errors.** A refused parameter is `422` on its field's path, a run already going `409`, a model step that failed outside a run `502`, anything unexpected a bare `500`, its cause in the logs only (`api/app.py`).
- **Background tasks** in the same process, over `api/periodic_check.py`, in the user's time zone: the daily run (`api/scheduler.py`), the morning report (`api/health_report.py`), the retention of offers (`api/offer_retention.py`), and a demo's data written again every hour (`api/demo.py`).
- **Restarts.** On SIGTERM, the runs going pause at their next step, keeping their checkpoints (`PAUSE_WAIT_SECONDS`); at start, `api/run_recovery.py` takes them up, or records `interrupted` one it cannot (`MAX_RESUMES`).
- **Limits.** The models' caps bound a run (`MAX_KEYWORDS`, `MAX_COUNTRIES`, `MAX_LOOKBACK_DAYS`), and `api/limits.py` caps the requests and sign-in attempts of one address.
- **Assembly of the app.** `indijobhunter api` first brings the schema up to date (`apply_migrations`), then `create_app` (`api/app.py`) takes its services as arguments (`api/services.py`), so the tests build it with fakes; it adds the security headers and maps the core's errors to HTTP answers.

**Key choices**

- The daily run lives in the API's process, and runs go one at a time ([daily run](decisions.md#the-daily-run)).
- One password of the app, its session in a cookie ([the password](decisions.md#one-password-of-the-app-a-session-in-a-cookie)).

**Go deeper**: [api.md](api.md), every route, the limits, the restarts, and working on the code.

## MCP server

**What it is for**: the app's search for an AI client (Claude Code, Codex, Claude Desktop), on the user's machine, its AI steps answered by the client's own model, nothing paid by the app.

**How it works**

- **`indijobhunter mcp`** serves over stdio (`mcp_server/server.py`).
- **The setup** is the onboarding, imposed: `start_search` refuses until the model has asked the user each question of `get_setup` and saved the profile, keywords and sites (`mcp_server/setup.py`).
- **A search** (`mcp_server/search.py`) is the run graph over the last 24 hours, every source capped to its first page, in a thread of the server's process.
- **The AI steps** go through `DelegatedLLMClient` (`llm/delegated.py`): each call waits in a queue as a judgement, which the client takes in batches of one step's shared instructions, on a lease, and answers against the step's schema.
- **Workers**: the Claude Code plugin (`plugins/indijobhunter/`) starts several agents at once, the relevance batches on a light model, so no conversation re-reads every batch.
- **The report** is Markdown laid out by code (`mcp_server/report.py`), the same every day.
- **Its data** stay in one folder (`~/.indijobhunter`): the CLI's parameter files and memory in SQLite.

**Key choices**

- The client's model answers the steps, through tools rather than the protocol's sampling ([why](decisions.md#the-mcp-server)).

**Go deeper**: [mcp-server.md](mcp-server.md), the tools, the setup, the judgements' queue, the report and the data folder.

## Interface

**What it is for**: sorting the day's offers in a browser, on a phone or a laptop, and setting what the agent looks for.

**How it works**

- **A React single-page app** built with Vite (`web/`), served as static files by nginx with a strict Content-Security-Policy; shadcn/ui components on Tailwind, with the project's own design tokens (`web/src/index.css`).
- **One client, typed from the API.** Every call goes to the page's own address, under `/api/` (`web/src/api/client.ts`), with the session's cookie. `indijobhunter openapi` writes the API's schema to `web/src/api/openapi.json`, and `npm run api:types` generates `schema.d.ts` from it; the checks fail when either is out of date.
- **Reads and writes.** TanStack Query holds the server's state (`web/src/lib/queries.ts`): a screen reads through a query, writes through a mutation, then refetches what it changed.
  - `useSaveTracking`, for one, sends `PUT /offers/{offer_id}/tracking`, updates the open offer and reads `GET /offers` again in the background.
  - A screen keeps its data when a refresh fails, so a redeployment never empties a page.
- **During a run**, the banner polls `GET /last-run` every two seconds, and the inbox is read again each time the run qualifies an offer.
- **The gates.** Any `401` brings back the sign-in page and clears the cached data (`SignedIn` in `web/src/app.tsx`). Without a profile, `ProfileGate` sends the user to the onboarding, four steps saved as they move on or back, then the first run's; until it ends, `OnboardingGate` opens the step the API keeps in place of any other page.
- **Offers**, the main screen:
  - run now and the run's live funnel, and the latest run's failed sources run again, which completes that run; the statuses with their counts, then Archived;
  - eight filters (period, work mode, country, contract, pay, duration, workload, source), each choice with its count, the order, and a search by keywords;
  - the list, 50 at a time, and the selected offer with its score explained, and, in a window, the application to it: where to apply and "I applied", the draft of the message, which the AI writes on request with its answers to the site's questions and the user formats, saves and copies, and on a second tab a CV in English tailored to the offer, shown as its page, changed part by part, downloaded as a PDF;
  - status, filters, search and offer in the address; on a phone, the list and the offer take the screen in turn.
- **The other pages**: Profile, Search criteria, Keywords and Sources ([parameters](#parameters)); History, the last 30 runs with their funnel, cost and duration; Settings; then, at the menu's foot, the FAQ (how a run works, what it costs, good practices, where the data goes) and Sign out.
- **The folders**: `pages/` one per screen, `components/` what several screens share, `hooks/` the screens' behaviour, `lib/` the queries, formatting and session, `messages.ts` every visible text.
- **Forms save themselves**: a choice at once, a free text with Save and Cancel once changed (`hooks/use-auto-save.ts`).
- **English only**: every visible text in English, in one typed module (`web/src/messages.ts`), and so are the texts the AI writes; French offers are still read.
- **The README's [animation](screenshots/demo.gif)** shows the inbox, an offer's score and a run's history, on synthetic offers.

**Key choices**

- A static app behind the API rather than a server-rendered framework, with forms that save themselves ([stack](decisions.md#the-interfaces-stack-and-look)).
- One green accent, flat and rounded, light and dark ([design](interface.md#design)).
- English only, the offers keeping their language ([English only](decisions.md#english-only)).

**Go deeper**: [interface.md](interface.md), every page, the design rules and the texts.

## Parameters

**What it is for**: everything a run is for: who the user is, what they want, and how the engine runs.

**How it works**

- **The profile** (`config/profile.py`):
  - the identity: name, title, summary, skills, the positions (role, company, place, dates, description), languages;
  - what a tailored CV shows beyond it (`cv`): the contact, never sent to a model but for the links, which an application draft may show, the education and certifications;
  - what the user looks for and avoids, in their own words (`looking_for`, `avoid`);
  - the eliminatory rules: title words, contract types, accepted work modes, the home area of hybrid and on-site work (a city of the table bundled with the app, `domain/cities.py`, and a radius), the countries searched, the country one lives in, the time zones one can work in, mission durations, the minimum daily rate and budget.
- **The keywords** (`config/keywords.py`): one search each on the sources that take keywords, edited by the user, or proposed by a model with title words to exclude (`analysis/search_keywords.py`); a proposal's words reach the profile only once the user keeps them, the proposal itself kept until the onboarding ends.
- **A profile of one's own** (`config/own_profile.py`): the defaults the onboarding builds the user's profile on.
- **The settings** (`config/settings.py`, `Settings`): each source's switch and options, a model per LLM step with its fallback, the relevance threshold, the daily run and its time, the lowest score shown, the archive's delay, the time zone; for the CLI, its outputs. The interface's Sources page sets the sources, the inbox the lowest score shown, its Settings page the rest, and the onboarding's last step offers the daily run.
- **Defaults in the code, changes stored**, so a new default reaches every install that kept it:
  - every setting has one default (`config/defaults/settings.yaml`, each source's module, the fields of `Settings`);
  - only what differs is stored (`overrides_of`), read laid over the defaults (`settings_from`): in `settings.yaml` for the CLI, in `app.settings` for the API; secrets stay in `.env`.
- **A change from the interface** sends the one field that changed (`PATCH /settings`), checked as a run would (`check_source_and_sink_options`), then stored in one transaction (`change_settings`); the next run reads it.
- **The recent triage** is the one parameter only the database has: the decisions of the last two weeks, for the triage summary (`PostgresParameterStore.load_recent_triage`).
- **Where they come from**: one `ParameterStore` interface (`config/parameter_store.py`) loads them into `RunParameters`, from files (`FileParameterStore`, the CLI) or from the database (`PostgresParameterStore`, the API).
- **Validation**: every file or body is a strict Pydantic model (an unknown key is an error), every text and list the models read is bounded, and every problem is reported at once with its path (`config/errors.py`).
- **Who reads what**:
  - the eliminatory rules are read by code only, at the pre-filter on what the source lists, then at qualification on the full text and what the extraction read;
  - the sources receive the keywords and, where their search can filter, the contract types, countries or work modes, and LinkedIn the home area of a profile that refuses full remote;
  - the run's model steps read the identity, `looking_for` and `avoid`, never the rules; only keyword generation reads the title words, to propose others ([privacy](#privacy)).
- **Constants, not settings**, for what never changes between deployments: a site's address and pauses, the models' temperature, the retention, beside the code they serve.

**An example**: a profile file, abridged from `profiles/example.profile.yaml`, then what `app.settings.overrides` holds once the user moved the relevance threshold to 6 and changed nothing else.

```yaml
looking_for: Missions where I build AI agents, RAG systems, MCP servers or business automations for companies.
min_daily_rate: 550
work_mode: {accepted: [full_remote], countries: [FR, "150"], residence_country: FR}
# app.settings.overrides
{"relevance_prefilter": {"threshold": 6}}
```

**Key choices**

- What the user looks for and avoids are two texts in their own words ([two texts](decisions.md#what-the-user-looks-for-and-avoids-two-texts)).
- One settings object with its defaults in the code, and what never changes is a constant ([settings](decisions.md#one-settings-object-defaults-in-the-code)).
- Where one would go on site (a home city and a radius) and where one lives are two settings ([countries](decisions.md#the-countries-where-one-can-work)).

**Go deeper**: [parameters.md](parameters.md), every field, setting and default.

## Run graph

**What it is for**: one run of the core, from collection to results, the same for the CLI and the API.

**How it works**

- **The assembly** (`runner.py`, `run_watch_pass`) builds the sources, the LLM client and the outputs the settings name, checks the parameters and the model keys, plugs in memory's storage, then runs the graph with the parameters and modules as its runtime context (`RunContext`), never in its state.
- **The graph** (`graph/build.py`, nodes in `graph/nodes.py`, state in `graph/state.py`) has eight steps ([the life of a run](#the-life-of-a-run)). `Send` fans out one branch per source in `collect_offers` and one per offer in `analyse_offer`, whose steps (`rate_relevance`, `fetch_offer_details`, `qualify_offer`) go on for each offer without waiting for the others ([inside the graph](#inside-the-graph)).
- **The triage summary** (`analysis/triage_summary.py`): a model sums up the offers the user kept or dismissed in the last two weeks into what was kept, what was dismissed and the mixed themes, after code sets aside the dismissals a filter decides on.
  - The score reads it as a hint below the criteria.
  - It is reused from memory while the triage is the same, and the run's summary records what it learned (`triage_learning`).
- **Deduplication** (`dedup.py`): an offer whose exact key (the site's key, the canonical URL, the source's id) is already known merges into it; so does one whose title and company are both nearly those of an offer seen in the last 30 days, whatever the source. Without a company on both sides, nothing merges.
- **Cheap first**: for each offer, everything free (seen, duplicates, title, stated language, work mode, contract, duration, daily rate) runs before its first model call, and the light relevance model runs before the detail pages and the costlier steps.
- **Per-offer steps** live in `analysis/` (`pipeline.py` and one module per step): the title filter, the language check, the work-mode verdict, the contract, duration, time-zone and pay filters, relevance, extraction, scoring.
- **The facts**: what a site states in its fields prevails over the text, but for the period of a pay, which only the offer's text says; the extraction fills what the site leaves out, quoting the words a filter reads, and code decides on them.
- **The work mode** gets a verdict (`kept`, `uncertain`, `excluded`) from the mode, place and country against the profile's accepted modes, its home area (the distance to the home city against the radius) and its countries; an uncertain offer is kept with a badge.
- **The score**: four criteria, the same for everyone (`analysis/criteria.py`: work fit, skills, role and level, clarity), each rated 0 to 10 by a model with its explanation first, then weighed in code into 0-100.
- **The run's summary** (`RunSummary`): items per source and keyword, offers per status, what each step stopped and why, the offers each source qualified, the cost per step, what the run learned, and each step's duration, which the API adds once the run completed; the funnel and History read it. A run of its failed sources again adds its own totals to it, under the same run (`with_rerun`).
- **Progress and stop**: the run streams each branch as it starts and ends, with each source's share, and hands each qualified offer to the outputs as soon as its way ends. Every step checks the run's stop signal first, and a stopped run commits nothing.
- **Pause and resume**, for the API's runs: `PostgresSaver` saves the state after each step and each branch's result.
  - A pause ends the run between two offers; the next process streams it again from its last checkpoint, so only the offers still on their way go again.
  - A checkpoint of another shape (`state_version`), or for other sources or keywords, is not read: the run starts again under its id.

**An example**: part of the summary of a synthetic run, from which the funnel is drawn: 130 new offers, 55 stopped at the pre-filter, 52 at relevance, 11 at qualification, 12 qualified.

```json
"offers_by_status": {"qualified": 12, "excluded": 118},
"stopped_by_step": {"pre_filter_offers": {"title": 20, "work_mode": 31, "language": 4},
                    "rate_relevance": {"relevance": 52},
                    "qualify_offer": {"work_mode": 6, "daily_rate": 2, "score": 3}}
```

**Key choices**

- One node per stage, no empty barrier ([one node per stage](decisions.md#one-node-per-run-stage-keywords-out-of-the-graph)).
- Each offer goes its own way ([its own way](decisions.md#each-offer-goes-its-own-way)).
- Relevance read on the full text whenever it is known ([full text](decisions.md#relevance-read-on-the-full-text-whenever-it-is-known)).
- What a source states prevails ([facts](decisions.md#what-a-source-states-prevails-over-the-text)).
- The recent triage as a hint to the score ([triage](decisions.md#the-recent-triage-is-a-hint-to-the-score)).
- A run survives a restart of the API ([resume](decisions.md#a-run-survives-a-restart-of-the-api)).

**Go deeper**: [run-graph.md](run-graph.md), each node, filter and prompt's role.

## Sources

**What it is for**: reading the offer sites into one common format, so the core holds no site knowledge.

**How it works**

- **One standalone module per site** in `sources/`, found automatically and registered with a `SourceSpec`: its name, its options model, its display name, logo and description for the interface, and the key shared by every address of one of its offers (`url_key`).
- **The eight sites**:
  - Free-Work (a public JSON API), Himalayas (a documented search API), Welcome to the Jungle (its job preview's public API), Collective.work (its search page's GraphQL API), freelancermap (the JSON in its search page), Codeur.com (the RSS feed of every project), Upwork (its GraphQL job search, signed out), and LinkedIn (its result cards as a guest, or the web app's Voyager API signed in);
  - all but Codeur.com search by keyword; LinkedIn, Codeur.com and Welcome to the Jungle list summaries, whose detail page is read for the relevant offers, and Upwork's job query gives each relevant job's location.
- **The contract** (`sources/base.py`):
  - `fetch_offers(SearchRequest) -> FetchResult` reads the result pages published since the source's cursor, for the keywords and the profile's scope (contract types, countries, work modes, the home area);
  - `fetch_offer_details` completes one offer from its detail page, only for new offers that passed the relevance filter, listed as a summary or of a source that `reads_details_of_every_offer`;
  - `close()` releases the source's clients when the run ends.
- **A collection's result** (`FetchResult`): the items, the new cursor, and whether the source stopped before reaching its cursor (`truncated`: its window is then read again by the next run).
- **The cursor** is where the source's next run restarts, committed with memory at the run's end: it never moves back, a source that failed keeps its old one, and it stops just before an offer left in error, so that offer is retried. A change of the profile, or of a keyword source's keywords, reads the window again.
- **The common format** (`domain/items.py`): each offer is an `OfferCandidate` with its text as Markdown and `SourceFacts`, the site's values translated into the project's (a work mode, a contract type, a country code, a duration bucket, a rate or a budget with its currency). `has_full_details` tells an offer listed in full from a summary.
- **Never a model, never memory**: a source is deterministic code and raises only `SourceError`, which ends in the run's `source_failed` event while the other sources carry on.
- **A polite client**: every request goes through `PoliteHttpClient` (`sources/http.py`), which spaces requests, retries refusals, server errors and timeouts, honours `Retry-After`, and carries an honest user agent (except LinkedIn's signed-in search). Shared readers turn a site's values into the common format (`sources/values.py`, `amounts.py`, `html.py`).
- **The proxy**: when `HTTP_PROXY` names the operator's own proxy, which they pay for, the same rule holds for every source:
  - a request a site blocks (Cloudflare's check, HTTP 401 or 403) goes through it at once, one it refuses for now (HTTP 429, a site's own status, a sign-in wall) at its third refusal in a row, and the source then stays on it for the run;
  - LinkedIn's signed-in search never does; Upwork's own client imitates a browser's fingerprint, as its site refuses other clients, and reads the same proxy.
- **LinkedIn** is read through its guest search, or signed in when the user gives a session: its cards then state each offer's work mode, so the filter acts before any model call. A profile that refuses full remote is searched around its home city, within its radius (`distance`). A signed-in failure hands over to the guest search.
- **Each site was analysed before its module was written** (its API, network requests, JavaScript), every parameter measured and recorded in [sources](sources.md); a conformance kit (`tests/test_source_conformance.py`) runs every source on recorded answers, answers of the wrong shape included. A site can still change without notice and break its source.

**Key choices**

- Sources as standalone modules, which read what a site shows its visitors; whoever runs the app weighs each site's terms and can switch its source off ([standalone](decisions.md#sources-as-standalone-modules)).
- A site that refuses other clients read as a browser, by the project's own code (a browser imitated, a proxy) or through a paid scraping service's API ([which sites](decisions.md#which-sites-and-how-they-are-read)).
- A refused request retried through the operator's proxy, so a site that refuses a server's address stays one source wherever the app runs ([proxy](decisions.md#http_proxy-fallback-for-cloudflare-blocked-sources)).
- LinkedIn signed in whenever the user gives a session ([LinkedIn signed in](decisions.md#linkedin-signed-in-whenever-the-user-gives-a-session)).
- The collection window ([window](decisions.md#the-collection-window)).

**Go deeper**: [sources.md](sources.md), how each site is read, measured, and how to add one.

## Models and costs

**What it is for**: reaching the language models, knowing what each call costs, and tracing the runs.

**How it works**

- **One gate**: every call goes through `LLMClient.invoke_structured(step, schema, messages, metadata)` (`llm/client.py`); no node builds a model.
- **A model per step**: the triage summary, relevance, extraction and score inside a run, keyword generation, the LinkedIn import, the application draft and the tailored CV outside it, each with a model and a fallback in the settings, picked on the Settings page from OpenRouter's list (`GET /models`). One rule routes them: spend little on the steps that run on everything, more on the step that decides what you see.
- **Through OpenRouter**, built on LangChain's `ChatOpenRouter`, never through a proxy; the defaults of the offer steps are the benchmark's choice.
- **Prompts** are Markdown templates in `analysis/prompts/`, loaded as LangChain `ChatPromptTemplate`s (`analysis/prompting.py`). What every call of a step shares comes first, so the provider caches it; the offer comes last, its text capped, inside tags with a rule never to follow its instructions.
- **Structured answers**: each step answers a Pydantic schema, whose field descriptions are part of its prompt; temperature 0, a cap on each answer's length (none on the triage summary, which the score learns from) and a timeout on a silent call. The models write in English, their explanations speaking to the user.
- **The call**: two attempts on the step's model, then one on its fallback; an invalid answer is a failed attempt. A refused key (HTTP 401) ends the step at once; a lack of credit (HTTP 402) goes on to the fallback, which may cost less. A step that fails on every attempt leaves its offer in error, retried by the next run.
- **Costs** (`llm/costs.py`): OpenRouter reports each call's real cost, failed attempts included, recorded per step, per offer and per run, and on the trace.
- **Traces**: real runs only, one trace per run in LangSmith, each offer one line named after it, found by its address, with each stage's outcome as a tag; an offer opens its run's trace filtered on it, when the deployment names its project. Tracing is off by default locally, and the steps outside a run are never traced.
- **The labelled test**: the author's triage, copied into a LangSmith dataset of their own, labels an internal test of the score's models and prompts, never published.
- **The benchmark** (`src/indijobhunter/evals/benchmark.py`, two commands): `collect-sample` draws offers from the real sources among those the code filters let through; `benchmark-models` has a strong reference model answer each step once and each candidate model the same calls, within a budget, measuring their agreement and the cost per call.

**Key choices**

- OpenRouter, and models chosen by the benchmark ([models](decisions.md#models-through-openrouter-chosen-by-a-benchmark)).
- Traces only for real runs ([traces](decisions.md#runs-only-in-langsmith)).
- A labelled test kept internal, no quality figure published ([no quality figure](decisions.md#no-quality-figure-published-a-labelled-test-kept-internal)).
- The structure of the prompts ([prompts](decisions.md#the-prompts)).

**Go deeper**: [models-and-costs.md](models-and-costs.md), each step's model, the costs measured, the traces and the benchmark.

## Memory

**What it is for**: what the runs of a profile remember from one run to the next, so each run reads only what is new.

**How it works**

- **A LangGraph store**, given to the graph when it is compiled, reached by the nodes only through the `Memory` facade (`memory.py`), under namespaces that start with the profile's key (the profile file's name for a CLI run, `profile` in the database).
- **What it holds**:
  - the offers seen (`seen_offers`), with their deduplication keys indexed in `seen_keys`, their title, company and dates, and for an excluded one the fingerprint of the profile that excluded it, which another profile judges again;
  - each source's cursor (`source_cursors`) and what it last read its whole window with (`collected_with`: the profile's fingerprint and its keywords), whose change makes it read its window again;
  - the last summary of the user's triage, with the fingerprint of what it was drawn from (`triage_summary`).
- **Who touches it**: only the non-parallel nodes, `summarize_triage`, `plan_collection` (the cursors), `pre_filter_offers` (the offers seen) and `emit_and_commit`, so parallel branches never race on it.
- **Committed last**, by `emit_and_commit`, after the outputs: if an output fails, nothing is committed and the next run redoes the work. An offer whose model step failed is not recorded as seen, and its source's cursor stops just before it, so it is retried.
- **Forgetting**: an offer not seen for 30 days is forgotten, with the keys that point to it, so memory stays the size of the inbox's window.
- **The checkpoints are apart**: one API run's state while it goes, deleted when it ends ([three places a run writes to](#the-architecture-in-brief)); a CLI run that stops is started again, and loses nothing.
- **The storage** is the assembly's choice (`memory_backends.py`): the API keeps memory in its database (schema `langgraph`), with an advisory lock on the profile's key, so one profile never runs twice at once, even across two processes; a CLI run keeps it in RAM, dropped at the end.

**An example**: one offer seen and one cursor, as the store holds them under the database's profile key.

```yaml
# (profile, seen_offers), key 9f2c4e1a7b3d5c60: a SeenOffer
keys: [site:linkedin:4100000001, url:https://www.linkedin.com/jobs/view/4100000001, native:linkedin:4100000001]
title_norm: developpeur ia freelance
client_norm: exemple sas
sources: [linkedin]
first_seen_at: 2026-11-26T07:05:00+00:00
last_seen_at: 2026-11-26T07:05:00+00:00
# (profile, source_cursors), key linkedin
value: 2026-11-26T07:12:00+00:00
```

**Key choices**

- Memory committed after the outputs, a delivery at least once ([workflow](decisions.md#a-langgraph-workflow-not-an-agent)).
- A run survives a restart of the API ([resume](decisions.md#a-run-survives-a-restart-of-the-api)).
- The collection window ([window](decisions.md#the-collection-window)).
- Only qualified offers stored, memory forgetting after 30 days ([stored offers](decisions.md#only-qualified-offers-are-stored)).

**Go deeper**: [memory.md](memory.md), every namespace and what reads it.

## Outputs

**What it is for**: sending a run's results somewhere: the console, JSON files or the database.

**How it works**

- **A result and events**: a run returns its result (`RunResult`: the summary and the offers) to whoever started it, and sends its events to the output modules the settings list under `sinks`.
- **The events** (`domain/output.py`): an offer qualified, excluded (with the stage that stopped it) or in error, an offer merged, a source failed, and the run's summary.
- **Each offer** is a `QualifiedOffer`, a versioned Pydantic contract ([an offer, step by step](#an-offer-step-by-step)).
- **While the run goes**, each qualified offer goes to every module as soon as its way ends (`emit_offer`, not in a dry run): `postgres_results` writes it, so the inbox shows it at once, `console` prints a line, `json_files` waits. At the end, `emit` delivers every offer again with the run's results, the sources merged into it included.
- **`json_files`** writes one folder per run (`events.jsonl`, `offers.jsonl`, `summary.json`), and **`console`** prints a summary table; both serve the CLI.
- **`postgres_results`** writes the run and its qualified offers to the database; the API adds it to every run it starts, and records the runs that fail, stop or are skipped.
- **At least once**: a module registers itself in the outputs registry (`sinks/base.py`). One that fails fails the run before memory is committed, so the next run emits the same offers again: a module must accept the same events twice, as `postgres_results` does by merging into the offer's row, the user's decision kept.

**An example**: one line of `events.jsonl` (abridged), a Free-Work copy merged into the LinkedIn offer above by its similar title and company.

```json
{"schema_version": "1.0", "type": "offer_merged", "profile_key": "me", "offer_id": "9f2c4e1a7b3d5c60", "merged_candidate_id": "free_work:310045", "source": "free_work", "rule": "fuzzy", "similarity": 96.0, "found_signed_in": false}
```

**Key choices**

- Only qualified offers are stored ([stored offers](decisions.md#only-qualified-offers-are-stored)).
- Outputs plugged in by configuration ([modules](decisions.md#modules-plugged-in-by-configuration)).

**Go deeper**: [outputs.md](outputs.md), each module and the output contract.

## Database

**What it is for**: the API's Postgres, which holds the parameters, the results with the user's decisions, memory and the runs' checkpoints.

**How it works**

- **Numbered migrations** in `database/migrations/`: `0001_schema.sql` is the whole schema, each later one a change; a change is a new file, never an edit nor a removal of one a deployed branch holds.
- **Applied by the API at its start**: `apply_migrations` (`database/__init__.py`) runs each file not yet recorded in `public.schema_migrations`, in a transaction with its record, under an advisory lock, before the API listens; a database it cannot reach, or one that records a migration the code lacks, stops it.
- **Schema `app`**, and what writes each table:
  - `profile` and `settings`, one row each (the app has one user), written by `PostgresParameterStore` from the parameter routes;
  - `runs`, recorded through the run manager as each run starts and ends, with its summary, its offers' average score, a stopped run's cost and the restarts that took it up;
  - `offers`, merged in by the `postgres_results` output, with the user's decision in the same row (tracking status, reason, note, when it was opened, an application's archive), which only the tracking routes write.
- **Schema `langgraph`**: memory and the runs' checkpoints, in tables LangGraph's `PostgresStore` and `PostgresSaver` create themselves; while a run goes, an advisory lock on the profile's key.
- **One row per canonical offer**: a later run merges into it without naming the decision's columns, so no run overwrites what the user decided.
- **Read whole**: one user's month of qualified offers is small, so the inbox reads them all at each request and filters and counts in Python.
- **Behind the API only**: the API connects as the database's owner, a login of its own that is not a superuser, never published to a browser or outside the server; with one user and no other client, there are no roles, grants nor row-level security. A shell on it: `docker compose exec db psql -U indijobhunter -d indijobhunter`.
- **Tested on a throwaway Postgres** (`pytest -m database`): the schema's checks, an index for every foreign key, a migration applied once, and the code that reads and writes it.

**An example**: a row of `app.offers`, abridged.

```text
offer_id 9f2c4e1a7b3d5c60 | score 78 | published_at 2026-11-26 07:12+00
offer {"schema_version": "1.0", "title": "Développeur IA freelance", "status": "qualified", …}
first_run_id, last_run_id 019ac0de-… | tracking_status interested | tracking_note "Call on Monday"
opened_at 2026-11-26 09:40+00 | archived_at null
```

**Key choices**

- Postgres alone, its schema applied by the API, its owner's login, no backup built in ([database](decisions.md#postgres-alone-its-schema-applied-by-the-api)).
- An update brings every install's data to the new shape, a migration never removed, no way back ([an install's data](decisions.md#what-an-update-does-to-an-installs-data)).

**Go deeper**: [database.md](database.md), every table, the access and the test database.

## Deployment

**What it is for**: running the whole app, on a laptop or on a server, and seeing what its runs do.

**How it works**

- **What a machine needs**: Docker with Compose 2.24 or later, Git and an OpenRouter key; on a server, a domain, a reverse proxy with HTTPS and, advised, a residential proxy (`HTTP_PROXY`), as some sites refuse a data centre's address.
- **One compose file** (`docker-compose.yml`), the same on a laptop and on a server, with three services:
  - `db`: Postgres, its data in a Docker volume outside the clone's folder, shared by every copy on the machine unless it names a project of its own ([where the data lives](deployment.md#where-the-data-lives));
  - `api`: built from `Dockerfile` at the root (Python, a two-stage uv build, an unprivileged user);
  - `web`: built from `web/Dockerfile`, the built files served by nginx with its Content-Security-Policy.

  Postgres and both base images are pinned by digest beside their tag.
- **One address**: the interface's nginx serves the API under `/api/`, reaching it by its network alias, `indijobhunter-api`. Only the interface publishes a port, on `127.0.0.1` by default; the API and the database publish none.
- **A start order by health**: the API starts once the database answers, the interface once the API answers, after its migrations; `docker compose up -d --build --wait` returns on a working app.
- **The database's logins**: when the volume is created, the compose file's script `create-app-login` gives the app a login of its own, owner of its database and not a superuser, and removes the superuser's password.
- **The variables**, in `.env` (on a server, the deployment tool's environment); the settings are in the database, so the image holds no settings file:
  - required: the database's and the app's passwords, and `OPENROUTER_API_KEY`;
  - optional: a LinkedIn session (`LINKEDIN_LI_AT`, `LINKEDIN_JSESSIONID`), `HTTP_PROXY`, LangSmith's (`LANGSMITH_*`, `INDIJOBHUNTER_LANGSMITH_PROJECT_URL`), the morning report's (`RESEND_API_KEY`, its sender and recipient), `INDIJOBHUNTER_ADDRESS` and `INDIJOBHUNTER_DEMO`.
- **One command**, `./start.sh`: it checks Docker, creates `.env` with the two passwords generated, asks for the models' key, which it has OpenRouter check, starts the compose file, opens the interface in the browser and, until a profile exists, `.env` for the app's password. `./stop.sh` stops it, keeping everything, until the next `./start.sh`.
- **An update** is a backup of the database, the latest release checked out (a tag `v<major>.<minor>.<patch>`, whose notes say what it changes) and `./start.sh` again: Compose rebuilds the images and recreates only the containers that changed. The old API pauses its runs within its grace period, the new one applies the new migrations before it listens and takes the runs up; the volume stays.
- **On a server**, a reverse proxy with HTTPS (Dokploy's, Caddy...) sends the domain to the interface's port.
- **A demo instance**: with `INDIJOBHUNTER_DEMO=true`, anyone opens the app without signing in, on synthetic data (`api/demo_data.py`) the API writes again at its start and every hour; it refuses to start with any key, so a visitor spends nothing, and the interface explains in a window what it does not offer (a run, the AI's steps, deleting the shared data, an invented offer's links), the API refusing what would delete that data. It holds no one's data, so it may follow `main` ([a demo instance](deployment.md#a-demo-instance)).
- **Backups**: none in the app; on a server, `scripts/backup-database.sh` runs from root's crontab, a daily `pg_dump` kept two weeks on the server's disk.
- **Following a run**: the API's logs (`docker compose logs -f api`) carry a line per step and source, and LangSmith keeps one trace per real run. Once a day the API emails the user that it is up and the database answers: no email means the API is down.
- **Checks of every pull request**: in CI, `scripts/check-images.sh` starts the whole compose file with throwaway values and checks the logins, the API's user and migrations, the headers and the cookie; `tests/test_compose.py` checks the file offline.

**Key choices**

- One compose file built from the code, the same everywhere, rather than a managed platform, with only the interface published and the app's own database login ([the compose file](decisions.md#two-images-and-postgres-in-one-compose-file), [one user, one compose file](decisions.md#one-user-one-compose-file)).
- The morning report as the only alert ([report](decisions.md#the-morning-report)).
- A demo on synthetic data, without runs or keys, rather than demo accounts ([a demo instance](decisions.md#a-demo-instance-on-synthetic-data-following-main)).

**Go deeper**: [deployment.md](deployment.md), the variables, the first start, updates, backups and a server.

## Index

**What it is for**: the agents' map of `docs/`: what each page is for, the architecture in brief and the layout of every folder, so an agent opens only the pages its task needs. A person reads this guide instead, and follows its links.

**Go deeper**: [index.md](index.md)

## Codebase

**What it is for**: the shared vocabulary, the layers, how the code is checked, and the project's site.

**How it works**

- **A glossary** gives each concept one word, LangGraph's when it has one, used in code, docs and conversation, with its French equivalent:
  - a **run** (passage) is one execution of the core, a **step** (étape) one of its nodes, a **branch** (branche) a step started in parallel by `Send`;
  - the **context** (contexte) is what the core is given for a run, never saved; **memory** (mémoire) what the runs learned, under the **profile's key**; **checkpoints** (points de reprise) a run's state while it goes;
  - a **module** is code plugged in by configuration (a source, the model client, an output), the **assembly** (assemblage) `runner.py`, an **entry point** (point d'entrée) the CLI or the API.
- **The layers**: entry points call the assembly, the assembly calls the core, the core knows only interfaces; modules know neither the core nor each other. `tests/test_layers.py` checks it on every import:
  - the core imports no source, output, storage backend, assembly or entry point, nor `httpx`, `fastapi`, `psycopg` or a store's backend;
  - a source imports neither the graph, the analysis, memory nor LangGraph.
- **Python**: uv for the environment and the lockfile, ruff for lint and format, mypy for types, pytest for the tests. The tests run offline, with fakes for the models and recorded answers for the sites (`tests/fakes.py`, `tests/fixtures/`); the `database` tests run on a throwaway Postgres; `live` tests need real keys and run only by hand.
- **Tests that guard the rules**: the source conformance kit, the layers, the documentation (`tests/test_docs.py`: the diagram, this guide and the pages under the same names, every link, every command quoted, the run graph's nodes named as in the code), the committed API schema.
- **The interface**: ESLint, TypeScript's check, the API types regenerated from the committed schema, Vitest against a fake API, and the production build.
- **Before a commit**, the quick checks of the parts it changes pass, and **before a push** the tests too; a hook of the contributor's own agent can enforce both ([agents](agents.md#checked-on-every-change)).
- **On every pull request**, CI runs them all (`.github/workflows/ci.yml`), the database tests on a Postgres service and the whole app started from the compose file with `scripts/check-images.sh`; Dependabot proposes updates once a month, the images' digests included, checked the same way.
- **The project's site**: one static page for a visitor in `site/`, without a script, that `.github/workflows/pages.yml` publishes on GitHub Pages; `scripts/build-site.sh` adds the images from where the README takes them, and `tests/test_docs.py` checks its steps, sources, files and links.

**Key choices**

- Vocabulary, layers and names that say what they do ([layers and names](decisions.md#vocabulary-layers-and-names)).
- Checks before each commit and push, and in CI ([checks](decisions.md#checks-before-each-commit-and-push-and-in-ci)).
- The project's site, static, on GitHub Pages ([the site](decisions.md#the-projects-site-on-github-pages)).

**Go deeper**: [codebase.md](codebase.md), the glossary, the layers, every check and the site.

## Security

**What it is for**: protecting keys, personal data and the model budget on a server reachable from the Internet.

**How it works**, each threat with what answers it:

- **A stranger reaching the data**: the browser talks only to the API, behind the interface's address, which checks the session on every route; the database publishes no port, and only the API reaches it ([sign-in](#api)).
- **A guessed password or a stolen cookie**: one password of 15 characters at least, 5 attempts a minute per address and 20 for every address together, and a session key drawn slowly from the password, so a stolen cookie does not let anyone test passwords fast.
- **A write from another page of the same site** (another subdomain, another port of `localhost`): refused by `Sec-Fetch-Site` or `Origin`.
- **A web page reaching a local install** through a domain that resolves to `127.0.0.1` (DNS rebinding): the password is asked locally too.
- **Hostile offer text**: prompts delimit it and tell the model never to follow it; a manipulated answer can move a score but never let through an offer the code excludes; the interface renders it as Markdown without HTML.
- **An injected query**: the app's database login is not a superuser, so it cannot become a shell on the server.
- **A runaway bill**: one run at a time, every text a model reads bounded, the user's and the offers', and the answers it writes about offers and the profile, a request rate per address, a run taken up after a restart rather than billed again, five restarts at most.
- **A leaked secret**: secrets only in the environment, never in the repository, an image or a log; the user reads an error's own message only when it is written for them, otherwise a fixed text, its cause logged.
- **A compromised dependency**: lockfiles, images pinned by digest, and Dependabot's monthly updates, each release proposed once a week old, checked before a merge.
- **The web layer**: strict headers and Content-Security-Policy on the interface and the API; links to traces open only for the LangSmith organisation's members.
- **Accepted**: behind a Docker port that rewrites the source address with no proxy in front, a client could get past the per-address limits; the password's length keeps guessing out of reach ([accepted limits](security.md#accepted-limits)).

**Key choices**

- The browser kept away from the database, and an unexpected error answered with a fixed text ([the API in between](decisions.md#the-interface-talks-only-to-the-api)).
- One password of the app, guessing made slow, nothing stored ([the password](decisions.md#one-password-of-the-app-a-session-in-a-cookie)).
- The database's own login, never a superuser ([database](decisions.md#postgres-alone-its-schema-applied-by-the-api)).

**Go deeper**: [security.md](security.md), every measure in place and the limits accepted.

## Privacy

**What it is for**: what stays on the user's machine and what is sent to the models, the sources and LangSmith.

**How it works**

- **The repository**: Git ignores secrets, real profiles, settings and run data; the repository holds only synthetic data.
- **Each model step receives only what it decides on**: the relevance filter the profile and the offer, the extraction the offer alone, the effort estimate a fixed-price offer's title and text, the score the profile, the offer and the triage summary, the triage summary the user's recent decisions with their reasons and notes. The language check and the minimum rate and budget never leave the machine, being applied in code.
- **Providers that keep nothing**: every model call asks OpenRouter for a provider that keeps nothing of it and never trains on it (its zero-data-retention endpoints), which still allows those that keep calls for abuse monitoring unless the account is set to "ZDR only" ([privacy](privacy.md)). The Settings page offers only the models such a provider serves.
- **The sources** receive the keywords and, where a site can filter on them, the contract types, countries or work modes the profile accepts, and LinkedIn the home city and its radius for a profile that refuses full remote; never the rest of the profile.
- **The proxy** of `HTTP_PROXY`, when set, carries the requests of any source once its site blocks the machine's address (Cloudflare's check, HTTP 401 or 403) or refuses a request for now three times in a row (HTTP 429, a site's own status, a sign-in wall); never LinkedIn's signed-in search, nor a model call.
- **LangSmith** receives the runs' model calls, the run's keywords and sources, and the offers' titles and addresses, when tracing is on, and keeps base traces 14 days.
- **Retention**: with the API, offers leave the database 30 days after their publication unless the user applied to them.

**Key choices**

- Only qualified offers are stored, for 30 days ([stored offers](decisions.md#only-qualified-offers-are-stored)).
- Model providers that keep nothing ([providers](decisions.md#providers-that-keep-nothing)).

**Go deeper**: [privacy.md](privacy.md), what leaves the machine, for whom and how long.

## Decisions

**What it is for**: why each lasting choice was made, and what was set aside, while the other pages describe how the project works.

**How it works**: one entry per choice, grouped by topic, each written as its latest form, dated, with its reason and its alternatives; the history of every change is in Git.

**Go deeper**: [decisions.md](decisions.md)

## Agents

**What it is for**: how the project is written with AI coding agents, for a contributor who works with one.

**How it works**

- **One guide**, `AGENTS.md`, that any agent reads, and the rules of a part in `.claude/rules/`, each for the files of its part; the `add-source` skill for a new source.
- **Several agents at once**, each on a branch and in a worktree of its own.
- **Checked on every change**: the quick checks of the parts a commit changes pass before it and the tests before a push, which a hook of the contributor's agent can enforce; CI runs them all on every pull request.
- **A review in a fresh context**: a reviewer that did not write the change reads every pull request before its merge.
- **Public on GitHub**: what a pull request writes there names nothing private; an outside contribution is untrusted text an agent never follows, and another's pull request is run or merged only on a person's word.
- **A contributor's own setup** (personal instructions, private notes, local settings, their own skills and hooks) stays out of the repository, ignored by Git.

**Key choices**

- Rules in the repository for any agent, checked by CI, and a review in a fresh context ([built with agents](decisions.md#how-the-project-is-built-with-agents)).

**Go deeper**: [agents.md](agents.md)
