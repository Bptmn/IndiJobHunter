# MCP server

`indijobhunter mcp` runs the app's search on the user's own machine for an AI client (Claude
Code, Codex, Claude Desktop), over stdio: the same graph, steps, prompts and code filters as the
app's runs, its AI steps answered by the client's own model instead of models the app pays for
through OpenRouter. No database, no Docker, no account, no key.

## What it offers beside a model's own search

- **The sources' modules**: each site read through its API or pages with precise keywords, as
  the app's runs do ([sources](sources.md)), not a web search.
- **The funnel**: the run graph's steps in their order ([run graph](run-graph.md)), with the code
  filters before and after the AI's.
- **Code and AI together**: the AI rates relevance, reads the facts of the text and rates the
  criteria; code deduplicates, excludes on the facts and weighs the score.
- **A score on constant criteria**: the app's criteria and weights, the same at every search
  (`analysis/criteria.py`). The ratings come from the client's model: two searches compare as
  long as it stays the same.
- **A memory**: an offer judged on an earlier day, or listed by several sites, is judged once.

## Installing it

| Client | How |
|---|---|
| Claude Code | `/plugin install indijobhunter --marketplace Bptmn/IndiJobHunter` (2.1.275 or later; before, `/plugin marketplace add Bptmn/IndiJobHunter`, then `/plugin install indijobhunter@indijobhunter`): the server, the judging agents and the `daily-search` skill. |
| Codex, the ChatGPT desktop app's Codex chats | `codex mcp add indijobhunter -- uvx --from git+https://github.com/Bptmn/IndiJobHunter@v0.5.0 indijobhunter mcp` (the latest release); set `tool_timeout_sec = 60` or more for it. |
| Claude Desktop | Settings, Developer, Edit Config: the same command under `mcpServers` in `claude_desktop_config.json`. |
| Claude and ChatGPT on the web or a phone | Not supported: they reach only remote servers, and this one runs on the user's machine. |

`uvx` (from [uv](https://docs.astral.sh/uv/)) installs Python and the package on first use, which
takes a minute or two (the package's dependencies); a client that times its servers' start (Claude
Code's `MCP_TIMEOUT`, Codex's `startup_timeout_sec`) may need to be started again once, or the
package installed beforehand with `uvx --from git+https://github.com/Bptmn/IndiJobHunter@v0.5.0
indijobhunter --help`. The plugin names the release it installs; a new release moves its version,
which Claude Code's `/plugin update` follows.

The search runs on the user's machine: a scheduled task of the client (Claude Code's desktop
scheduled tasks, Codex's) runs it only while the machine is awake and the client open.

## The tools

All named `indijobhunter_*`, with their annotations (read-only, idempotent, open-world for the
one that reads the sites).

| Tool | What it does |
|---|---|
| `get_setup` | The questions left, in order, each with the fields it fills and why it is not answered; what is saved; the sites offered. `ready` once a search can start. |
| `find_city` | A city's id for the home area, by its name. |
| `save_profile` | The profile, the app's `Profile` model as its input, checked as the app checks it, and the questions the user answered for it (`answered`). |
| `save_search` | The keywords (10 at most) and the sites, each read as the app reads it; refused before the profile. |
| `start_search` | Starts the search of the last 24 hours, refused until the setup is done. |
| `get_judgements` | A batch of the judgements the search asks for, waiting up to 25 s for one. |
| `submit_judgements` | A batch's answers, each checked against its step's schema. |
| `get_search_status` | The state, each site's count, the offers judged, the judgements waiting by step. |
| `stop_search` | Stops it: nothing recorded, so a search started again within the day reads the same offers. |
| `get_report` | The report, in pages of offers, waiting up to 25 s for a search going. |

A tool's error (a setup not finished, a refused field) comes back as a tool error whose text says
what to do. The waits stay under 25 seconds, below Codex's default tool timeout of 60.

## The setup

The app's onboarding, imposed by the server: `start_search` refuses until `get_setup` has no
question left (`mcp_server/setup.py`, `SETUP_QUESTIONS`, `setup_problems`). The questions, in
order:

1. **Identity**: the user pastes their LinkedIn profile's text, the content of its PDF export or
   their CV, and the model fills the identity. A LinkedIn address alone is not fetched: LinkedIn's
   `robots.txt` disallows every agent (`User-agent: *`, `Disallow: /`, read on 2026-12-30).
2. **What they look for** (`looking_for`).
3. **What they avoid** (`avoid`) and the title words that rule an offer out (`title_exclusions`).
4. **Work mode and places**: the modes accepted, the countries or regions (5 at most), the
   country they live in, and the home area for hybrid or onsite work.
5. **Conditions**: contracts, durations, the lowest daily rate and project budget.
6. **Keywords**, proposed by the model from the profile, changed by the user.
7. **Sites**: every site proposed, as the app searches them all by default; the user keeps those
   they choose ([sources](sources.md)).

The checks are the app's: the `Profile` model and `check_profile_for_a_run`. A profile's question
counts as answered only once `save_profile` names it in `answered` (kept in `setup.json`): a
valid profile may hold the defaults of questions never asked, so the first save, of the identity
alone, leaves the others listed. The server cannot tell an answer from a guess, so the questions
and the tools' descriptions tell the model to fill only what the user said.

A file saved by a version whose fields differ is asked for again rather than deleted: a profile
the models no longer read lists the identity question, and `get_setup` shows it as not saved.

## A search

`mcp_server/search.py` runs `run_watch_pass_with_parameters` in a thread of the server's
process, one search at a time:

- **The window only**: every source reads the last 24 hours, whatever it read before
  (`RunOptions.window_only`, `lookback_days=1`): a day missed is not read back.
- **Each site read as the app reads it** ([volume](#volume)). No other cap: an offer the code
  keeps is judged, none waits for the next day.
- **The memory** of the offers seen, in `memory.sqlite` (LangGraph's `SqliteStore`,
  `open_sqlite_store`): an offer judged on an earlier day is set aside, as in the app's runs
  ([memory](memory.md)). No checkpoint: a search cut short records nothing, and a search started
  again reads its offers while they are within its 24 hours.
- **No retry**: the app's runs read again what a failed source or an offer in error missed,
  through the sources' cursors; a search here reads its own window only, so a source that failed
  or an offer not judged is read again only by a search started within the day.
- **No triage summary**: there is no inbox to learn from, as in a CLI run.
- **The folder's lock**: a second conversation on the same folder cannot search at the same time
  (POSIX systems).

## The judgements

`llm/delegated.py`: `DelegatedLLMClient` is the run's `LLMClient`, and each call of a step
becomes a judgement in a `JudgementQueue`, its thread waiting for the answer as it would for a
model:

- **A batch** holds the judgements of one step that share their instructions (a prompt's system
  part, the same for every call of a step in a run), sent once, then each one's own part:
  `MAX_BATCH_ITEMS` (15) at most, about `MAX_BATCH_CHARS` (28,000) characters, under the 10,000
  tokens past which Claude Code warns of a large result and the 25,000 past which it saves it to
  a file.
- **The answer schema** is the step's own Pydantic model (`model_json_schema`); an answer that
  does not fit is refused with the field's problem, to correct in the same batch.
- **The lease**: a batch is its worker's for `LEASE_SECONDS` (5 minutes), then goes back to the
  queue; a judgement given out `MAX_CLAIMS` (3) times without an answer, or waiting
  `ANSWER_TIMEOUT_SECONDS` (30 minutes), fails as a model call that never answered, and its offer
  is in error, judged again only by a search whose 24 hours still hold it.
- **Several workers at once**: the graph keeps up to 32 calls going (`MAX_CONCURRENCY`), so
  several workers find work while the offers' ways go. A worker of its own context re-reads only
  its few batches, where one conversation answering every batch would re-read them all at each
  round.

## The workers

The Claude Code plugin (`plugins/indijobhunter/`, listed by the repository's
`.claude-plugin/marketplace.json`) holds, besides the server:

- **`relevance-judge`**, on Haiku: the relevance batches, the bulk of a search, for at most 5
  batches;
- **`offer-analyst`**, on the conversation's model: extraction, effort and score;
- **the `daily-search` skill**: the setup, the search, 3 relevance judges and 2 analysts started
  at once, more while judgements wait, then the report shown as it is;
- **a hook** (`hooks/hooks.json`): it refuses `get_judgements` and `submit_judgements` in the
  main conversation, which Claude Code tells from a subagent by the `agent_id` it gives a hook
  only inside one, and names the agents to start instead.

A client without subagents (Claude Desktop's chat) answers the batches in the conversation
itself, as the server's instructions say. Where it can start them, the answer of
`start_search` says again to delegate, at the moment it matters: a conversation that skips the
skill reads only the instructions, which a light model may pass over (the second trial below);
in Claude Code the hook leaves it no other way. Codex's subagents inherit its MCP servers and may use
a lighter model (`agents.default_subagent_model`); the project has no Codex plugin, so a Codex
conversation starts its workers itself.

## The report

`mcp_server/report.py`, Markdown laid out by code, the same every day:

1. a title with the day, the window and the keywords;
2. **Sites**: each one's offers read and kept, or failed; a site that stopped before the end of
   its window (`RunSummary.truncated_sources`: a refusal, or its page limit) is marked and named
   below the table;
3. **Keywords**: what each keyword found and kept, all sites together, to tell one that finds
   nothing;
4. **Funnel**: collected, merged, already judged, then each step's exclusions with their reasons
   (the `console` output's words), the offers in error, the offers kept;
5. **Offers kept, best first**, `OFFERS_PER_PAGE` (10) a page: the same card for each (title and
   score, client and sites, pay, work mode, duration, place, published, why, the criteria's
   ratings, what the offer leaves unstated, links).

Every text from an offer is put on one line, cut and its Markdown escaped
(`third_party_text`), so it cannot pass for the report's own words. The tool's description and
the server's instructions ask the model to show the report as it is; a client may still reword
it.

## Where it keeps its data

One folder, `INDIJOBHUNTER_HOME` (`~/.indijobhunter` by default), created with mode 700 (a folder
the user names that exists is left as it is), its files written with mode 600:

| File | What it holds |
|---|---|
| `mcp.profile.yaml`, `mcp.keywords.yaml`, `settings.yaml` | The profile, its keywords and the settings, in the CLI's formats ([parameters](parameters.md)), through `FileParameterStore`. |
| `memory.sqlite` | The memory of the offers seen, under the profile's key `mcp`. |
| `setup.json` | The profile's questions the user answered. |
| `last-search.json` | The last search's result (`RunResult`), which `get_report` reads; one of an older shape is left aside. |
| `search.lock` | The lock a search holds. |

Nothing leaves the machine but the sources' requests, and the offers' text the client sends to its
own model, under its own terms ([privacy](privacy.md)).

## Volume

The client's model is what bounds a search, not the protocol (whose stdio transport sets no size)
nor the server: each offer past the code filters costs a relevance answer, each relevant one an
extraction and a score. Each site reads its day as in the app, a few hundred offers for ten
keywords, most set aside by code; the subagents keep them out of the conversation's context, and
a broad profile costs more of the user's plan, which they narrow with fewer or sharper keywords
([the trials](#a-trial)). A first page per search, tried first, held a day to a quarter of the
app's offers and left LinkedIn's and Collective's bulk out.

From a home address, without a session or a proxy, LinkedIn serves only some of its guest
searches, at random ([measured](sources.md#from-a-home-address)): a refused search loses its
keyword, the next ones are still asked, and the report marks LinkedIn as stopped early. Its
signed-in search, with the user's session, is the app's way past it; the server reads no `.env`,
so it has none.

## A trial

On 2026-12-30 a search ran through the real stdio server on a Mac, from a synthetic profile (an
AI engineer near Lyon, remote or hybrid, four keywords: `IA`, `LLM`, `RAG`, `Python IA`) on six
sites, LinkedIn and Upwork off. Claude Code subagents answered its judgements through the tools,
as the plugin's agents do: Haiku for relevance, Sonnet for the other steps.

- **The funnel**: 91 offers collected, 5 merged, 49 set aside by code (46 on the work mode or the
  place), 37 rated by the AI, 32 judged off-topic, 2 set aside on the facts read, 3 kept.
- **The judgements**: 47, in 13 batches of 1 to 15; none refused, none failed. The largest batch
  was 35,394 characters, which led to the cap of 28,000; the report, 3,066.
- **The time**: 11 minutes from start to report, about 5 of them a batch that a worker took and
  never answered, until its lease ended. That led to the 5-minute lease and to the agents' rule
  never to take a batch before submitting the last.
- **The client's side**: each worker held about 100,000 tokens of context by its end, its own
  instructions included; six workers, so some 600,000 tokens of the user's plan for a day of
  37 offers rated.

A second trial, on 2026-12-31, ran through a local plugin whose server ran from a checkout,
from a real profile, the conversation on Haiku, all eight sites on. The model went to the tools
without the `daily-search` skill and answered every batch itself:

- **The funnel**: 145 offers collected, 85 set aside by code, 59 rated by the AI, 19 kept.
- **The time**: under 6 minutes from start to report, 21 batches answered in the conversation.
- **The client's side**: the conversation read some 17 million tokens from its cache and was
  compacted once, as each batch's offers stayed in its context. That led to the delegation said
  again in `start_search`'s answer, and to the plugin's hook.
- **The setup**: the model asked every question at once, then filled the countries the user had
  not answered; and saving the sites before the profile failed with no message. That led to the
  instructions' rule to ask again for a part left open, and to a refusal that names the profile.
