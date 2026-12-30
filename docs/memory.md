# Memory

What the runs of a profile remember from one run to the next: LangGraph's store; where they are stored is a choice of the assembly. The words are those of the [glossary](codebase.md#glossary).

## Memory and checkpoints

Memory (the store) lasts from one run to the next; it is given to the graph when it is compiled (`graph.compile(store=...)`), never created by the steps, which reach it through `runtime.store`, behind the `Memory` facade. A run's checkpoints are another thing: they last only while the run goes, so that a run a restart cut short is taken up where it was, and go when it ends ([pausing and resuming](run-graph.md#pausing-and-resuming)). They exist only for the API's runs, whose memory is in the API's database beside them; a CLI run keeps its memory in RAM for its length only, so one that stops (an error, Ctrl+C: [CLI](cli.md#run)) leaves nothing behind, and the next starts from scratch as every CLI run does.

Practices followed:

1. **One store, organised by profile.** Every item lives under a namespace that starts with the profile's key, for example `(profile_key, "seen_offers")`, and each step reads only what it needs.
2. **Only the non-parallel steps touch memory** (`summarize_triage`, `plan_collection`, `pre_filter_offers`, `emit_and_commit`). Branches started with `Send` only call sources and LLMs, so they never race on the store, and every list built from parallel results is sorted first.
3. **Memory is committed last.** Output modules run first: if one fails, nothing is committed and the next run redoes the work (at-least-once delivery). An offer whose LLM step failed is not recorded as seen and its source's cursor stops just before it, so it is retried, while it is less than a week old: no run reads further back (`MAX_LOOKBACK_DAYS`, [costs](models-and-costs.md#costs)).
4. **A CLI run's memory lasts the run.** It is an `InMemoryStore`, dropped at the end of the run. The core does not change: no offer is known, every source reads the last day, and nothing is kept.
5. **Storage is a choice of the assembly.** The API's runs keep memory in the API's database, with `PostgresStore` (shipped by LangGraph); a CLI run, which has no database, in RAM. The core only sees the interfaces.

When the shape of what memory holds changes, a migration rewrites its records in every install's database, as `0003` did; a change too costly to rewrite may empty it instead, which the runs rebuild for about the cost of a first run ([decision](decisions.md#what-an-update-does-to-an-installs-data)).

## What memory holds

Every item is under a namespace that starts with the profile's key (`RunParameters.profile_key`): the profile file's name for a CLI run (`me` for `profiles/me.profile.yaml`), the constant `profile` (`PROFILE_KEY`) when the parameters come from the database, which holds one profile. The `Memory` facade (`memory.py`) is the only way the steps reach the store:

- **Offers seen** (`seen_offers`), with their deduplication keys, each indexed in `seen_keys`, and, for the similar-title rule, their title, company and dates ([deduplication](run-graph.md#deduplication)); an offer a run excluded keeps the fingerprint of the profile that excluded it (`excluded_under`, `Profile.fingerprint`, a hash of the whole profile, as the filters, the relevance and the score read every part of it; the lists that are sets in meaning, such as the work modes and the countries, in any order), and a qualified one none. An offer is seen again when a copy under another key merges into it; an item fetched again under its own id is only counted as already seen. Under another profile, an excluded offer counts as unknown: the run judges it again from the start ([pre-filter](run-graph.md#the-steps)), and a record written again under the same id keeps its keys, sources and first sighting; a copy brought back without the offer it merged into (its source failed, or dated it anew) is judged under its own id, and the former record waits to be forgotten. A qualified offer stays known, as the inbox holds it. An offer not seen for 30 days (`SEEN_OFFERS_RETENTION_DAYS`, `domain/output.py`) is forgotten at the end of a run, with the keys that still point to it: the inbox shows offers of the last 30 days at most, and memory stays the size of that window instead of growing with every run. A source lists again only what it published or updated after its cursor, so a forgotten offer comes back only if its site dates it anew.
- **Source cursors** (`source_cursors`): where each source picks up on the next run.
- **What each source last read its whole window with** (`collected_with`, one item per source): the profile's fingerprint, and the keywords of a source that searches by keyword. When the run's profile differs from a source's, that source reads its lookback window again, so the offers the former profile excluded come back to be judged again; so does a keyword source when the run's keywords differ from its own ([parameters](parameters.md#the-search-keywords)). A source left out of a run (switched off, or not in `--source`) keeps its own, so it catches up once it is back. A source that failed, stopped early or left an offer in error keeps the old ones too, and reads its window again next time.
- **The last summary of the user's triage** (`triage_summary`), with the fingerprint of what it was drawn from (the decisions, the profile, the prompt): the next run reuses it while that fingerprint is the same, and pays for a new one when the decisions of the window or the profile changed ([the summary](run-graph.md#the-summary-of-the-triage)). Written by `emit_and_commit`, never by a dry run.

## Storage

| Backend | Chosen by | Memory | Used by |
|---|---|---|---|
| Postgres | the API, always | `PostgresStore` in the API's database, schema `langgraph` ([database](database.md#schemas-and-tables)) | the API's runs |
| SQLite | the MCP server, always | LangGraph's `SqliteStore` in `memory.sqlite`, in the server's folder ([MCP server](mcp-server.md#where-it-keeps-its-data)) | the MCP server's searches, under the profile's key `mcp` |
| In RAM | every CLI run | `InMemoryStore`, dropped at the end | CLI runs: a live check, the review of excluded offers |

`memory_backends.py` builds them: `open_database_store` for the API's runs (`RunOptions.memory_in_database`, which the API sets on each of its runs), `open_sqlite_store` for the MCP server's, which it passes as the run's store; the assembly gives a CLI run an `InMemoryStore`. So memory sits beside the checkpoints and the offers: a run cut short is taken up at the next start, and a database deleted loses memory with the offers it remembers, the next run reading the last day again, and deleting offers from the Settings page forgets them with every source's cursor, the whole memory once no offer is left ([deleting offers](database.md#deleting-offers)). A run of the API holds an advisory lock on its memory key while it goes, so a run taken up by a new process waits until the process it comes from lets it go.
