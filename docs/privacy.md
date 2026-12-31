# Privacy

The repository is built to be public while your data stays on your machine.

## What git ignores

- `.env` and `.env.*` (except `.env.example`), and `secrets/`;
- real profiles and their keywords: everything in `profiles/` except the `example*` files;
- `settings.yaml` (only `settings.example.yaml` is versioned);
- tokens and credentials of future sources: `*token*.json`, `credentials*.json`, `client_secret*.json`;
- runtime data: `output/`, and local databases (`data/`, `*.sqlite`, `*.db`);
- the model benchmark's real samples: `evals/data/real/`.

Test fixtures in the repository are synthetic: no real offer, company or person.

## What leaves your machine

**From the MCP server**, the sites' requests alone: the offers and the profile go to the AI client's own model, under that client's terms (its provider, its plan, its retention), never to OpenRouter nor LangSmith; its folder stays on the machine ([MCP server](mcp-server.md#where-it-keeps-its-data)).

**To OpenRouter's catalogue**, nothing of the user's: the API reads its public list of models, at most once a day and without a key, for the Settings page.

**To OpenRouter, at each `./start.sh`**, the key alone: the script asks OpenRouter whether it takes it, reading the key's own details ([first start](deployment.md#first-start)).

**To OpenRouter**, which passes each call to its model's vendor, per LLM step:

| Step | Profile data sent | Offer data sent |
|---|---|---|
| `search_keywords` | identity (name, title, summary, skills, experiences, languages), what the user looks for and avoids (`looking_for`, `avoid`), the title words already saved | none |
| `profile_import` | the text of the LinkedIn PDF the user chose (20,000 characters at most), contact details included as they appear in it, and `looking_for` as the form holds it; the file and its text are kept nowhere, the prompt tells the model to leave contact details out of its answer, and the user checks every field before saving | none |
| `application_draft` | identity (name, title, summary, skills, experiences, languages), `looking_for` and the CV's links, not `avoid` nor the CV's email and phone, and the note the user typed for this draft (500 characters at most, kept nowhere); only when the user asks for a draft | one offer: title, full text (20,000 characters at most), what the extraction read of its client, place, work mode, duration and stack (never its pay), the reasons of its relevance and score, and the questions of its site's application form |
| `cv_tailoring` | identity (name, title, summary, skills, languages, each position's role, company, dates and description, not its place), the education and certifications of the profile's `cv`, `looking_for`, not `avoid`, and the note the user typed for this CV (500 characters at most, kept nowhere); never the CV's contact (email, phone, place, links), which is added when the CV is drawn, in the API; only when the user asks for a CV | one offer, as for the draft |
| `relevance` | identity, `looking_for`, `avoid` | title, full text (6,000 characters at most) and the facts its source stated; for an offer its source lists as a summary, first its title, the summary's first 600 characters and the source's skills, then, once it passes, its full text and facts |
| `extract` | none | title, full text (20,000 characters at most), the facts the source stated |
| `effort` | none | title and full text (20,000 characters at most) of an offer whose only pay is a fixed price, without its source's facts |
| `triage_summary` | identity, `looking_for`, `avoid`; the decisions of the last 14 days in the inbox, with their dismissal reasons and notes | the title, client and stack of each offer decided on, and the score the run gave it with its justification |
| `score` | identity, `looking_for`, `avoid`, the summary of the recent triage | title, full text (20,000 characters at most), extracted facts |

OpenRouter passes each call to one of the providers that serve its model, and each provider's own policy decides what it keeps of the call: some keep requests for a time, and some may train on them. The app asks, on every call, for providers that keep nothing of it and never train on it (`data_collection: "deny"` and `zdr: true`, [the model client](models-and-costs.md#the-model-client)): OpenRouter then passes the call only to its zero-data-retention endpoints, and refuses it for a model that has none, which the Settings page does not offer. OpenRouter itself keeps the calls' metadata (tokens, cost, latency), and their text only if the account turns on its input and output logging, off by default; the account's privacy settings (on openrouter.ai, Settings, Privacy) can also set zero retention for every call of the account, and "ZDR only" there leaves out the endpoints that keep calls for abuse monitoring, which a request's `zdr` alone still allows.

**To the sources**, only what their search needs:

| Source | Sent |
|---|---|
| Free-Work | each keyword, and the accepted contract types as a filter |
| LinkedIn | each keyword (with "freelance" when only freelance is accepted and "remote" when only full remote is), and each of the profile's places (countries, and a region besides its countries) as the location, or, for a profile that refuses full remote, its home city and the area's radius; with the user's LinkedIn session, these searches are made as the user's account, in the runs of the CLI and the API, and never through the proxy of `HTTP_PROXY`; once LinkedIn blocks a guest request or refuses it three times in a row, the run's later guest requests go through the proxy of `HTTP_PROXY` (below), so its provider carries them: the detail pages (an offer's id), the lookups of a place's id (its name) and, when the search runs as a guest, the searches themselves |
| Collective.work | each keyword, the freelance filter when only freelance is accepted, and the profile's countries when the site knows each of them |
| freelancermap | each keyword, the window in days, the accepted contract types, the accepted work modes when the profile refuses one, and Europe when the profile's countries are all European |
| Himalayas | each keyword, the accepted contract types, and each of the profile's countries as the candidates' country |
| Welcome to the Jungle | each keyword, as a job title, and the accepted contract types as a filter |
| Upwork | each keyword, no filter and no account, then the id of each job that passed the relevance filter, whose own query says where its client wants its freelancers, so the site learns which of its jobs match the profile; through the proxy of `HTTP_PROXY` once the site blocks a request or refuses it three times in a row (below), so the proxy's provider carries the searches and those ids; the request for its visitor token carries no keyword |
| Codeur.com | nothing: it serves its whole feed, which the run reads in full |

With `HTTP_PROXY` set, a source whose site blocks the machine's address (Cloudflare's check, HTTP 401 or 403) or refuses one of its requests for now three times in a row (HTTP 429, a site's own status such as LinkedIn's 999, a sign-in wall) sends what its row lists through that proxy for the rest of the run, so the proxy's provider carries it too; LinkedIn's signed-in search never does, nor a call to a model ([sources](sources.md#the-contract)).

Title exclusions, the language check, the minimum budget, the minimum daily rate and the home area of hybrid and onsite work are applied in code and never sent to a source, except the home area to LinkedIn for a profile that refuses full remote (its city's name and the radius, above; without full remote, the other sources receive the city's country in place of the profile's countries). The home city is placed with the city table bundled with the app, on the machine: no geocoding service reads it. Nor are the accepted work modes sent, except to freelancermap when the profile refuses a mode, and to LinkedIn as the word "remote" for a full-remote profile (above). The title exclusions also reach one model: keyword generation reads them, so it proposes others.

**To LangSmith**, when tracing is on: the inputs and outputs of the LLM steps of the runs, so the data above, and the run's own trace: its search keywords and sources, the profile's key (`profile` with the API) as a tag, and each offer's line and branches named after the offer's title, with the offer it reads, its address, and its outcome; the steps between keep the state's lists of offers by their length only, so an offer the code left aside reaches LangSmith as its title, source, address and why, never its text (an item listed twice in the run and the offers `--limit` leaves out, as a count) (keyword generation, the LinkedIn import, the application draft and the model benchmark are never traced). Set `LANGSMITH_TRACING=false` (or leave it unset) to send nothing.

## The whole app

With the API and the interface, run by the compose file on a laptop or a server, the parameters, offers, memory and runs live in its database, on that machine ([database](database.md)), and so do the checkpoints of a run while it goes (its offer texts and the summary of its user's triage), deleted when it ends, and the tables above hold for its runs and imports. Offers leave the database 30 days after their publication, unless the user applied to them ([offer retention](api.md#offer-retention)), and the Settings page's "Delete offers" deletes the offers of the tabs chosen with what memory knows of them ([database](database.md#deleting-offers)), its "Start again from zero" all of it at once ([database](database.md#starting-again-from-zero)); on a server that takes the daily backup, its dumps hold the whole database two weeks more, readable by root only ([backups](deployment.md#backups)). In the browser, the interface keeps only the sign-in session and the theme, and, from the onboarding's first step, a flag for the browser tab saying the search criteria were guessed from the LinkedIn profile (`indijobhunter.criteria-guessed`), until the onboarding's last screen or the tab closes.

A demo instance ([deployment](deployment.md#a-demo-instance)) holds synthetic data that every visitor shares: what one types there (a profile rewritten, a note on an offer) is seen by the next visitors until the hourly reset deletes it, as its banner says.
