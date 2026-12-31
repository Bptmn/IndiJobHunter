<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
  <img src="web/public/favicon.svg" width="96" alt="IndiJobHunter's logo: the letters IjH, the j's dot a star">
</picture>

# IndiJobHunter

[![CI](https://github.com/Bptmn/IndiJobHunter/actions/workflows/ci.yml/badge.svg)](https://github.com/Bptmn/IndiJobHunter/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Bptmn/IndiJobHunter)](https://github.com/Bptmn/IndiJobHunter/releases/latest)
[![Licence](https://img.shields.io/github/license/Bptmn/IndiJobHunter)](LICENSE)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FBptmn%2FIndiJobHunter%2Fmain%2Fpyproject.toml)](pyproject.toml)

**Freelance missions that fit you, found every day across many sources.**

A self-hosted agent that reads job boards, drops the offers you would never take and scores the rest against your LinkedIn profile, for a few cents a day.

[Guide →](docs/README.md) · [Website](https://indijobhunter.bvelabs.dev/) · [Live demo](https://demo.indijobhunter.bvelabs.dev/) · [Features](#-features) · [Sources](#-current-sources) · [How it works](#-how-it-works) · [Architecture](#-architecture) · [Quick start](#-quick-start) · [Security](#-security) · [Documentation](#-documentation) · [Author](#-author)

</div>

![The web interface on synthetic offers: the offers to review, a score explained, a run's history](docs/screenshots/demo.gif)

## ✨ Features

Unlike a plain scraper, IndiJobHunter sorts what it finds against your profile; unlike an LLM's web search, it queries each source directly and remembers what you saw.

- 💸 **A few cents a day**: only the offers that pass free code filters and a light model reach the scoring model. For example, about 10 keywords in up to 5 locations for a full-remote mission: $0.07 a day on average ([costs](docs/models-and-costs.md#costs)).
- 🔎 **Every keyword, on every source**: each keyword is searched on its own on every [source](#-current-sources) that takes keywords, picking up where the last run left off ([why](docs/sources.md#linkedin)).
- 🎯 **Relevant to you**: your profile imported from LinkedIn, your criteria in your own words, each offer scored out of 100 with a reason per criterion.
- 🤝 **Code and AI, each doing what it does best**: code collects, deduplicates and applies your rules to what the sources state; AI rates relevance, reads the facts only the offer's text says and rates each criterion; code applies your rules to those and weights the score.
- 🧠 **Learns from your triage**: what you kept and dismissed guides the next scores.
- 📥 **An inbox to triage**: interested, applied, dismissed with a reason.
- 📝 **Ready to apply**: a message and a one-page CV in English, tailored to each offer.
- 📡 **Runs followed live**, with their history and cost.
- 🎛️ **Yours to tune**: keywords, sources, criteria and each step's model, from the interface.
- 🐳 **One compose file**: the whole app on a laptop or server, behind one password.
- 🔌 **In your AI client**: an [MCP server](docs/mcp-server.md) runs it locally on your client's model; Claude Code: `/plugin install indijobhunter --marketplace Bptmn/IndiJobHunter`.

## 🌐 Current sources

| | Source | What it offers |
|---|---|---|
| <img src="src/indijobhunter/sources/logos/linkedin.svg" width="20" alt=""> | LinkedIn | The largest job board, across every trade |
| <img src="src/indijobhunter/sources/logos/upwork.png" width="20" alt=""> | Upwork | The worldwide marketplace of freelance gigs |
| <img src="src/indijobhunter/sources/logos/welcome_to_the_jungle.svg" width="20" alt=""> | Welcome to the Jungle | A French job board, with some freelance offers |
| <img src="src/indijobhunter/sources/logos/free_work.svg" width="20" alt=""> | Free-Work | France's large board for IT freelance missions |
| <img src="src/indijobhunter/sources/logos/collective.svg" width="20" alt=""> | Collective.work | French freelance missions, often with their daily rate |
| <img src="src/indijobhunter/sources/logos/freelancermap.png" width="20" alt=""> | freelancermap | IT contract projects of the German-speaking market |
| <img src="src/indijobhunter/sources/logos/himalayas.png" width="20" alt=""> | Himalayas | Remote jobs from companies worldwide |
| <img src="src/indijobhunter/sources/logos/codeur.png" width="20" alt=""> | Codeur.com | Small projects posted by French clients |

Each can be switched off or tuned on the Sources page; a new one is a module of its own ([add a source](docs/sources.md#add-a-source)). IndiJobHunter is not affiliated with any of them.

## 🧭 How it works

A run is a [LangGraph](https://github.com/langchain-ai/langgraph) workflow, one node per stage. The models never choose the steps, so each stage's cost is known:

1. **Learn from your triage** (`summarize_triage`): a model sums up what you recently kept and dismissed, a hint for scoring.
2. **Plan** (`plan_collection`): memory tells each source where to pick up.
3. **Collect** (`collect_offers`): every source at once; one that fails does not stop the others.
4. **Filter for free** (`pre_filter_offers`): offers already seen and duplicates are dropped, then those your rules exclude from what the sources state.
5. **Analyse each offer on its own** (`analyse_offer`), without waiting for the others:
   - **rate its relevance** (`rate_relevance`): a light model drops the off-topic offers;
   - **complete the offer** (`fetch_offer_details`) with what its listing lacks;
   - **qualify it** (`qualify_offer`): a model extracts the facts, your rules apply to them, and another scores the offer out of 100 on four criteria, each with its reason. A qualified offer shows in the inbox at once.
6. **Emit** (`emit_and_commit`): the results go to the outputs, then memory records what was seen.

## 🧱 Architecture

One Docker Compose file runs the app, on a laptop or a server:

- **`web`**: the React interface behind nginx, the only published port.
- **`api`**: a FastAPI API for one user, behind the app's password; it runs the graph and sets up its schema.
- **`db`**: Postgres: offers, settings, memory and the runs' checkpoints.

A CLI runs the core on files, for development. Sources, outputs, models and memory plug in by configuration. The whole system: [diagram](docs/architecture.svg).

| Part | Built with |
|---|---|
| Run | Python 3.12, LangGraph, LangChain, Pydantic |
| Models | OpenRouter, one model per step; optional traces in LangSmith |
| API | FastAPI, Postgres (psycopg, LangGraph's Postgres checkpointer and store), Typst |
| Interface | React, TypeScript, Vite, TanStack Query, Tailwind CSS, shadcn/ui, Tiptap |
| CLI | Typer |

## 🚀 Quick start

You need [Docker](https://docs.docker.com/get-started/get-docker/) with Compose, and your own [OpenRouter](https://openrouter.ai/keys) key:

```bash
git clone https://github.com/Bptmn/IndiJobHunter.git && cd IndiJobHunter
git checkout "$(git describe --tags --abbrev=0 --match 'v*')"
./start.sh
```

This runs the latest release. `start.sh` asks for your key, writes `.env` with generated passwords, starts everything and opens the app: sign in with the password from `.env`, then import your LinkedIn profile. `./stop.sh` stops it; the database lives in a Docker volume, outside the folder ([more](docs/deployment.md#where-the-data-lives)).

> [!TIP]
> No proxy is needed on your own computer. On a server, or a cloud machine an AI assistant set up, some sites may refuse or slow down a data centre's address: set `HTTP_PROXY` to a residential proxy ([deployment](docs/deployment.md#the-variables)).

## 🔒 Security

- **One password**, 15 characters at least (`./start.sh` draws one): it opens a 30-day session in a cookie no script can read and no other page can act with; sign-ins are rate-limited.
- **Only you reach it**: only the interface is published, on `127.0.0.1` on a laptop or behind your HTTPS proxy on a server.
- **Secrets in the environment**: `.env` or your deployment's variables, never the repository, the browser or the logs.
- **Models asked to keep nothing**: every call asks for providers that neither keep nor train on it; LangSmith tracing is off by default ([privacy](docs/privacy.md)).
- **Offer text is untrusted**: delimited in the prompts as data, and shown without HTML.
- **Hardened containers**: the API and the interface run unprivileged, on read-only filesystems, behind strict security headers.

Every measure: [security](docs/security.md). Report a vulnerability privately: [SECURITY.md](SECURITY.md).

## 📚 Documentation

Start with the guide; the other pages are exhaustive on purpose, for the AI agents.

| Doc | Contents |
|---|---|
| [`docs/README.md`](docs/README.md) | The guide: each part explained, with its choices |
| [`docs/index.md`](docs/index.md) | The agents' map: every page and the code's layout |
| [`docs/run-graph.md`](docs/run-graph.md) | The run's steps · the filters · relevance, extraction and score |
| [`docs/sources.md`](docs/sources.md) | How each site is read · adding a source |
| [`docs/models-and-costs.md`](docs/models-and-costs.md) | Models · prompts · costs · traces · how the models were chosen |
| [`docs/interface.md`](docs/interface.md) | The pages · design rules · texts |
| [`docs/deployment.md`](docs/deployment.md) | The compose file · its variables · updates and backups · a server |
| [`docs/cli.md`](docs/cli.md) | The commands, for development |
| [`docs/decisions.md`](docs/decisions.md) | Each lasting choice and its reason |
| [`LICENSE`](LICENSE) | MIT; cities from [GeoNames](https://www.geonames.org), CC BY 4.0 |

## 📝 Disclaimer

The sources read what job sites show visitors, with pauses between requests, imitating a browser where a site refuses other clients (Upwork). Some sites' terms forbid automated collection, LinkedIn's among them; the sources read them anyway. A personal, non-commercial tool: whoever runs it is responsible for how it is used ([sources](docs/sources.md)).

## 👋 Author

**Baptiste Veyrard**, Freelance Automation & AI Engineer: LLM agents and workflows, from the first prototype to production.

I built IndiJobHunter with [Claude Code](https://claude.com/claude-code) used as a team of coding agents (hence the `claude/…` branches and [`AGENTS.md`](AGENTS.md) / [`CLAUDE.md`](CLAUDE.md) at the root), framed by written rules, CI on every change, over 2,000 tests and a [model benchmark](docs/models-and-costs.md#model-benchmark) ([how](docs/agents.md)).

Available for freelance LLM and automation projects: [contact me on LinkedIn](https://www.linkedin.com/in/baptiste-veyrard-6315a5a0/) · [GitHub](https://github.com/Bptmn)
