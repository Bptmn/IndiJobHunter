# CLI

The command line runs the core on one machine with no database, for the developers and the agents who work on the project: the parameters are files, the memory lasts only the run, the results are JSON files and the console. A user runs the app, from the compose file ([deployment](deployment.md)), which `api` serves ([why](decisions.md#the-cli-is-a-developers-tool)). Every command but `api` and `openapi` reads its parameters through `FileParameterStore`, the files' origin of the parameters ([parameters](parameters.md)). Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/); the commands that call a model use your own OpenRouter key.

## Working from the checkout

The parameters are plain YAML files, written by hand:

1. Copy `.env.example` to a `.env` only you can read, `(umask 077 && cp .env.example .env)`, and set `OPENROUTER_API_KEY`. `.env` is read from the folder the command runs in (or a folder above it).
2. Copy `settings.example.yaml` to `settings.yaml`: it holds only what differs from the defaults of the code ([settings](parameters.md#the-clis-file)).
3. Copy `profiles/example.profile.yaml` to `profiles/me.profile.yaml` and describe the profile; `keywords --generate` proposes its keywords and writes them beside it, to `profiles/me.keywords.yaml` ([the search keywords](parameters.md#the-search-keywords)).
4. `validate` reports every problem of the files at once, with the path of each faulty key; `run --limit 5` checks a change on the real sites at a small cost.

```bash
uv run indijobhunter validate --profile profiles/me.profile.yaml --settings settings.yaml
uv run indijobhunter run --profile profiles/me.profile.yaml --settings settings.yaml --limit 5
```

On macOS, a clone in a folder iCloud Drive syncs (the Desktop and Documents, when its "Desktop & Documents Folders" is on) fails with `ModuleNotFoundError: No module named 'indijobhunter'`: iCloud marks the virtual environment's files hidden, and Python skips a hidden `.pth` file, the one that points it to the project's code (seen on 2026-11-27 with Python 3.12.13). Clone it elsewhere, such as your home folder; a clone moved there needs `rm -rf .venv` first, as the environment holds the old path. The project cannot avoid it itself: uv takes the environment's folder and a non-editable install only from environment variables (`UV_PROJECT_ENVIRONMENT`, `UV_NO_EDITABLE`). The whole app, `./start.sh`, works there: Docker reads the files whatever their flags.

## `run`

One run of the [run graph](run-graph.md): collect, filter, qualify, emit. It starts from scratch and keeps nothing: its memory is in RAM, dropped when it ends ([memory](memory.md#storage)), so every source reads the last day (`DEFAULT_LOOKBACK_DAYS`, a run having no option to read further back) and the next run analyses the same offers again; remembering what was seen, day after day, is the app's.

| Option | Effect |
|---|---|
| `--limit N` | Send at most N new offers, the newest, to the LLM steps (a dry run: its offers come with its result only). |
| `--source <name>` | Only this source (repeatable); a source the settings do not know or switch off is refused. |

Each run prints its steps as they go, for a person to read: a blank line and a sign when a step starts, a few lines while a fan-out advances, one when it ends with what it found and how long it took; each source of the collection is named as it ends, with its offers; the steps of each offer's way show as one, analysing each offer, ending with how many it analysed, judged off-topic, found relevant and kept; the filtering says how many new offers go to the AI, "30 of the 210" in a limited run; the steps that tell a person nothing show nothing (the triage summary, which a CLI run has no inbox for, the planning and the writing); the requests a site refused for now or that failed a moment, which the client sends again, print nothing, as in the interface (LinkedIn asks a reader to slow down a few times a run, then serves it, and a warning each read as a source that does not work), a source that fails saying so; and any other warning shows marked under the step it happens in. Then a line for each offer as soon as it is qualified (not in a limited run, whose offers come with its result), then its result (the `console` output: the offers kept in a table, why the others went, what each keyword found, the cost), and writes its results to `output/<name>/runs/<run folder>/`, `<name>` the profile file's name ([outputs](outputs.md)). The exit code is 0 on success, 2 when a source failed, 1 on a configuration or run error, 130 when Ctrl+C stopped it. Ctrl+C stops a run as the interface's stop does (`cli/stopping.py`): what is going ends (a source at its next request, each offer its current step), nothing else starts, and the run writes nothing, saying what its AI calls cost; once the run is writing its results, it ends when they are written, and keeps them. A second Ctrl+C quits at once, without waiting for what is going: what the run already wrote stays, each output file being replaced whole.

## The other commands

| Command | What it does |
|---|---|
| `validate` | Checks the profile, its keywords and the settings (laid over their defaults), and reports every problem at once ([parameters](parameters.md#validation)). |
| `keywords` | Shows the profile's keywords; `--generate` proposes a list from the profile (one LLM call, never traced) and writes its first 10, the most a file holds (the others printed), `--overwrite` replaces an existing file ([parameters](parameters.md#the-search-keywords)). |
| `collect-sample`, `benchmark-models` | The model benchmark: a sample of offers from the real sources, then each candidate model against a reference ([models and costs](models-and-costs.md#model-benchmark)). |
| `api` | Serves the HTTP API for the web interface, behind its address; needs the database and the app's password, and reads no settings file: its settings are in the database ([API](api.md)). |
| `mcp` | Serves the MCP server over stdio, for an AI client on this machine: its tools, its folder (`INDIJOBHUNTER_HOME`, `~/.indijobhunter`) and its logs on stderr; the one command that reads no `.env`, as a client starts it in whatever folder it works in ([MCP server](mcp-server.md)). |
| `openapi` | Writes the API's OpenAPI schema to `web/src/api/openapi.json` (`--out` for another file), from which the interface generates its types ([codebase](codebase.md#after-changing-the-api)). |

The API, the interface and the database are not needed for any command but `api`, which needs the database. The whole app, on a laptop or a server, is one compose file ([deployment](deployment.md)); `api` started by hand serves [working on the code](api.md#working-on-the-code).
