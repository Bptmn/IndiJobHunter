# Decisions

The lasting choices still in force, grouped by topic, each with its reason and, for the stack, the alternatives set aside. A choice is here when it has a lasting reason or an alternative set aside; how it works, and its measurements, are on the part's page, and its history in Git. A decision that changed is written as its latest form, dated by when it was taken and last changed.

## Scope and way of working

### A personal tool, shown in the open

*2026-10-25, last changed 2026-11-25.*

The project is a tool its author uses every day to find missions and to learn, and a showcase of its stack in the open; whoever installs it is its one user ([one user](#one-user-one-compose-file)). The whole stack is open source rather than a public core beside a private product, as showing everything proves command of the stack; MIT, the shortest common licence. Selling it would reopen LinkedIn's terms and the privacy duties owed to paying users, so its use stays personal and non-commercial.

The public repository starts from one commit: the private history holds no secret but shows the production hosts, a cloud project's id, an email address and a machine path, and rewriting a shared history means a forced push. What is one contributor's own beyond the code and its technical docs (their working rules, plans and notes) stays out of the tree, in files Git ignores ([built with agents](#how-the-project-is-built-with-agents)).

### One user, one compose file

*2026-11-24, last changed 2026-12-09.*

The app runs one way, for the person who installs it, beside the CLI for the developers. Two more ways to run it (`local-app` over the Supabase CLI's stack, a hosted version), each with its code, tests and docs, and demo accounts whose limits touched 77 files were set aside: they served visitors who never came, two of whom made one run each.

- **One user, the person who installs it**, with every right: no account, admin or limit, so no `user_id` in the schema, the API or memory.
- **An animation of the interface in the README** and a demo instance on synthetic data ([a demo instance](#a-demo-instance-on-synthetic-data-following-main)), rather than demo accounts that run, whose runs read three sources without the one that gives most offers and so showed the app at its worst. The animation's and the demo's offers are synthetic; a recording of a run in the terminal would show real offers of real companies.
- **One password of the app** ([the password](#one-password-of-the-app-a-session-in-a-cookie)), **Postgres alone** ([Postgres alone](#postgres-alone-its-schema-applied-by-the-api)) and **the settings in the database** ([one settings object](#one-settings-object-defaults-in-the-code)).
- **One Docker Compose file, built from the code**, the same on a laptop and on a server, the author's instance deployed from the same file as anyone's, so what the docs promise is what runs every day ([the compose file](#two-images-and-postgres-in-one-compose-file)). No image is published: each machine builds its own from the code it checked out, a release or `main`, with no registry to keep.
- **The CLI stays, for the developers and the agents** ([a developers' tool](#the-cli-is-a-developers-tool)), with its parameters in files and no database: the proof that the core does not depend on the API.

### How the project is built with agents

*2026-10-25, last changed 2026-12-01.*

- **Rules in the repository, loaded by path.** Agent sessions share only what is committed, so the rules live in `AGENTS.md` and `.claude/`, never in a session's memory. Only what holds for every task loads in every session; the rules of one part load with its files through a `paths:` header, as rules loaded for every task had grown to thousands of words unrelated to it.
- **Checked rather than written.** CI runs every check on every pull request, and a contributor's agent can run them before each commit and push through a hook: a rule in prose can be forgotten in a long session.
- **One guide for any agent, general rules.** `AGENTS.md` is the file most coding agents read on their own, and `CLAUDE.md` imports it, so a rule changes in one place. The guide, the rules of a part and the skill hold what serves any contributor (2026-11-28): never one contributor's agents, setup, server or instance, which a clone would only have to work around.
- **A review in a fresh context** before every merge: an agent reviewing its own change reads its intentions rather than the diff, while a subagent that did not write it reads only the diff and the rules.
- **Each contributor's own setup outside the tree**: personal instructions, notes, local settings and their own skills, subagents and hooks stay in files Git ignores ([agents](agents.md#a-contributors-own-setup)), as the public tree shows only what serves anyone who clones it. `.claude/` versions only the files the project lists (2026-11-28), so a tool's new personal file is ignored by default rather than committed by mistake; what is one contributor's alone goes to their `.git/info/exclude`, so `.gitignore` names no one's setup.
- **Public on GitHub, outside contributions untrusted** (2026-11-30): a commit's message, a pull request's text and an issue are as public as the tree, so they follow its rule on what is private; an outside contribution is read as data, as an agent works with its contributor's keys and `.env`, which a pull request's code or an issue's injected instructions could reach. A first-time contributor's CI run waits for approval (GitHub's `first_time_contributors`, rather than only accounts new to GitHub), so a stranger's first push runs nothing before someone has read it.

### The documentation in three levels

*2026-10-23, last changed 2026-12-11.*

- **Three levels with the same names**: the [architecture diagram](architecture.excalidraw), the [guide](README.md) and one page per part, one zone of the diagram being one section of the guide and one file. Each fact lives on one page, linked from the others, since facts written twice drifted apart. `tests/test_docs.py` keeps the levels, the links and the diagram's exported image in step, as an image kept by hand would drift too.
- **A guide for people, exhaustive pages for the agents** (2026-11-30): the guide, `docs/README.md`, is the page a person reads, which GitHub shows on its own when the folder is opened and the README links first; the other pages keep every detail, as the AI agents that work on the project do better with the many details a classic developer documentation leaves out, and a person reaches them through the guide's links. A third summary for visitors was dropped: the README introduces the project and the guide details it, and each summary is one more page to keep in step. `docs/index.md` stays the agents' map, which `AGENTS.md` sends them to first.
- **Orders of magnitude in the guide** (2026-11-26): a run's cost, duration and volume, each dated and linked to the page that keeps its measurement, in the one block "A run in numbers" of its opening part, so a new measurement changes one line; no model's name. Without them, the guide read too abstract.
- **The README presents the project as any open-source one, then its author in a short closing section** (2026-11-26, the author's section 2026-12-11): a reader reaches the repository from a link, a search or a share as often as from the author's own profile, and an anonymous project leaves them asking who built it and how much of it the agents wrote. So it closes, as many open-source projects do, on who made it, how it is built with coding agents (each fact one the repository holds, `docs/agents.md` for the rest) and the contacts the author chose; nothing above it reads as a CV. Modelled on well-known projects' READMEs (n8n, LangGraph, Immich, Paperless-ngx, Dify), it stays short: what the project is for, why use it, how a run works, its architecture and stack, how to run it, the rest in `docs/`. It shows a result before it asks for a key, since a visitor who must pay before seeing anything leaves: the interface's animation, on a laptop. A run's flow is a list, since GitHub shows a diagram at the README's width too small to read. It names no count that grows, such as the sources', so adding one changes only their table (the author's section gives the tests as a floor, "over 2,000", which stays true as they grow), and gives its cost as one example run, which a visitor reads at once where a range of exact costs asks them to work it out; each figure comes with its measurement ([no quality figure](#no-quality-figure-published-a-labelled-test-kept-internal)).

### The project's site, on GitHub Pages

*2026-12-08, last changed 2026-12-11.*

One page presents the project to a visitor who would not open a README, its first call to action the repository on GitHub, with the demo beside it ([the site](codebase.md#the-projects-site)).

- **On GitHub Pages, from the repository's own workflow**, rather than on a server: free for a public repository, served over HTTPS, published by the merge that changes it, and nothing to keep running. It is the project's page, not the app's, so an install never serves it.
- **Static, without a script**: HTML and CSS, its typeface served beside it and no request to another site, so its Content-Security-Policy admits only its own files. A framework or a site generator would bring dependencies and their updates for one page.
- **Its images copied at the build** from where the README takes them, so each lives once and the site never shows an old logo or animation.
- **The README's rules for its text**: the same steps, sources and example of a cost, each figure backed by its page in `docs/`, the steps and the sources checked against the code as the README's are.
- **The interface's look**: its colours, its typeface and its logo, so the page and the app read as one project.
- **A card about its author at the end** (2026-12-10): the site is the page shared outside GitHub, and a visitor who liked the project looks there for who built it and how to reach them, as the README's reader finds in its closing section. The card follows the closing call to action, its buttons outlined and smaller than the calls to action's, so the repository and the demo stay the page's calls at every width. It shows only the contacts the author chose, and no email address, which a static page without a script hands to the bots that collect them.
- **How the project is built, under its stack** (2026-12-11): a visitor sees the agents at the repository's first glance, its `claude/…` branches and its `AGENTS.md` and `CLAUDE.md`, so the site says it before they wonder, with what frames them: written rules, CI on every change, tests and a model benchmark, each card a fact the repository holds. The README says it in its author's section (`docs/agents.md` says the rest).

## The core

### A LangGraph workflow, not an agent

*2026-10-20, last changed 2026-11-26.*

The run is a fixed workflow: collect, deduplicate, filter, extract, score, emit. An agent choosing its own tools was set aside: its cost and behaviour would vary from one run to the next, where each step here has a known cost and a test. LangGraph rather than plain Python: its store, `Send` for the parallel branches and runtime context replace home-made equivalents, its streams follow a run live, and its traces reach LangSmith; the project is also a way to show it. Rules held since:

- `--limit` implies a dry run: a run that analysed only some of its new offers commits nothing, whatever its store.
- Memory is committed after the outputs succeed: delivery is at least once.
- Only non-parallel nodes touch memory; lists built from parallel results are sorted, so a run is reproducible.
- An offer whose LLM step failed is emitted as `offer_error`, not recorded as seen, and retried by the next run.
- Any other error in one offer's analysis, a bug, fails the run loudly rather than being caught for that offer (2026-11-26): a deterministic bug caught and retried would be paid again at every run. The cost is the work in flight, discarded.
- Similar titles merge only when the company is known on both sides, whatever their sources: an aggregator lists one mission twice, while two missions may share a title.

### One node per run stage, keywords out of the graph

*2026-10-22, last changed 2026-11-23.*

Each node is a stage one can name, with real work in it: no barrier node. The user's parameters (profile, keywords, sources, settings) are runtime context, not state, since no node changes them. Keywords are a parameter beside the profile: `keywords --generate` and the interface's button propose a list, and a run never calls an LLM for keywords, so a run's cost does not depend on a generation. A keyword refinement loop inside the run was removed: it measured keywords on one source only, for a complexity its results did not justify.

The steps that read the sites tell each source's progress, its collection and its detail pages, on LangGraph's `custom` stream, written by the nodes and never by a source, as a long collection otherwise showed nothing moving for many minutes.

### Each offer goes its own way

*2026-11-23.*

Once collected, each new offer goes its own way (relevance, its detail page when its site listed a summary, then qualification) in a graph of its own (`analyse_offer`), rather than three steps where every offer waited for the slowest page (a run measured on 2026-11-23 spent 1 minute 49 on relevance, then 8 minutes 37 on 131 LinkedIn pages read one at a time, then 1 minute 29 on qualification); it reaches the inbox as soon as its way ends. The collection still waits for every source, as duplicates span the sources and an LLM call on a copy would be paid twice. A site is asked for one page at a time, as LinkedIn refuses pages asked too close together and a source's page budget is shared by its pages. An offer's way keeps no checkpoints: after a restart, the offers whose way had not ended start again from their relevance, a light call each, rather than a checkpoint written at each step of every offer.

An offer already shown stays in the inbox when its run then stops, fails or is interrupted, and the next run analyses it again, the user's decision kept: removing it would take more code, and take back offers already paid for.

### A run survives a restart of the API

*2026-11-23.*

A run the API was running when it restarts is paused, then taken up by the next process from its checkpoints ([pausing and resuming](run-graph.md#pausing-and-resuming), [restarts](api.md#restarts)): the API redeploys on most merges, and a run cut by one was billed with nothing recorded; starting it again stays safe, memory being committed last, but bills it twice.

- **Set aside**: waiting for the run's end before stopping, which would hold a redeployment, the API down, for up to a run's length; a separate worker, which runs the core, so would restart as often.
- **The run's own pause signal, not LangGraph's drain** (`RunControl.request_drain`), which waits for every branch of a fan-out, hundreds of offers: the pause signal ends the run between two offers, and LangGraph keeps the branches that ended.
- **A source's reading ends with its run** (2026-11-27): the shared client looks at the stop and the pause before each request and during each wait, rather than each source at its own checkpoints, as a collection is one call minutes long (LinkedIn's signed-in search, 8 to 20 seconds between requests) and a stop waited for its end. It raises a `BaseException` of its own, so no module's `except Exception` reads past it ([sources](sources.md#the-contract)).
- **`PostgresSaver`, deleted at the end**: the shallow saver is deprecated, and a run's checkpoints hold about 20 times the offers' text.
- **No reader of an older shape**: a checkpoint whose `state_version`, sources, keywords or profile differ from the run's is never read; the run starts again under its id, as nothing of it was committed.
- **Only from checkpoints, only from an ended process**: a run recorded as going with no checkpoint is recorded interrupted, never billed twice, and the old container stops before the new one starts, so two processes never take up one run.
- **Each step saved before the next**: LangGraph's default writes a step's checkpoint while the next one runs, so a process killed after its grace period lost steps it had finished, billed again.
- **Its own trace**: LangSmith dates a trace from its first write, so the resumed part of a run goes on in a trace of its own, with the run's id in its metadata.

### Modules plugged in by configuration

*2026-10-23, last changed 2026-11-26.*

Sources, a model per step, outputs, memory backends and where the parameters come from (`ParameterStore`) are chosen by configuration, behind a registry or an interface, so the core runs alone from the command line on files or inside the API on a user's data, and knows neither. Outputs are optional; a run returns its result. The CLI reads its files through the files' `ParameterStore`, as the API reads the database's, so both entry points go through the same interface, and the CLI needs no database: its runs keep their memory in RAM for their length. The outputs registry, small, stays for the same reason: an alert by email or chat would plug into it.

### Vocabulary, layers and names

*2026-10-23.*

A [glossary](codebase.md#glossary) gives every part one name, used in code, docs and conversation, and the layer rules, checked on the imports by `tests/test_layers.py`, keep the core free of the entry points and of the database. Names say what they do (`fetch_offers`, `send_offers_to_analyse`, not `fetch` or `route`): the code is to be read by someone learning the project from it.

### One settings object, defaults in the code

*2026-11-07, last changed 2026-11-26.*

The settings are one object, `Settings`: the models, the sources, the thresholds, the daily run, the inbox, the time zone. The app has one user, so settings of an operator beside preferences of a user, each with its store, would split one person's choices in two.

- **Defaults in the code, only the changes stored**, laid over the defaults: a default improved in the code (a better model, a source's volume) reaches every install that kept it, where a full copy of the settings would freeze each install at the day it was written.
- **The API's in its database, set in the interface**, so an instance is tuned without a commit, a fork or a rebuild; the CLI keeps the same changes in a short `settings.yaml`.
- **Secrets stay in `.env`**, the keys and a LinkedIn session, so the settings can travel through the API; personal values (the report's addresses) are environment variables too.
- **Every option bounded**: a click on the Sources page sizes a run, so every number a source reads by (pages, results) has an upper bound beside its default, and a run reads back no further than memory remembers.
- **Changes, not the whole object**: the interface sends each change alone, laid over the settings in force, so a page never saves a default it merely showed (which would freeze it) nor undoes a change made meanwhile.
- **Constants for the rest**: values that never moved in any deployment (most sites' addresses and pauses, the models' temperature, the report's time, the retention) live beside the code they serve, as a setting nobody changes is one more thing to read and validate.

### The CLI is a developers' tool

*2026-11-07, last changed 2026-11-29.*

The CLI serves the developers and the agents who work on the project: a run on parameter files, with no database, to check a change on the real sites (`run --limit`, which keeps the models' cost small), to review the offers the filters exclude, which only its JSON output keeps, and to benchmark the models; `api` and `openapi` serve the app. A user runs the app, which one command starts ([`./start.sh`](#the-whole-app-starts-with-startsh)).

- **No guided set-up for a user** (2026-11-29). A guided first run in the terminal rebuilt the interface's onboarding (LinkedIn's PDF, what one looks for and avoids, the work modes, a home city, the countries, a rate, the keywords), so every change to the profile was made twice, and a newcomer's test from a fresh clone, on 2026-11-27, met 14 of its 22 problems on that path (a PDF dragged into the terminal, a folder iCloud syncs, a try that kept nothing). Its result showed the run, not the product around it (the inbox, the triage the score learns from, the history, the daily run), and the interface could not take in the profile it wrote. A reduced version, a LinkedIn profile then a run, was set aside: its search criteria would have been defaults the user never chose, so its result would have shown even less of what the app gives them.
- **A run keeps nothing** (2026-11-29): its memory is in RAM, dropped when it ends, so every run reads the sources' last day from scratch, and a live check never depends on a developer's earlier runs. A memory kept in a file served only someone running the CLI every day, which is the app's use.
- **Parameters in files, written by hand** from the commented examples, read through the same `ParameterStore` interface as the API's database ([modules plugged in](#modules-plugged-in-by-configuration)); `validate` reports every problem at once.
- **uv only**: one tool for Python and the locked dependencies.

### The MCP server

*2026-12-30.*

A second way to run the search, for someone who uses an AI client and wants no install, no key and no cost: `indijobhunter mcp`, on their own machine, the run graph unchanged, its AI steps answered by the client's own model ([mcp-server.md](mcp-server.md)).

- **The steps through tools, not the protocol's sampling.** Sampling, the protocol's way for a server to ask the client's model, is deprecated in its version of 2026-07-28 ("New implementations SHOULD NOT adopt it"), has no answer schema and asks the user to approve each call. A queue of judgements behind an `LLMClient` (`llm/delegated.py`) keeps every step, prompt and filter of the graph as they are, and any client with tools answers it.
- **Batches on a lease, for several workers.** A batch holds one step's calls under their shared instructions, sent once; a lease brings back what a worker left. One conversation answering every batch re-reads its whole history at each round; workers of their own context (a client's subagents) re-read only their few batches, and the relevance step, the bulk of a search, suits a light model.
- **The window only, each site read as in the app, no other limit.** A search reads the last 24 hours, whatever it read before: an offer days old has often found its freelancer, so a day missed is not read back. Each site reads its day as the app does: a first page per search held a trial to a quarter of the app's offers, LinkedIn's and Collective's bulk left out; no further cap, as one that left offers for the next day would judge them when they are older still. `RunOptions.limit`, a dry run, is the CLI's.
- **Files and SQLite, not Postgres.** The user's parameters are the CLI's YAML files and memory LangGraph's `SqliteStore`, in one folder of theirs: nothing to start, and the same files serve every client on the machine. [Postgres alone](#postgres-alone-its-schema-applied-by-the-api) stays the app's choice.
- **The onboarding imposed.** A search does not start until the setup's questions are answered, as the app's onboarding: a search on defaults the user never chose would show nothing of what the app gives them ([no guided set-up in the CLI](#the-cli-is-a-developers-tool)). A LinkedIn profile is pasted, never fetched: its `robots.txt` disallows every agent.
- **Every site proposed, as in the app**: LinkedIn and Upwork too, each read as the app reads it ([which sites](#which-sites-and-how-they-are-read)); a setup that left them off by default would have shown less than the app on the sites that bring most offers.
- **The report laid out by code**, the same every day, its offers' text escaped: the model is asked to show it as it is, which no server can enforce.
- **The plugin pins a release**: its server is the release its version names (`uvx --from git+...@v<version>`), and its version moves with each release, so a user updates from release to release as a self-hoster does ([an install's data](#what-an-update-does-to-an-installs-data)), never to whatever commit `main` stands at.
- **The folder's files follow the same policy, without migrations**: the profile and settings are the CLI's formats, read through the same models; a file an update can no longer read is not deleted but asked for again (the setup's questions it answered), the last search's result, rewritten by the next search, is left aside, and memory follows memory's own records ([memory](memory.md)).
- **The judgements in subagents, enforced where the client allows it.** A conversation that answers the batches itself holds every offer it rates: a trial's read some 17 million tokens and was compacted. The server's instructions and `start_search`'s answer ask for subagents; in Claude Code the plugin's hook refuses the judgement tools outside one (a tool call from a subagent carries an `agent_id`), as a model may skip both. A client without subagents answers them itself.
- **The setup counts a question answered only when the conversation says so** (`answered` in `save_profile`): a valid profile may hold the defaults of questions never asked, and the server cannot tell them from answers.

## Sources

### Sources as standalone modules

*2026-10-22, last changed 2026-12-11.*

Each source turns its site into a common format (`SourceFacts`) from the same `SearchRequest`, so the core holds no site knowledge, and declares its name and logo, so a new one changes neither the core nor the interface. `fetch_offers` reads result pages; `fetch_offer_details` reads a detail page only for new offers that passed the relevance filter, as reading every detail page spent a run's budget on offers already seen or off-topic. A site is analysed before its module is written, every parameter checked, since a guessed parameter fails silently. Offer text is kept as Markdown, links reduced to their text and markup dropped, so no markup of a site reaches the models or the browser. A source reads what a site shows its visitors, its `robots.txt` and terms left to whoever runs the app to weigh: the project is a personal, non-commercial tool that resells nothing, every source can be switched off, and reading what a site shows its visitors is the industry's practice.

### Which sites, and how they are read

*2026-10-21, last changed 2026-12-24.*

- **Sites that list missions without an account first** ([the sites](sources.md), [those left out](sources.md#platforms-not-covered)). A Gmail alerts source was dropped: it needed a Google Cloud OAuth client with restricted scopes, too heavy for another user to set up.
- **A site without a search is read in full.** When visitors get no search, as on Codeur.com's feed, the source keeps every new offer rather than matching the keywords itself: a site's clients may write a need in their own words, which whole-word matching misses, where job boards use the market's terms the keywords are chosen from ([measured](sources.md#codeurcom)). The title filter and the light relevance step choose among a few dozen offers a day.
- **A site that refuses other clients is read as a browser**, by the project's own code (a browser's TLS and HTTP fingerprints imitated, a stealth browser, residential proxies) or a paid scraping service: reading the web as the industry does is part of what the project shows, it resells nothing, and whoever runs it is responsible for how it is used. Code that imitates a browser lives only in its source's own module, with a client of its own, so the shared client, the source contract and the conformance kit stay the same for every source. All of it ships in the public repository: what it reads is shown to any visitor.
- **LinkedIn read though its terms forbid automated collection**: it supplies most offers, and the tool reads them for one person's own search and resells nothing, where large companies collect and resell its data. A signed-in account doing automated reads can be restricted, a risk the user takes for their own account; LinkedIn stays on by default, with a disclaimer in the README.
- **Upwork through its public listings, signed out**, rather than Upwork's API or MCP server, whose terms bind the user's freelancer account (no continuous monitoring, no agent ranking postings) and need an OAuth grant kept fresh for the runs. Every job is stated full remote, as the marketplace is remote work and its search states no work mode: the rare gig that wants days on site is the price of not checking each one, and a country limit the text states ("US only") is still filtered on. Where the client wants its freelancers is read from each job's own query once it passed the relevance filter (2026-12-22), one request a relevant job rather than one for each of the hundreds collected, and a place the client only prefers excludes as one it requires: a proposal to a client who prefers other countries or time zones costs Connects for little chance, and such offers take the user's time to read and sort. A place the code does not know sets no limit, so the filter never excludes on a part of what the client named; a region it knows stands for the code's own list of its countries (`domain/places.py`), which the site's own meaning of "Europe" or "Asia", not measured, may not match at their edges. The same request says whether the job is private or already filled (2026-12-24), which closes it to applications ([eliminatory decisions](#eliminatory-decisions-are-code)).

### HTTP_PROXY fallback for Cloudflare-blocked sources

*2026-11-25, last changed 2026-12-21.*

A site may refuse a server's data centre address where a residential one passes, as Cloudflare did for Upwork while the source imitated Safari ([how it works](sources.md#the-contract)).

- **One variable for any standard proxy**, `HTTP_PROXY` (the operator's own, its address in `.env`), rather than a proxy configured per source: the shared client reads it for every source but LinkedIn's signed-in search, whose session cookie never goes through a third party's address (a refusal there hands over to the guest search; 2026-11-26).
- **The proxy only after a refusal, by one rule for every source**: at once for a block (Cloudflare's check, HTTP 401 or 403), which no wait gets past; at the third refusal for now in a row (HTTP 429, a site's own status, a sign-in wall), after two waits, as a site that slows a reader down a few times a run serves it again a moment later, while a lasting limit on the address no longer fails the request; never for a 5xx, a failure no address avoids. So an install whose address is served pays no proxy traffic.
- **Only the sources use it**: a model call never goes through a proxy, as OpenRouter refuses no address and the calls carry offers, the profile and the key; LangChain's OpenRouter client, which would take an `HTTPS_PROXY` or `ALL_PROXY` from the environment, is built with the environment ignored ([the model client](models-and-costs.md#the-model-client)).
- **A client that switched stays on the proxy** for the rest of its run: going back to the direct address after each proxied request would cost a refused request for each page of a site that refuses the address for good.
- **A fresh proxy session when the site refuses the proxy's address**, once per request, for every source (the shared client and Upwork's own): a residential proxy's addresses are shared and some are already flagged. On 2026-11-29 Cloudflare checked the page Upwork's source then read its token from through the proxy too, failing the source for the run, where the same code had read 64 jobs through it the day before, and LinkedIn rate-limited the proxy's address seconds after that morning's switch. A new client opens new connections, which a rotating proxy serves from another address; once per request bounds the cost to one more refused answer, a small one, after which the usual rules apply. Upwork's search, whose token belongs to the refused session, is not sent again but fetches a token on the new one. A sticky session sends the second attempt from the address just refused.
- **Upwork's refused search is retried once**, with a fresh token on the session in use: a search sent with a token another session fetched was taken to be refused, though a token read through the proxy served the machine's address on 2026-12-20 ([measured](sources.md#the-fingerprint-measured)). The retry costs one token request, where giving up loses the source until the operator notices.

Upwork's source imitates `curl_cffi`'s `chrome` alias, its latest Chrome, rather than a pinned version (2026-12-19): Cloudflare checks a fingerprint it no longer trusts, as it began to check every Safari one, so the newest browser's is the likeliest to pass, and an update of `curl_cffi` brings it; a pinned one would age until refused. With it, a server's own address is served, so the proxy is a fallback for Upwork too ([measured](sources.md#the-fingerprint-measured)).

Upwork's source asks its visitor token from the address the site's own script asks it from, with an empty `POST`, rather than reading it from the cookie a page sets (2026-12-21). Cloudflare checks the site's pages more than its search and that address: from 2026-12-20 it checked every page from a server's address, whatever the fingerprint, and on 2026-12-21 through a rotating proxy too, which failed the source on both days, while the token's address answered the server's own address each time the request said where it came from (`Origin`, `Referer`), as the script's does; an hour later Cloudflare checked the server's address there too, and fresh proxy sessions got the token 10 times in 12, where they had got the page's none in 42. One small request a collection replaces a whole page, and nothing goes through the proxy while the address is served; a refused token request goes to the proxy by the shared rule, the searches with it ([measured](sources.md#the-visitor-token-measured)).

One Upwork module, through the proxy once refused, rather than a second module reading the same search through a paid Apify actor for an app on a server: two modules for one site, an Apify account, a bill per job, and one query per collection that lost the site's broadening of a one-term keyword ([the route, measured](sources.md#upwork)). That reading gave up the client's country, spend, payment verification, reviews and the applicant count, which the signed-out search does not serve and no filter read.

LinkedIn's guest client follows the same rule, rather than a rule of its own that sent its first refusal to the proxy: from a server, LinkedIn rate-limits the detail pages read after a signed-in collection, and waiting every refusal out took over a third of a production run ([measured](sources.md#linkedin)); two waits, of 15 and 60 seconds, then the proxy keep that time bounded, and spare the proxy the refusals a wait cures. A proxy that fails after such a switch hands back to the direct address and its waits, as the address was only slowed. The signed-in search keeps its pace, the account's protection.

### Collective.work through its search page's own API

*2026-11-26.*

The source sends the query the site's search page itself sends to the site's API, rather than reading the rendered page: the same offers as JSON at about a seventh of the weight, with no HTML to take apart nor build id, which changes at each of the site's releases ([measured](sources.md#its-search-api-measured)).

- **The site's `Origin` and `Referer`**, which the API requires, go with the source's honest user agent: two headers the site's page sends, not a browser's fingerprint.
- **No work mode sent**: the site filters on the modes it guesses for the offers it gathers, all of Free-Work's said on site, which a full-remote profile would lose; the pre-filter excludes the site's own offers on the mode they state.
- **The cursor less a day**: gathered offers are dated at their day's midnight, so the site's 24-hour window would miss those gathered after a run.
- **A cap in pages, not in offers kept**: the site pads a broad keyword with offers a freelance-only profile drops, so only pages bound the time and traffic, the most relevant read first. A capped search is not reported as truncated, as reading again by relevance would leave out the same offers.

### LinkedIn signed in whenever the user gives a session

*2026-11-10, last changed 2026-11-30.*

Signed in, each card of LinkedIn's search states the offer's work mode, which the pre-filter applies before any LLM call; the guest search shows none. LinkedIn reads only the words of the query now, no work-mode filter, so both searches send the same query and the session picks only the transport: signed in whenever the user gives one ([measured](sources.md#the-signed-in-search-measured)). Detail pages stay guest pages. A refusal hands over to the guest search, so an expired session costs the work modes, never the run. Each search reads its first page only: 120 cards in five places instead of 30 in one gave four times the offers for about as many qualified, in six times as long. Every place of the profile is searched, as a region's results are not its countries': the user bears the length of their own runs, and a profile names 5 places at most ([why](#a-runs-cost-bounded-by-its-caps)).

LinkedIn stays read by its own module rather than through a paid Apify actor, surveyed from 2026-11-10 to 23 ($1.68 billed in all): most actors read the guest search and turn the work-mode filter into a word of the query; the one that reads LinkedIn's own work mode passed the filter to LinkedIn's search, which no longer applies it, and charged each copy another keyword or place brought again (55 % of its items); at production's volume it would have cost about $1 a day, more than a run's models, for offers the signed-in search reads for nothing.

### A failed source runs again within its run

*2026-12-18.*

The failed sources of the latest run can run again from the banner and History, and that run's row takes what they found and cost, rather than a row of their own (the author's wish): History stays one line per run, its cost the day's. A source that fails keeps its cursor, so a run of it alone reads the window it missed, from its cursor or, with none, the window counted from the run's start, a week back at most as for any run; the rerun is the run graph over those sources, under the run's id (`RunOptions.rerun_of`), its summary added to the run's (`RunSummary.with_rerun`), the run's start, end and step durations kept, each rerun listed with its own (`reruns`).

- **The latest run that ran only, on the day it ended**: a later run read the source from its cursor, so an older run's window holds nothing left to read; a source switched off since is not read. An offer is dated by the end of the run that found it, which makes it new that day only and starts its archive clock: found by a rerun days later, it would be neither new nor, past the archive's delay, in the inbox at all. After that day, the next run reads the failed source from its cursor, so a rerun would only bring its offers sooner; a date of its own on each offer was set aside, a migration for that.
- **No migration**: what the rerun adds goes into the summary's JSON, as fields with their defaults (`reruns`, `lookback_days`), and the row's columns keep their meaning.
- **Not taken up after a restart**: the row stays `completed` while the rerun goes, so a restart cannot mistake it for a whole run to take up, which would read every source again; cut short, the rerun adds only an entry and what it spent, and its sources are offered again. Taking it up would need its sources on the row, a migration, for a run of a few minutes that merges wait for anyway.
- **Its own trace**: the run's trace has the run's id, as a resumed part has a trace of its own; an offer's link searches the project for a run with more than one trace.
- **Set aside**: a row of its own, linked to the run (`retry_of`), merged into one line when read: a migration, and a database saying something else than the interface; and a row of its own shown under the run, the fallback asked for only if the run's row could not take it.

### The collection window

*2026-10-21, last changed 2026-11-30.*

The product gathers each day's new offers. Each source restarts from its cursor, and cursors never move back: a run each day reads about a day, and a fixed window of 24 hours would instead lose the offers of a day without a run, of a source that failed, or published between two runs started at different hours (2026-11-30). A source with nothing read yet reads the last 24 hours, like a daily run: a week cost three times as much for missions mostly already taken. When the keywords change, the keyword sources read that window again, since offers matching only a new keyword may predate the cursor.

How far back the first run reads is chosen once, at the onboarding's last step, 1 to 7 days, beside a note that the cost grows with each day, and goes with that one run (`lookback_days` of `POST /runs`), never into the settings (2026-11-30). It was a setting, `first_run_lookback_days`, which also set the window a changed profile, new keywords or a source switched on later read again: one more thing to understand on the Settings page for a choice that matters once, when the user starts and knows none of the offers. Every other run reads the last day where a source has nothing read yet or reads its window again, a source switched on later and a CLI run included; a user who wants a deeper first run later starts again from zero.

When the profile changes, every source reads that window again and the offers the former profile excluded are judged again (2026-11-29): memory kept every excluded offer as seen for 30 days, so a change of the criteria reached new offers only. A test moved its home city some 500 km and its next run kept nothing, 141 of its 159 offers skipped as seen, the missions near the new city among them. Memory keeps, with each excluded offer, the fingerprint of the profile that excluded it, as the triage summary keeps the fingerprint of what it was drawn from; the fingerprint is the whole profile's, as the filters, the relevance and the score read every part. The cost is bounded by the window, the last day: the code filters are free and the models paid only for an offer that now passes. A qualified offer is never judged again: the inbox holds it.

No run reads further back than a week (`MAX_LOOKBACK_DAYS`, 2026-11-30), the first run's window included and a cursor weeks old after a pause of the runs: what a run collects stays bounded, so does its cost ([why](#a-runs-cost-bounded-by-its-caps)), and an offer published more than a week before is mostly a mission already taken.

### What a source states prevails over the text

*2026-10-26, last changed 2026-12-02.*

A site's fields, its location included, prevail over the offer's text: the site's location is usually the end client's, while the text often presents an intermediary. A work mode the site states is a fact the code filters on before any LLM call, and a value that allows remote and another mode is hybrid, never full remote: a full-remote profile must not receive a mission that wants days on site. Three exceptions: the language, which some sites give for themselves; the poster's free labels (`_label` facts) such as LinkedIn's "Full-time", which the text overrides: read as a contract, that label had dropped half the offers, nearly all of them missions; and the period of a pay. A site states an amount in the field its job types offer, and Upwork offers hourly and fixed-price jobs only, so a client paying $2,500 a month lists a fixed price of 2,500: the field holds the amount, never the period, which only the offer's text says. So a monthly pay the extraction reads makes the offer one paid by the month, its source's budget set aside, and the minimum daily rate reads it over 20 working days (a source's budget under the minimum budget is still excluded before any LLM call, the text unread: the check spares the model calls of the many small fixed prices, and a monthly pay that small pays a day under a usual freelance minimum); the fixed-price filter could not, as its model rightly counts no days for work paid per period, and let such an offer through. The amount itself stays the source's word: a daily or hourly rate the source states still replaces every rate read in the text, the monthly pay included. Where the source states no pay, the extraction reads the text's budget and monthly pay as numbers, as it reads its rates, and the filters apply to them. Where the source states nothing, the extraction reads what the offer implies, and **the model quotes, the code decides**: the extraction quotes the words, and code reads them under strict conditions, since a model told the rule in its prompt applied it to the source's location too. Silence is never read: four in ten full-remote offers of one site never mention remote, the site stating it in a field.

## Filters and analysis

### Eliminatory decisions are code

*2026-10-22, last changed 2026-12-24.*

An offer is excluded by rules in code, free, predictable and tested, before any LLM call when the facts allow; the LLMs extract facts and rate criteria, where a model's verdict would vary between calls.

- **Title words** exclude on the title alone, none by default. Keyword generation proposes some, never added without the user, and code drops any proposed word that would match a keyword, a skill or what the profile looks for, since a title word excludes without appeal.
- **Work modes are a choice** of full remote, hybrid and on site, not a count of days.
- **Contract types**: freelance is the product's positioning, but no prompt reads the accepted types (the relevance filter rates the work, never the contract, which code decides) and the criteria ask nothing a permanent job lacks, so another type is a setting, not a rewrite. The interface offers freelance only; a profile file can set any type.
- **Mission durations in three buckets** (under 2 months, 2 to under 6, 6 or more) rather than a minimum and a maximum in months: sites give ranges ("1 to 3 months"), and a range takes the bucket of its longest figure, so a mission that may last up to its top is not set aside as too short. The offer shows its duration in its own words when it is written in the interface's language, and its longest figure in that language when it is not (2026-12-11: "6 mois" in an English interface read as untranslated), the bucket only when it words none: what the user reads is what the offer says, in the language they read.
- **Time zones are a range of UTC offsets** the user can work in, compared in code with the range the extraction reads in the offer, widened by the overlap it asks for: one range holds both "UK or Gulf hours from Paris" and "four hours of overlap with New York". An offer that names no time zone is kept without a badge, since most name none.
- **An offer its source says is closed to applications** is excluded (2026-12-24): Upwork's search lists private jobs, which only the freelancers their client invites can open, and jobs already hired for every position, and either would cost the user the time to read and sort it, and Connects for a proposal that cannot land. Only what the site states closes it, never the text, and a job that opened no position says nothing.
- **An offer that leaves a requirement unstated** (contract, work mode, duration) is kept with a badge, and the inbox filters on "not stated". A score penalty would mix certainty into fit, and excluding would lose the many offers that state nothing.

### A mission that states no duration

*2026-12-23.*

A mission whose site and text state no duration is taken as long, 6 months or more, unless it is a fixed-price project: read in the inbox, the offers that said nothing of their length were long missions, often renewed, as time-and-materials work usually is, and a "not stated" choice held them apart from the long ones the user looks for. A fixed price pays for a scoped piece of work, whose length its price says more of than a default would, so its duration stays unknown. The assumption is one rule of code over the facts read (`_with_duration_assumed`, `analysis/extract.py`), never asked of the model; what could contradict it is read as a fact: a short mission named without a figure ("mission courte", "a few weeks") is one month. The assumption sorts the inbox, not the run: no filter excludes on it, as excluding would lose offers that state nothing ([unstated requirements](#eliminatory-decisions-are-code)), the score sees no duration, and the offer stays marked to check, its duration shown as assumed. The offers stored before were brought to it by a migration.

### Full time or part time

*2026-12-23.*

- **A workload in two buckets**, full time from 30 hours a week (3.75 days of 8 hours) and part time below, rather than a count of days: Upwork, which states it, splits its hourly jobs there ("More than 30 hrs/week"), and four days a week, as a time-and-materials mission often takes, then counts as full time. The extraction reads the days a week the text states (`days_a_week`), and code buckets them, as it does the months of a duration.
- **An inbox filter, not a criterion**: most offers state no workload (about one in five says it in its text: a regular expression over the 244 offers of an inbox on 2026-12-23), so a criterion that excludes would set aside little and could hide a good offer whose site says nothing.
- **No "time and materials or fixed price" choice of its own**: what tells them apart is already filtered on, the pay (a rate or a fixed price), the duration and now the workload, so a time-and-materials mission ("régie") is a long, full-time one paid by a rate.

### The countries where one can work

*2026-11-06, last changed 2026-11-29.*

- **The countries searched**, at least one: the sources search them, and an offer located abroad that does not say it is remote is excluded. An offer stating neither mode nor country is kept.
- **Hybrid and onsite work around one home city**, a city and a radius in km, filtered in code, rather than by country: the country is the right unit for remote work and the wrong one for a commute, except around Paris, where 59 to 67 % of the hybrid and onsite offers measured lay within 30 km (no other French city held more than 5 %); and one list of countries cannot say both "search remote offers in France, the UK and Europe" and "on site only near home". Hybrid and onsite stay, rather than a product for full remote only: they are most of the French freelance supply (Free-Work stated them on 68 of 74 offers over three days, Collective.work on 178 of its 181 own missions stating a mode). One area, not a list: one commutes from one home, and each city a source searched would cost run time and requests every day. The city is placed offline with GeoNames' cities of 15,000 people or more, which place most of what sites write ([measured](parameters.md#the-city-table)), a place that gives no city keeping the offer. Without full remote, the countries, the country one lives in and the time zones serve nothing: the sources search the home city's country, an offer that states no mode is judged by the area too (worked neither remote nor on site elsewhere), and the hours are those of the place.
- **LinkedIn searches the home area** of a profile that refuses full remote (2026-11-29), its city and the radius, rather than its country: a LinkedIn search keeps its first cards (30 by default), which a country's search spends mostly on offers the filter then drops (4 of the first 60 within the area of a regional city, against 16 of 16 in the search around it), so the run collected little it could keep. Its guest and signed-in searches both take the distance, and one search per keyword replaces the country's, at no cost in requests. Its price: LinkedIn's radius leaves out an offer placed only in the city's region, which the filter would keep as uncertain; on LinkedIn the first cards weigh more. Free-Work's radius is not sent: the source reads every offer of a keyword's window, so the filter loses nothing, while a radius loses the offers that name no city (about 40 % of Free-Work's). Nor Collective.work's: its radius is not measured, it would lose the same offers, and its search keeps a keyword's most relevant offers up to its page cap, which only its broadest keywords reach. A profile that accepts full remote too searches its countries alone, as a remote offer may be anywhere in them.
- **A site of remote work only is left out** of a run whose profile refuses full remote (`SourceSpec.remote_only`: Upwork, Himalayas): the filter would exclude each of its offers, after a collection that costs time, and for Upwork paid traffic.
- **The country one lives in is a setting of its own**, required: a remote offer reserved to residents of other countries is excluded. Where one would go on site and where one lives are different facts: with one setting for both, a profile searching Europe kept a remote offer for residents of Poland only. The extraction quotes the words that set the limit, checked in code, as a company's address read as a limit would exclude good offers.

### Pay in euros, dollars and pounds

*2026-11-13, last changed 2026-12-02.*

The profile's minimums are in euros, but missions are paid in euros, US dollars (Upwork, some remote boards) and pounds sterling (London contracts). So a source states its amounts in its site's currency (`SourceFacts.currency`), the extraction reads the currency of a rate in the text, and the minimum daily rate and the minimum fixed-price budget compare euro equivalents (`domain/money.py`):

- **Fixed rates, not live ones**: the European Central Bank's reference rates are kept in the code, as a threshold filter does not need the day's rate and a run reads no exchange service. They are updated when they drift by several percent.
- **An hourly rate counts over 8 hours**, Upwork's full-time week of 40 hours and the usual day of a French daily rate.
- **A monthly pay counts over 20 working days** (`WORKING_DAYS_PER_MONTH`), the usual reckoning of a freelance month, about 21.7 weekdays less holidays and days off. An employee's monthly salary is not compared: a gross salary pays the leave, contributions and days between missions a freelance's rate must cover, so a salary over 20 days would read as half a comparable rate and drop most salaried jobs under a freelance minimum. A monthly pay counts when the offer proposes a freelance contract or states none; an employment-only offer is left to the contract filter. A yearly salary and a weekly retainer are not turned into a daily rate.
- **Only a known top below the minimum excludes**; another currency is never converted nor excluded on its pay, and the amounts stay as stated in the inbox: only the filters convert.
- **A fixed price is held to the minimum daily rate over the days its work takes**, which a model counts from the offer's title and text, never from a site's duration label: a label such as "1 to 3 months" is a calendar window, not an effort, and the workload assumed over it decides the outcome ($3,000 over "1 to 3 months" is about $140 a day for one month full time, $35 a day for three, $700 a day for one day a week over a month). The minimum budget alone let through a large price for months of work. The model is given neither the price, the site's duration nor the profile, so it is not anchored on them and does not decide: code divides the price by its fewest days, and keeps an offer the model cannot count, as an unclear offer is kept. A pay criterion in the score was set aside: a weighted rating moves the score both ways, so for a low pay to exclude, pay would weigh half the score and lift a well-paid offer that fits badly, while an offer with a stated rate gets no bonus once over the minimum. A threshold of its own was set aside too: a price over days of work is a daily rate ([the filter](parameters.md#the-fixed-price-filter)).

### Relevance read on the full text whenever it is known

*2026-10-27, last changed 2026-11-20.*

An offer its source lists in full, as most sites do, is rated on its full text and its source's facts. An offer rated on a summary (a LinkedIn card is a title and a company) is rated again on its full text at the start of `qualify_offer`, with the same prompt, light model and threshold. Most offers that scored low had passed a rating on a card; raising the threshold would have dropped good offers instead, and the second call costs a small fraction of the extraction and score it saves. Rating an offer listed in full on its first 600 characters was dropped: they often hold only the poster's presentation of itself, before the work, and nothing read the offer again before the score. Reading every detail page before the first rating was set aside: hundreds of LinkedIn pages a run instead of the relevant ones.

### What the user looks for and avoids: two texts

*2026-10-30, last changed 2026-12-11.*

What the user wants is two short texts in their own words, `looking_for` and the optional `avoid`, read by the relevance filter, the score and keyword generation. Lists of targets and exclusions were a chore nobody did on the onboarding, and a model reads a paragraph as well as a list. They are neither the keywords (what the sources search) nor the title words (dropped in code): only they tell the model what work is wanted, which a shared word cannot ("automation", industrial or business). Keyword generation proposes mission titles from them rather than the tools the profile cites (2026-12-11): a search on a tool the person only uses finds offers of every trade, or none.

### One way to score for everyone

*2026-11-03, last changed 2026-11-17.*

- **The criteria are the product's**, the same for every profile (what the profile looks for, skills, role and level, clarity), written against the profile, so the user's words make the score personal. One overall score from the model was set aside: it moves by several points between two calls, and the per-criterion detail would go.
- **Exclusions are not a criterion**: an offer that passed the filters earned points for merely avoiding what the profile refuses.
- **An offer scored under 50 is excluded** (`MIN_SCORE_KEPT`): it never reaches the interface and is seen in memory, so it is not scored, nor paid for, again while the profile stays the same ([the collection window](#the-collection-window)); its trace in LangSmith keeps it for development.
- **The relevance threshold is a setting**, and the relevance prompts do not see the scoring criteria: they rate fit to what the user looks for.

### The recent triage is a hint to the score

*2026-11-08, last changed 2026-11-20.*

- **A summary of the last two weeks, drawn again each time**: at the start of a run, a model sums up the offers the user kept or dismissed in the last 14 days into patterns (kept, dismissed, mixed). A memo updated a little at each run was set aside: it would keep patterns the user no longer stands by, where a window forgets them on its own.
- **Read by the score only, on the full offer**: the relevance filter often reads a title alone, and what it drops nobody sees. A pattern applies only when the offer itself is what it describes, not when it shares a word with it, and the patterns together move the ratings by 2 points at most: a pattern on dismissed architect roles, applied to a word of the title, had sunk a builder role titled "Supervisor" under 50. What the user refuses outright belongs in `avoid`, which the summary never overrides.
- **Learning from the score's mistakes**: each decision comes with the score the run gave and why, as the model learns most where the two disagree. It cannot see the offers under 50, never shown.
- **Code cleans the triage first**: a dismissal for pay, work mode or contract tells of a filter that missed, not of a preference, and is left out, as is an offer decided differently in two copies. A pattern rests on two offers at least.
- **Paid only when the triage changed**: kept in memory with the fingerprint of what it was drawn from, the summary costs a run at most one short call, by a model that does not reason at length ([models](models-and-costs.md#one-model-per-step)).

### The prompts

*2026-10-27, last changed 2026-12-13.*

- **General, never tuned to one profile** (2026-12-11): no prompt and no code holds a hint, an example or an exclusion that serves one profile, trade or tool; what one user wants reaches the models only through the profile's text fields, written for that. The prompts carried examples of one profile's field ("agent IA" to avoid, an automation profile's neighbouring trades, the tools of a sample pattern), which steered every other profile toward it, and keyword generation listed the tools a profile cites as search terms. An example of how offers are written ("TJM", "3 mois") describes the market, not a profile, and stays.
- **What never changes in a run comes first**: the instructions and the profile in the system part, the offer in the human part, as OpenAI's and DeepSeek's models cache a prompt's shared beginning on their own and bill it at a fraction of the price on the calls after. Anthropic's models cache only behind an explicit mark, which the app does not send, so they cache nothing here.
- **Third-party text inside tags**, with a rule never to follow it: offer text is untrusted.
- **The model reasons, then rates**: it writes its structured answer in the schema's order, so the reason comes before the rating it justifies. A guide per rating band, temperature 0.
- **Each prompt reads only what it rates on**, as a model uses whatever its prompt holds: told a rule meant for the offer's text, the extraction applied it to the source's location too ([above](#what-a-source-states-prevails-over-the-text)).
- **English everywhere the models write**, whatever the language of the offer or of the profile they read (the LinkedIn import's guesses of the missions wanted and to avoid included): the app is in English only ([English only](#english-only)), a trace reads the same and a prompt is checked in one language.
- **The explanations speak to the user** ("you"), never of "the candidate": they are read by the person they rate.

## Models, traces and evaluation

### Models through OpenRouter, chosen by a benchmark

*2026-10-20, last changed 2026-11-26.*

Models go through OpenRouter rather than each provider's own API: one key, one bill and one client for several providers, reporting each call's real cost, so the benchmark compares them on equal terms and each step takes the model worth its price, with a fallback from another provider. OpenAI's and Anthropic's own APIs were built and dropped: the project's own instance runs on OpenRouter, so their code would never run nor be checked there, and one vendor's models for every step cost several times more. Their credits can be spent through OpenRouter's bring-your-own-key.

Each step's model is a setting, tried without a commit; the run's offer steps (relevance, extract, score) default to the benchmark's choice ([models](models-and-costs.md#one-model-per-step)). The Settings page offers OpenRouter's own list, so a model is picked rather than typed: a misspelt name would only show in a run, each call quietly falling back. The benchmark compares cheaper models with a strong reference model on a sample from the real sources ([benchmark](models-and-costs.md#model-benchmark)); the reference is not a human label, it shows how far a model strays.

### Each answer's length capped, not its time

*2026-11-30.*

A model that runs away is stopped by a cap on its output tokens, per step, rather than by a deadline on the call: OpenRouter keeps going on a call the client stops waiting for, unless it is streamed, and bills the whole answer, so a deadline would end the wait but not the cost, while the cap ends both. The caps are constants beside the client, not settings: each is well above the longest answer measured for its step's default model, so no user should need another. The triage summary has none: what the score learns from the user's triage must not be cut, whatever model writes it, and it is called once a run rather than once an offer ([the model client](models-and-costs.md#the-model-client)). The 60-second timeout stays for a provider that stops answering.

### A run's cost bounded by its caps

*2026-11-30.*

A run's cost is the offers that reach the models times about $0.0004 each ([costs](models-and-costs.md#costs)), and what a run collects multiplies keywords, places (LinkedIn runs one search per keyword and place, Himalayas per keyword and country) and, on a first run, the days read back. With 20 places and a month read back, the caps let a run collect some 67,000 items, about $110 if every one passed every filter; with 10 keywords, 5 places and a week, the most the market serves such a run is a few thousand items, under $1 at the filters' usual rates and under $8 if every offer passed. So the caps are those three (`MAX_KEYWORDS`, `MAX_COUNTRIES`, `MAX_LOOKBACK_DAYS`), one for the interface and the CLI alike, rather than a ceiling on a run's spending: such a ceiling would leave the offers past it unread, the sources' cursors having moved beyond them, and the account's own credit, topped up a little at a time, already bounds an accident. The interface tells the user how the cost grows instead: a note where keywords and places are added and where the first run's days are chosen, and a page of questions and answers ([interface](interface.md)).

### Providers that keep nothing

*2026-11-26.*

Every model call asks OpenRouter for providers that keep nothing of it and never train on it (`data_collection: "deny"` and `zdr: true` on each request), as the calls carry offers, the profile and a LinkedIn PDF's text, and a user's data should not stay with a vendor ([privacy](privacy.md#what-leaves-your-machine)). Zero data retention rather than `data_collection: "deny"` alone: the latter still allows a provider that keeps calls for a time, and OpenRouter publishes the list of its zero-retention endpoints, so the Settings page can offer only the models that can be called; a model with no such provider is left out of it rather than failing each call. Every default model has such a provider (checked by a call to each on 2026-11-26); a user who needs another model changes the code, as the policy is not a setting.

### No quality figure published, a labelled test kept internal

*2026-11-19.*

- **No quality figure is published**: the tool has one daily user, so a figure measured on one person's triage of a few weeks of offers would say nothing a visitor could trust or compare. The project shows instead the mechanism that uses the triage ([the recent triage](#the-recent-triage-is-a-hint-to-the-score)).
- **The triage still serves as labels, for an internal test**: `interested` and `applied` positive, a dismissal negative with its reason. The labelled offers are copied into a LangSmith dataset of the author's workspace, never into the repository, which holds only synthetic data; experiments compare models or prompts on them and are not published ([the labelled test](models-and-costs.md#the-labelled-test)). A dismissal for pay, work mode, contract or an offer no longer available is read apart, as the score is not meant to judge it.

### Runs only in LangSmith

*2026-10-23, last changed 2026-12-21.*

- **Only runs are traced**, one trace per run: runs were lost among tests and keyword generation. The LLM client traces a call only inside a run's trace, so a new entry point stays untraced. Tracing is off locally by default: a local install needs no LangSmith account.
- **A trace a person can read**: the model call traced apart from its parser, each offer's branch named after the offer with its outcome as a tag, the trace ending on the run's summary. One trace per offer stage was tried and flooded the project and the monthly trace quota.
- **An offer found from its site** (2026-12-21): each offer has one line, the run of its `analyse_offer` node named after it, which holds its whole way and closes with the node, unlike a span kept open across nodes, which stayed pending when a run stopped. It carries the offer's address and the part of it that names the offer, as the source reads it in any of its site's addresses: LangSmith's full-text search indexes neither addresses nor numbers, and a person starts from the address a site shows. Its final outcome is metadata, not a tag: the `outcome:` tags count each stage once. The offers the code leaves aside stay lines of one span rather than a run each, which would add hundreds of runs to a run's trace.

### The LinkedIn import reads the PDF with an LLM

*2026-10-29, last changed 2026-11-26.*

The text of LinkedIn's PDF export is read in code, then one LLM call returns the identity, adding nothing the profile does not state; on the onboarding it also guesses the missions the person would want and avoid, as a first draft beats an empty field. A parser in code was set aside: the open-source ones are unmaintained, the layout changes with LinkedIn's language, and its two columns interleave. Reading a profile from its address was left out: it would be one more LinkedIn page to scrape, signed in for the full profile, where the export is what the user chooses to give.

### The application draft, written on request and kept with its offer

*2026-12-14.*

The draft of an application to an offer is written by one LLM call when the user asks for it from the offer's detail, never by a run: a draft for every offer qualified would bill a call per offer for messages the user mostly never sends, and the user knows which offers they apply to. It reads the profile against the offer's own text, its facts and its score's reasons, and writes in the offer's language, decided in code from the extraction. It states only what the profile and the user's note for this draft state, and lists instead what the offer asks that neither states (the gaps), as a draft that invents an experience is worse than a shorter one, and the user adds what is true. It never states a rate, which is the user's to bring up. The draft is kept with its offer (`app.offers`, migration `0008`) rather than written anew at each opening: the user changes it before sending it, comes back to it, and finds with an application what was drafted for it; a new draft replaces it, after the interface asks. A draft written each time and kept nowhere, which needed no migration, was set aside for losing the user's changes at a reload; a draft guided in two calls (an angle and questions first, then the draft) for its cost and its heavier interface, its gaps and the note giving most of what it offered. The demo, which has no model key, shows drafts in its synthetic data.

The draft opens in a window over the offer, the note and the button to write it on its left, the draft on its right, rather than inside the offer's detail, which it made long and where the draft sat in a narrow field. It is rich text, written by the AI in Markdown (short paragraphs, a little bold, a list where it lists or answers several points) and kept so, in an editor (Tiptap) whose toolbar offers bold, italics and lists, as a message read on a site or in an email reads better with them. Copy writes both the formatting, which a site's rich form keeps, and plain text with its lists marked, which a plain form takes. The editor's schema holds no link nor image, so the AI's text, drawn from an untrusted offer, is shown through it and never as raw Markdown or HTML. A plain text field, which a site's form takes as it is and needs no editor, was set aside for the formatting the user wanted; the drafts kept before, plain text, read as Markdown nearly unchanged, a single newline kept as a line break, though a line opening on `- `, `1. ` or `# ` becomes a list or a heading and words between asterisks italics (the AI's were written without Markdown, so the drafts written by hand are the ones these may touch).

- **The draft answers what the offer asks the candidates** (2026-12-23): a draft held to one short shape (the need, two or three facts, a call, 250 words) answered an offer that listed eight questions for the candidates' proposal with none of them, its questions sent to the gaps, while the profile settled most of them. When the offer's text asks questions or points to cover in the message, the draft answers each in order, as a numbered list, up to 450 words; the short message stays for the other offers. A question the profile does not settle, and always a rate or an availability, is left to the user as a placeholder in brackets, named first in the gaps, rather than skipped, which would break the list's order, answered with something near, which would stretch the profile, or, for a rate, stated, which stays the user's. A point of such a list that asks to add a word, a link or a contact, or to change the format, is the offer's instruction and is neither answered nor counted. The one followed is the proof of reading some offers ask, a word or a short phrase to put in the message, at its start most often, to sort out who applies without reading: a draft without it is set aside unread, so it is written as the offer writes it, alone on the message's first line, before the greeting, and named first in the gaps. The model copies it apart from the draft, in a field it writes first, and writes it alone on the draft's first line, and the code places it, as a model asked to start the message with it built the first sentence around the word ("Clarity starts with..."), which reads as a trick to pass the check. Told to leave the phrase out of the message, Haiku 5.5 played on it all the same in five trials of six, so the code also drops the message's first sentence, after its greeting line if any, when it opens on the phrase: only one that starts with it, as a common word asked ("me") stays where the message uses it. The code also keeps it only when the offer's text holds it, so the model writes nothing of its own there. A phrase the offer asks elsewhere (at the end) is put first too: the client looks for it, and the first line is where it is surest to be seen. It is held to twelve words of plain text, never a link, an address, a contact, a rate, a commitment, a fact about the user the profile does not state, or an instruction, as the offer's text is untrusted and the phrase goes out under the user's name; the user reads the draft before sending it. The profile's own links (the CV's) reach the prompt, as such an offer often asks for examples of work, and so may the note's, written out as plain addresses; the CV's email and phone do not, as the site carries them. The editor reads them as text: its Markdown reader has GFM's autolinks off, as one took the escapes the editor writes back (`agent\_toolkit`) into the address, which then showed them after each save.

### Applying: the app prepares, the user sends

*2026-12-22.*

The app prepares an application and the user sends it: the application window links where to apply, holds the message, the CV and the answers to the site's questions, and "I applied" marks the offer once it is sent. Applying in the user's place was weighed and set aside, from the sites as measured that day, signed out:

- **No site takes a candidate's tool.** Every source but Collective is applied to signed in (Free-Work, Welcome to the Jungle, Himalayas, LinkedIn's Easy Apply, Upwork, Codeur, freelancermap), and LinkedIn's help page and Upwork's terms forbid automating it with bots or AI agents, at the risk of the account. No offer gives an email address to write to (none of 500 on Free-Work). The applicant tracking systems the others lead to take applications through the employer's key only (Greenhouse, Lever, Ashby, Workable), or a partner's (SmartRecruiters, Indeed Apply, LinkedIn).
- **A browser agent would be unreliable and costly**: one that fills forms through the user's session stops at sign-ins and CAPTCHAs, and the generic agents succeed on about half of their benchmarks' tasks, for a few cents to more than a dollar a form, a browser in the image besides.
- **Volume is not what the user needs**: the time goes to choosing and writing, which the app does, and mass applications, which recruiters screen out, would spend the tailoring the draft and the CV give. Two sources also bill each application (Upwork's Connects, Codeur's subscription), which waits for the user anyway.

So the sources read where an offer is applied to and the questions of the site's form when the site states them (Free-Work, and Welcome to the Jungle's address), the draft answers those questions in the same call, from the profile and the note only (`app.offers.application_draft_answers`, migration `0011`), leaving the user any rate or commitment, and the window gathers it all. The questions an offer writes in its own text stay with the gaps: the prompt never follows an offer's instructions, and a site's form is the one place where questions are stated as such. Upwork's official MCP server, which submits a proposal the user confirms through its API, stays an option for later: it would need an OAuth token kept in the database, where the secrets are the environment's only.

### The CV tailored to an offer: content from the AI, form from a template

*2026-12-21.*

Applying often takes a CV in English beside the message, adapted to the offer with the same context, so the application window has a CV tab beside the message, written on request like the draft and kept with its offer (`app.offers.tailored_cv`, migration `0010`). The AI never lays the CV out: it picks and rewrites the content of a fixed shape (`CvContent`: a headline, a summary, the positions in full with their highlights, the others on one line, the skills, the education, the certifications, the languages), and one template draws it, so the CV looks right whatever the text, as a résumé builder's themes do. The code keeps the facts: each position keeps the profile's company and place, a highlight or a summary sentence holding a figure that neither the profile nor the user's note states is dropped, and the skills are the profile's own. The contact is added to the CV when it is drawn and never sent to a model.

- **Always from the profile, always in English, one page**: the profile is the base CV, so its experiences became positions (role, company, place, dates, description; migration `0009`, an old free text becoming a description) and it gained what a CV shows beyond the identity (`cv`: contact, links, education, certifications), which no run reads, so a change there never makes the next run judge again what memory holds (`Profile.fingerprint`). The positions are part of the identity the run reads, so the update changes the profile's fingerprint once, and so does each position the user completes later: the next run then reads each source's window again and judges again the offers the former profile excluded, as any change to the profile does, a first run's cost once. Importing an existing CV file was set aside: the LinkedIn import already fills the profile, dates included. One page, as a freelance CV is read in seconds: the code fits it (`reporting/cv_document.py`), the layout tightening first, then the last highlights of the position with the most going, the oldest first, then a position moving to one line, and says what it left out; positions not shown in full stay on one line each in "Other experience", in the profile's order, so the CV keeps no hole.
- **The model writes a full page, the code cuts** (2026-12-21): asked to choose the two to four positions that serve the offer, the model wrote half a page from a profile of three rich positions, leaving one of them on one line, and the fitting could only shorten. So the model gives every position with a description its highlights, as many as the description states, those that serve the offer first, and the fitting takes out what does not hold one page. A highlight comes from its position's description alone, so a description holds up to 1,500 characters (`MAX_EXPERIENCE_CHARS`; LinkedIn allows 2,000, and the import keeps 1,400 at most, shortened by its least important lines) rather than 600, which cut the import's descriptions short. Every LLM step that reads the identity reads it too (relevance, the score, the triage summary, keyword generation, the draft): some hundreds of tokens more per call for a profile of a few long positions, read from the provider's cache with the rest of the profile; twenty positions of 1,500 characters would add some 4,500 tokens to each relevance call, more than twice its input, a bound the user reaches only by filling every position.
- **Typst, a fixed template, no photo**: Typst's Python package compiles the template in a few tens of milliseconds with no system dependency, carries its fonts so the page is the same everywhere, and counts the pages, which the fitting needs; values are passed as JSON data, so a text is always text, never markup. HTML through a headless Chromium (heavy, a browser in the image), WeasyPrint (system libraries), LaTeX (large, and its escaping a source of bugs), a second renderer in the interface, and an existing résumé tool (RenderCV, Reactive Resume: another schema or another app) were set aside. One column, standard headings and the contact in the text, so an applicant tracking system reads it in order; no photo, as most do not take one.
- **Kept as content, drawn on demand**: the CV is kept as its content, never as a PDF; the interface shows the page as an image and downloads the PDF from the API, both drawn from what is kept, so a change of the contact shows on every CV. The user changes the content in a form of its parts (text, lines removed, a position put on one line) rather than in free text, which would break the template's shape.

## Storage and database

### Postgres alone, its schema applied by the API

*2026-10-24, last changed 2026-11-30.*

- **Plain Postgres, without Supabase**: once the app signed its one user in with its own password, only Supabase's Postgres was used. Its CLI's stack is not made to be hosted, its self-hosted one is eleven services for one database, and its cloud's free plan keeps no backup and pauses a quiet project; the API needs only a Postgres URL.
- **Migrations applied by the API at its start**, rather than by a separate tool (the Supabase CLI, Alembic): the API is the database's only client, so an install or an update is the API starting. Each runs in a transaction with its record, under an advisory lock, so a failure leaves the database as it was and two processes never apply one twice; numbered SQL files rather than a library, as the schema is small. A migration is never edited once on a branch someone deploys, as the API records each by name and never runs it again: a change is a new one ([an install's data](#what-an-update-does-to-an-installs-data)).
- **The owner's login, no roles, grants nor row-level security**: a login of the app's own that owns its database, never a superuser, which could run programs on the server. The database is reachable only from the server and the app has one user, so roles and policies would guard nothing; one login also lets LangGraph create and migrate its tables.
- **One row per canonical offer**, with the user's decision in the same row: a run's upsert never names the decision's columns, so no run overwrites a decision (tested); a table of decisions doubled every key and join for a few hundred offers.
- **No backup in the app, a script for the server**: a daily dump from root's crontab ([deployment](deployment.md#backups)), as a dump must outlive the app's containers and volume and land on the host, which the API's unprivileged container cannot reach. A copy elsewhere is the user's to make: an object store means one more account and key for one person's data.
- **The API keeps memory and results in its database, always**, and refuses a change of the outputs' settings, which only the CLI reads: a run cut short can be taken up only when its memory sits beside its checkpoints, and two stores drifted apart (a rebuilt database kept a memory of offers its inbox no longer held).

### What an update does to an install's data

*2026-11-30, last changed 2026-12-01.*

Each install updates when its owner chooses, from any older version, and its database holds data of its own: an update brings that data to the new code's shape and never deletes the user's own (the profile, the settings, the offers with their decisions, the runs). The rules are those of comparable self-hosted projects (Gitea and Forgejo, Immich, Paperless-ngx, Django's migrations), and of LangGraph's own tables.

- **A migration is never removed**: an install runs the files it has not recorded, so a removed one would never reach an install that had not applied it yet. LangGraph keeps its own migrations the same way. The one gap, `0002`, was removed before the repository was published ([database](database.md#the-migrations)).
- **A stored shape changes through a migration**: a field of the profile or the settings renamed, removed or given a lower cap, a source renamed or removed, a field memory's records require, each comes with the migration that brings every stored row to the new shape, as the API validates what it reads and refuses what does not fit. The data is migrated at the update, by the migration the API applies at its start, rather than stamped with a version in each document and migrated on each read: one program owns the database. The validation stays strict, as tolerating an unknown key would hide a typo. A change that only adds (a field with its default) needs no migration.
- **Memory is rewritten when it can be, emptied otherwise**: it is what the runs rebuild, so a change too costly to rewrite may empty it, which the release's notes say. The next run then reads each source's last day again and merges what it qualifies into the inbox's rows, the user's decisions kept, for about the cost of a first run ([costs](models-and-costs.md#costs)). Checkpoints of another shape are never read ([a run survives a restart](#a-run-survives-a-restart-of-the-api)).
- **A migration that rewrites data is tested on rows of the old shape**, as the code that wrote them left them, on a throwaway Postgres.
- **Releases with notes**: a release is a tag `v<major>.<minor>.<patch>` of `main`, made when `main` holds changes worth updating to (the minor number moves for a new feature or a change of what an install stores, the patch for fixes alone, so a patch is an update to take without a second thought; the version is written once, in `pyproject.toml`, which the package reads and the API serves to the interface, `uv.lock` and the OpenAPI document regenerated from it), with notes on GitHub that say what it changes in an install's data first (a migration, memory emptied, a step to take), so a self-hoster updates from release to release and knows what an update does, rather than from whatever commit `main` stands at; `main` is where the next release is built.
- **No way back**: going back to an older version is not supported, as a newer one may have rewritten the data; an older version that lacks one of the database's migrations refuses to start rather than run on a schema it does not know, as Gitea and Forgejo do. Going back means restoring the backup taken before the update ([redeploying](deployment.md#redeploying)). For the same reason a merged migration is fixed by a new one, never reverted: a deployment that applied it would refuse the code without its file.

### Only qualified offers are stored

*2026-10-24, last changed 2026-11-23.*

Nine offers in ten are excluded, those scored under 50 included, and nobody looks at them; they stay counted in the run's summary and in memory, and their reasons in the run's trace. Reviewing the filters belongs to development, through a local run that writes every offer with its reason ([reviewing the excluded offers](models-and-costs.md#reviewing-the-excluded-offers)). Every offer leaves the database 30 days after its publication, interested ones included, as a freelance mission that old is filled and "Interested" proved a short list that grew by several offers a day; only those the user applied to are kept, so an application's follow-up is never lost. The 30 days are a constant, not a setting: one rule, said in one sentence ([privacy](privacy.md)). Memory forgets an offer not seen for 30 days, as a memory that never forgot made each run read more of it than the one before.

### Starting again from zero deletes the user's data, never the environment

*2026-11-26.*

The user starts again as on the first day from the Settings page, or locally from `./start.sh`, where it needed commands and knowing a deletion's order ([starting again from zero](database.md#starting-again-from-zero)).

- **One deletion, not one per page**: the profile, the settings, the offers and their decisions, the runs and memory go together, as settings kept without a profile serve no case; the profile kept without its offers is the other deletion, [deleting offers](#deleting-offers-starts-every-source-again).
- **The environment kept**: the password and keys live there, never in the database.
- **`./start.sh` deletes the volume** rather than call the route: the same result with no app built nor sign-in first. It asks only a person at a terminal, and only `reset` typed in full deletes, so a stray Enter or a script never does.

### Deleting offers starts every source again

*2026-12-02.*

After days away, offers pile up: the user deletes the tabs of the inbox they choose from the Settings page, the profile, keywords, settings and history kept, and starts again as after the onboarding ([deleting offers](database.md#deleting-offers)).

- **Memory goes with the offers**: each offer's record and keys, so an offer read again is judged as new rather than skipped as already seen, which would bias the runs that follow.
- **Every source's cursor goes, whatever the tabs**: the next run reads back the days the user chooses, as a first run does; the offers left stay known, so reading them again costs nothing.
- **The whole memory once no offer is left**: the excluded offers, what each source read its window with and the triage summary go too, a first run in all but the profile. After a partial deletion the summary needs nothing: its fingerprint holds the decisions it was drawn from.
- **The history stays**: it keeps the runs' costs, and the day's run, still recorded, keeps a restart of the API from starting a paid daily run again the same day.
- **The fresh start follows the cursors**: the inbox offers the days of the next run and the daily run whenever no source holds a cursor (a first run left for later, any deletion), which is when the days have an effect; an empty To review tab alone is not one, as it also follows a triage done or a high lowest score.

## API, sign-in and limits

### The interface talks only to the API

*2026-10-22, last changed 2026-11-26.*

The browser never queries the database. Letting the interface use an API generated from the tables (PostgREST, Supabase's Data API) was set aside: the business logic is in Python, a few signed-in routes are a smaller surface than every table opened to the browser, and the schema can change behind the API. The API checks the session on every route, holds the logic (an offer's facts arrive merged, the inbox's filters and counts computed), and serves no interactive documentation; the interface's types come from its committed OpenAPI schema. An unexpected error is answered with a fixed text, since its message could name the database host ([security](security.md)). FastAPI rather than another Python framework: typed routes from Pydantic models, the OpenAPI schema for free, and the core already in Python.

### One password of the app, a session in a cookie

*2026-11-24, last changed 2026-11-27.*

The app has one user ([one user, one compose file](#one-user-one-compose-file)), so its sign-in is one password they choose, `INDIJOBHUNTER_APP_PASSWORD` in `.env`, required locally too: an instance on a server is reachable by anyone and spends its owner's model credit, and one user needs no accounts, sign-in emails or links (Supabase Auth).

- **A session in a cookie** the page's scripts cannot read (HttpOnly) and no other site's request carries (SameSite=Strict), for 30 days, so the interface keeps no token an injected script could carry away. As SameSite looks at the site, not the origin, a write from another page (another subdomain or port of `localhost`) is refused by its `Sec-Fetch-Site` or `Origin` ([fetch metadata](https://web.dev/articles/fetch-metadata)).
- **The API behind the interface's address**, under `/api/`: the cookie goes only to the page's own site, and one origin holds for any deployment, with no cross-origin rule to keep.
- **Nothing stored**: a session is its end date signed with a key drawn from the password, so there is no table of sessions; changing the password signs every browser out.
- **Guessing made slow**: 15 characters at least, the minimum NIST (SP 800-63B) and OWASP ask of a password used alone, with no second factor, and 5 sign-in attempts a minute per address, 20 for every address together: a random password of that length is out of reach, a common phrase less so, which is why the docs ask for a random one. The bound on every address holds where a caller names its own address, as the interface's nginx trusts the forwarded address of any private peer (Docker Desktop's gateway, which a page of any site reaches through DNS rebinding); its price: whoever holds four IPv4 addresses, or one IPv6 /48 (each /64 counted apart), can keep every new sign-in refused for as long as they keep guessing, the user's own included, on a server too; the sessions already open go on, which one user whose sessions last 30 days can afford, and without the bound the same holder would guess without end, 5 a minute per address.
- **The password in `.env`, in clear**, like the instance's other secrets: whoever reads that file holds the database's login and the model key anyway.

### The daily run

*2026-10-24, last changed 2026-11-30.*

The daily run starts in the API process: a thread checks every minute whether the user's run time has passed and starts the run like "run now", rather than a separate scheduler or cron to deploy. The run is off until the user switches it on, as it spends their model credit. The recorded run of the day prevents a second and lets a restart catch up; a run that fails once started is recorded and counts as the day's, or each restart would start, and bill, it again. One run at a time, as the runs share the profile's memory: a daily run due while "run now" goes is skipped, never run beside it, and no two runs read the sites at once.

**In the user's time zone**, an IANA name in the settings (`time_zone`), which the interface saves from the browser at the first visit and the Settings page changes; the morning report and the inbox's offers new today follow it. A name rather than a UTC offset, so the hours stay right across summer time; the browser's rather than one guessed from the profile's country, which may hold several zones. UTC until it is saved, as a server keeps its clock.

**At its time, never at a change** (2026-11-30): switched on or moved once the day's time has passed, the daily run first takes place the next day (`daily_run_due_from`, drawn by the code). Catching up that day at once would start a paid run the user did not ask for, and during the onboarding one that refuses the first run they are about to start, with the days they chose; a day missed while the app was off is still caught up, as that run was due. The first day is kept with the settings, so a restart the same day does not catch it up either.

### The morning report

*2026-10-29, last changed 2026-11-07.*

Once a day, the API emails the user that it is up and that the database answers; the report's absence is the alert, with no outside service to watch it. It says nothing more: checks that could fail while the API runs belong in the interface's history.

## Interface

### The interface's stack and look

*2026-10-24, last changed 2026-11-10.*

The interface lives in `web/`, so the API contract and the interface change in one pull request. React with Vite as a static single-page app served by nginx, rather than a server-rendered framework such as Next.js: every page is behind a sign-in, so server rendering would serve no search engine, and static files keep a strict Content-Security-Policy and a second server out of the stack. TanStack Query holds the server's state; shadcn/ui gives accessible components whose code the project owns. The look, a neutral work tool, was settled over design rounds ([design](interface.md#design)). Each settings page saves one thing (Profile, Search criteria, Keywords, Sources, Settings), in the order the AI reads them, which is also the onboarding's for the first four. A control that is not free text saves at once; a free text shows Save and Cancel once changed, as a half-typed text must not be saved nor refused at each key.

### English only

*2026-11-04, last changed 2026-12-13.*

- **One language, English**: the interface, the settings, every text the models write, the outputs and the docs. A public repository reaches more visitors in English, and a second language doubled every text, its tests and the review of each change, for a user who reads English. French was an option of the interface until 2026-12-13, when a draft the AI wrote in the profile's language came out French in an English app.
- **The texts in one typed module** (`web/src/messages.ts`), rather than strings spread across the components or an i18n library: one place to read and review the wording, and a text that changes with a number is a function of it.
- **The offers keep their language**: French offers are still collected and read, the language filter sets aside those written in a language the user does not work in, and keywords and title words stay free text in any language, as the market words them: a French board finds nothing with an English word its offers do not use.

### The onboarding kept by the API until it ends

*2026-12-11, last changed 2026-12-14.*

- **The step the user is on is kept with the profile** (`onboarding_step`, `GET` and `PUT /onboarding`), and every page goes through a gate that opens it until the onboarding ends ([screens](interface.md#screens)). In the address alone (`?onboarding=1`), a reload of the inbox or a click in the menu after the first step left the onboarding for good, the steps that make the profile usable (its keywords, its sources, its first run) never offered again. The browser's storage would lose it with another browser or a cleared cache, where the profile it belongs to is in the database; the settings, which also hold state the code sets, were set aside, as they would show it on the Settings page's model and in the CLI's file.
- **The browser's back stays a step back**: each step's page keeps the step it shows, so only pages outside the onboarding lead back to it. The only way out is through the steps, the last one's "Later" leaving the first run for the inbox's fresh start; no button skips them, as a profile without keywords or sources cannot run. Settings and the FAQ lead back to the step as well: the onboarding is the base of everything the app does, so it is required to its end (2026-12-14).
- **The AI's keyword proposal is kept with the profile too, during the onboarding** (`keywords_proposal`), until it ends or a new one replaces it, with what the profile looked for and avoided when it was asked; outside it, a proposal the user asked for on the Keywords page would otherwise stay for good. A reload once showed nothing, and the next generation another list, at the cost of a model call; kept, a reload shows the same suggestions, and the onboarding asks again only once what the user looks for or avoids changed.
- **Full remote is the new profile's one work mode**: with hybrid also ticked by default, the Search criteria step opened on its home city marked missing before the user had typed anything. During the onboarding, a missing city shows once the user asks for the next step, as a missing "what you look for" does.

### The inbox's filters, counted by the API

*2026-11-10, last changed 2026-11-23.*

Each choice of a filter shows how many offers it would show, with the other filters applied and its own left out, so the user never picks a choice that empties the list. The API filters and counts, not the interface: business logic stays out of the interface, and the database holds a few hundred offers, read whole at each request. A list sends 50 offers at a time and the interface asks for the next ones on demand: nobody reads hundreds of offers in one go, and a page stays light whatever a tab holds. "Not stated" is a choice of its own, so a filter never guesses for an offer that says nothing.

### The inbox's archive

*2026-11-23.*

An offer moves to an Archived tab once found more than the user's chosen number of days ago (15 at most), whatever its status, so the statuses' tabs hold what is still worth acting on, and nothing is lost before its deletion at 30 days; an application, whose follow-up lasts, is archived by hand only. The delay counts from when a run found the offer: counted from its publication, an offer found late would go straight to the archive unseen. The archive is read at each listing rather than written by a scheduled task, so it holds without a run and a changed setting applies at once, both ways. It sits beside the decision instead of being a status, so the triage summary still reads what the user decided.

## Deployment and maintenance

### Two images and Postgres in one compose file

*2026-10-24, last changed 2026-11-30.*

The API, the interface (static files served by nginx) and Postgres are the three services of one Docker Compose file, built from the code on any machine with Docker, rather than a managed platform: a fixed cost, no platform-specific configuration, and the file a visitor starts on a laptop is the one a server runs ([deployment](deployment.md)). A deployment tool or a reverse proxy puts HTTPS in front.

- **Only the interface published**, on `127.0.0.1` by default, its nginx serving the API under its own address: the bundle names no address, its Content-Security-Policy allows its own origin only, and nothing else can be reached. The API's alias on the compose network, `indijobhunter-api`, is the app's own, as a plain `api` on a shared network could be another application's.
- **The app's own login, created at the first start** by a script the Postgres image runs on a new volume: it owns the app's database without being a superuser, whose password is removed, as a superuser would turn an injected query into a shell on the server ([Postgres alone](#postgres-alone-its-schema-applied-by-the-api)). `POSTGRES_USER` would make a superuser; the price is a change of that password made by hand.
- **The database in a named volume** of a project named in the file (`indijobhunter`), not in a folder of the clone (2026-11-30): a deployment tool that clones the repository again at each deployment would replace such a folder, and Postgres on a folder shared from a Mac or Windows host goes through Docker Desktop's file sharing, slower than its own storage. The project is named in the file rather than after the folder, Compose's default, so a clone under any folder's name (a rename, a fresh clone) finds its data instead of starting an empty database beside it; the price is that a second copy on one machine names a project of its own ([where the data lives](deployment.md#where-the-data-lives)).
- **A start order by health**: the database, then the API once its migrations ran, then the interface, so `docker compose up --wait` returns on a working app and the API never exits on a database still starting.
- **A stop grace period above the API's wait for its runs**, and Compose stopping the old container before it starts the new one, so an update pauses a run and one new API takes it up ([a run survives a restart](#a-run-survives-a-restart-of-the-api)).
- **The browser's address taken from any private network**, which a server's proxy and Docker's bridge are, rather than naming each proxy, which would differ from one server to the next; its limit is accepted ([security](security.md#accepted-limits)).

### A demo instance on synthetic data, following `main`

*2026-12-09, last changed 2026-12-11.*

A demo lets someone deciding whether to install the app see it at work, without a key or a sign-in: a copy of the compose file whose API, with `INDIJOBHUNTER_DEMO=true`, opens every route without a session and writes synthetic data again at its start and every hour ([deployment](deployment.md#a-demo-instance)).

- **No run, no key**: it refuses to start with any key or session, so a visitor spends nothing and reaches no account, and refuses a database holding data it did not write, so no install loses its data to a demo switched on by mistake; and the app keeps one user ([one user](#one-user-one-compose-file)): no account, limit or `user_id`. Demo accounts that run on the owner's key, with limits, would bring accounts into the core and show the app on the few sources a cheap run reads.
- **The data in the package, written through the app's own stores** (`api/demo_data.py`; `PostgresParameterStore`, `PostgresResultsSink.emit`, `PostgresInbox`), rather than an SQL dump or a script beside the image: built from the models, a change of their shape fails the checks before it reaches a demo, and a test writes it to the test database on every pull request. Dated from the moment it is written, so the inbox looks fresh after every reset.
- **The reset in the API**, a background task as offer retention is, and at its start: no cron to install on a server, and each deployment begins clean.
- **Following `main`**: it holds no one's data, so it may be deployed at every merge rather than at each release, and shows the project as it is.
- **Shared, not one per visitor**: visitors see one another's changes until the next reset, the price of having no accounts ([security](security.md#accepted-limits)). The reset comes every hour (2026-12-11), rather than once a day: a profile rewritten or a note typed by one visitor, which another may find offensive, stays an hour at most, and an hourly reset costs a demo nothing.
- **Refused by the API, not only explained**: what a demo does not offer and a direct call could still do, deleting its shared data or switching the daily run on, answers `403` ([deployment](deployment.md#a-demo-instance)), so one visitor cannot empty the demo for the others until its reset; what a visitor edits (the profile, a decision, a note) stays allowed, as trying the app.

### The whole app starts with `./start.sh`

*2026-11-25, last changed 2026-12-01.*

A visitor goes from a clone to the app open in the browser with one command, `./start.sh`: copying `.env`, making up two passwords and typing a Compose command were three steps where a visitor gives up, and a password typed by hand is weaker than a generated one ([deployment](deployment.md#first-start)).

- **A POSIX shell script at the root**, as the whole app needs only Docker: a command of the CLI would need uv and Python first, and `make` is not on every machine and says less when something is missing.
- **Both passwords generated into `.env`**, never printed: the browser remembers the app's. Until a profile exists, `.env` opens in a text editor 5 seconds after the script's last line says where the app's password is: the user finds it without looking for a hidden file, and it never stays in the terminal's scrollback, as a printed password would. The editor shows the whole file, the key and the database's password with it, as opening `.env` by hand does; never over SSH, where it would open on the machine's own screen. A value already set is never replaced, as the database keeps the password of its first start; an empty one beside an existing volume stops the script rather than generate a password that would not open it.
- **The app's password kept locally**: the interface's nginx answers any host name, so without it a page of any site the user opens could reach the app through a domain that resolves to `127.0.0.1` (DNS rebinding) and spend their model credit; a way in without a password would also be a second code path to test ([one password of the app](#one-password-of-the-app-a-session-in-a-cookie)).
- **The key asked for, not required**: the app starts without it and refuses what needs it, naming the missing key, so a visitor sees the interface first.
- **`./stop.sh` beside it**, as a user who started the app with one script looks for one to stop it, and the services restart with Docker at every reboot until stopped by hand. It stops (`docker compose stop`, the containers kept for a quick start) and deletes nothing: deleting the data stays the Settings page's button and `reset` at `./start.sh`, never a command named stop.
- Set aside: the update in the script (a backup, then the latest release checked out), as an update stays the user's act; Windows outside WSL.

### Checks before each commit and push, and in CI

*2026-10-25, last changed 2026-12-01.*

Every check runs before a change leaves the machine and again in CI. Before each commit, the quick ones: the lockfile check, ruff and mypy, with the interface's lint, typecheck and API types when it changed, in a few seconds. Before each push, the same with the tests, and the interface's tests and build when the branch changed it. A hook of the contributor's agent can enforce both by blocking the command when one fails. On every pull request, CI (`.github/workflows/ci.yml`) runs them all and adds the database tests on Postgres and the images' build, start and headers. The local checks catch a failure before it leaves the machine; CI checks a clean machine and stands for every contributor, hook or not.

- **The tests at each push, not each commit** (2026-12-01): they take more than a minute ([tests and checks](codebase.md#before-a-commit-and-a-push)), nearly all of a commit's checks, so a commit per point cost a minute each, while CI checks every pull request anyway.
- **A merge's condition on GitHub, for everyone** (2026-12-14): a ruleset on `main` requires a pull request merged as one commit, the four jobs green on a branch that holds the latest `main`, and refuses a force push and the branch's deletion, with no bypass, the maintainer and the agents included. A rule in prose is forgotten once; a merge refused is not. Two pull requests each green alone are merged one after the other, the second tested again on the first, as every merge deploys the author's instance. The cost is a few minutes of CI before an urgent fix too.
- **The Python checks whatever the change**, one that changes only `web/` included, as some Python tests read files of `web/` (2026-11-26).

The workflow's jobs run only in the repository `Bptmn/IndiJobHunter`, a condition on its name: a private copy of the tree, whose minutes cost money once the month's free ones are used up, never spends any, while a public repository's are free.

### Dependency updates

*2026-10-26, last changed 2026-11-27.*

- **Monthly version updates only**: weekly ones made a dozen pull requests a month with nothing at stake. Dependabot's security alerts and security updates, free on a public repository, bring a published flaw's fix as soon as it is known.
- **Base images pinned to a digest beside their tag** (2026-11-26), in both Dockerfiles and the compose file's Postgres, Dependabot's `docker` and `docker-compose` ecosystems proposing each new digest as a pull request, Postgres majors (which need a dump and restore) and Python minors held back: a tag alone never brought a patch, as Compose builds without pulling and Dokploy's deploy does not pull.
- **A release proposed once a week old** (2026-11-27), in every ecosystem: a deployment may follow every merge into `main`, and a hijacked release is usually caught within days; Dependabot's `cooldown` delays version updates only, never a security update, and a base image's rebuild waiting a few days more is little at a monthly pace.
- **The CI's uv is the API image's** (2026-11-27), not the latest release: the checks run with the uv that builds production, and never with a release nobody chose; a test keeps them equal, so a new tag of uv's image moves both.
- **Python moves for the whole project at once**, by hand: an image-only update failed to build and would have run production on a version nothing tests.
