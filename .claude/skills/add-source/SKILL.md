---
name: add-source
description: Add a new offer source (a job or freelance site) to IndiJobHunter, or rework how an existing one reads its site - analyse the site first, write the standalone module, its conformance case, settings block and docs section.
---

# Add or rework a source

A source is a standalone module of `src/indijobhunter/sources/`, found automatically. The rules
it follows are in `.claude/rules/sources.md`, loaded when you open a file of that folder; read
`docs/sources.md` (the contract, then a site's section as a model) before writing.

## 1. Analyse the site, never guess

- Use the real site in a browser your agent drives (Claude Code's browser pane, for one): every search filter toggled, the network requests, the
  JavaScript bundles, the internal API if there is one.
- Check each parameter with `curl` and measure its effect (results count, order, what it
  ignores). Note how the site dates an offer, pages its results and states its facts (location,
  work mode, contract, rate, company).
- Measure each filter that matches a part of the `SearchRequest` every source receives
  (`sources/base.py`, `docs/sources.md`, "The contract"): the keywords (literal or not), the date
  window, the contract types, the countries, the work modes, and a place with a radius: how a city
  is given (its name, an id from the site's lookup, coordinates), the radius's unit, steps and
  maximum, the place the site says it searched, and what a radius does to an offer that names no
  precise city. Measure too whether a search returns all its results or only its first ones (a
  cap, a page limit, results ranked by relevance): with the filters' losses, that decides which
  of them the module sends.
- A signed-in session (LinkedIn, or a site read through an account the user chose): the user
  puts its cookie or credentials in `.env` themselves; name the variable and say where they find the
  value.
- A refusal or a security check (a CAPTCHA, a challenge such as Cloudflare's, a block from the
  bot protection, a verification code): a refusal of the machine's own address may be passed
  through a proxy service the user pays for (its address in `.env`), or the site read through a
  paid scraping service's API, each with the user's go-ahead for its cost. Every
  `PoliteHttpClient` already follows the one rule of `HTTP_PROXY` (`docs/sources.md`, "The
  contract"): a block goes through the paid proxy at once, a refusal for now (HTTP 429) at its
  third time in a row, unless its module turns it off (`proxy_fallback=False`); the module gives
  two retry waits at least, and a client of its own follows the same rule (Upwork's).
  Getting past it by imitating a browser (its TLS and HTTP fingerprints, a stealth browser) is
  allowed, in the source's own module with a client of its own (`docs/decisions.md`, "Which
  sites, and how they are read").
- The user asked for an analysis of the site, not for the source: stop here. Report what you measured, with what it would take and cost, and
  propose; the measured facts go to the site's section of `docs/sources.md` with the next pull
  request, and the module is written only once the user asks for it.

## 2. Write the module

- `fetch_offers(SearchRequest) -> FetchResult` reads the result pages since the cursor; optional
  `fetch_offer_details(OfferCandidate)` reads a detail page, only for offers that passed the
  relevance filter (those listed as a summary, or every one when the source sets
  `reads_details_of_every_offer` for facts only that page states); `close()` closes the clients
  it opened (the run calls it when it ends).
  A source that searches by keyword sets `supports_keywords` and lists on each item the keywords
  that found it (`RawItem.keywords`); one that stops before `since` says so (`truncated`).
- Send the profile's `scope` as the contract's rule says: its contract types, its countries
  (codes, `domain/places.py`), its work modes and, for a profile that refuses full remote, its
  home area (`SearchArea`: the city's id, name and country, the radius in km). A filter that drops
  only what the code filters drop too is sent; one that also drops offers they keep as uncertain
  (a radius drops the offers that name no city) only by a search that keeps its first results.
  A city sent by its name is checked against the place the site says it searched, with the city
  table (`domain/cities.py`), the country searched instead with a warning when it differs; a
  radius in another unit is rounded up, never short of the area (LinkedIn's `search_places`).
- Register it with a `SourceSpec` that declares its display name, logo and a one-sentence
  description in English: the core and the interface do not change. A site of remote
  work only sets `remote_only`: a profile that refuses full remote leaves it out of the run.
- Translate the site's values to `SourceFacts`; read the site through `PoliteHttpClient` (or, for a source that imitates a browser, a client of its own inside its module, built as `AGENTS.md`'s proxy rule says: the environment's proxies ignored, `HTTP_PROXY` reached only on purpose, its address never in an error, a log or a test's output); raise
  only `SourceError`; never call an LLM nor touch memory.
- Offer text becomes Markdown and stays untrusted data.

## 3. What comes with it

- A case in `tests/test_source_conformance.py`, with synthetic fixtures in `tests/fixtures/`
  (never a real offer, company or person), declaring the `SourceFacts` fields the source fills; a
  rework keeps its case's fields, unless its decision says why one goes
  (`.claude/rules/sources.md`).
- Its switch, commented, in `src/indijobhunter/config/defaults/settings.yaml` (`enabled: false`
  for a source that should run only once switched on, such as a paid one), and its options in its
  options model, each a number with both bounds, named in its `SourceSpec` (`docs/sources.md`,
  "Add a source").
- A section in `docs/sources.md` with the full parameter table and the measured effects, each
  filter of the scope it sends or leaves out and why; its row in `docs/privacy.md` ("To the
  sources": what its search sends, a city and its radius included); its row in the README's
  "Current sources" table, with its logo; every list or count of the sites (the guide's "What
  it does" and its sources' section, and for a `remote_only` one the sites of remote
  work only in `docs/decisions.md`, `docs/parameters.md` and the contract's registration); its box and the "Offer sites" list of the
  architecture diagram, exported again (`.claude/rules/diagram.md`); its logo in
  `src/indijobhunter/sources/logos/` (and one for dark backgrounds if needed), which the API
  serves to the interface.
- Its test file in the `paths:` of `.claude/rules/sources.md`, so the rule loads with it.
- Then open its pull request (`AGENTS.md`, "Git"). A live check of a source is a run of it alone
  (`--source <name> --limit 5`), which keeps nothing, but it calls the site and the paid models:
  ask the user first.
