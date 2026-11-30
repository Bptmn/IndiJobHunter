---
paths:
  - "src/indijobhunter/sources/**"
  - "src/indijobhunter/config/defaults/settings.yaml"
  - "docs/sources.md"
  - "tests/test_{codeur,collective,free_work,freelancermap,himalayas,linkedin,upwork,welcome_to_the_jungle}.py"
  - "tests/test_source*.py"
  - "tests/fixtures/**"
---

# Sources

- A source is a standalone module, auto-discovered: `fetch_offers(SearchRequest) -> FetchResult`,
  optional `fetch_offer_details(OfferCandidate)`, `close()` releasing its clients once the run
  ends, registered with a `SourceSpec` that declares its
  display name, logo and a one-sentence description in English and French, and a label and a
  hint in both languages for each option, so a new one changes neither the core nor the
  interface. Every option but `enabled` is a number with `ge` and `le` bounds, its default in the
  options model: the Sources page sets them. It never calls
  an LLM nor touches memory, translates its site's values to `SourceFacts`, reads the site through
  `PoliteHttpClient` (a source that imitates a browser keeps its own client in its module:
  `docs/decisions.md`, "Which sites, and how they are read"), waits with its default `sleep`, `sleep_unless_the_run_ends`, so a
  stop ends its reading at once, and raises only `SourceError` (`CollectionStopped`, which the
  shared client and that wait raise when the run ends, passes through it). Adding one: the `add-source` skill.
- Send the profile's scope (contract types, countries, work modes, the home area and its radius)
  by the contract's rule (`docs/sources.md`, "The contract"): a filter that also drops offers the
  code filters keep as uncertain, only from a search that keeps its first results.
- Analyse a site like a reverse engineer before writing its module (the real site, every filter
  toggled, the network requests, the JavaScript bundles, each parameter checked with `curl`);
  never guess a parameter. Record the full parameter table and its measured effects in
  `docs/sources.md`.
- Read every value of a site's answer inside the code that turns errors into `SourceError` (a
  `KeyError` or a `StopIteration` outside it escapes as a crash), and never call `next()` there
  without a default; the conformance kit feeds every source answers of the wrong shape.
- A source that changes how it reads its site keeps filling every `SourceFacts` field the old
  reading filled, each asserted by its conformance case (`Case.facts`).
- Compute every figure written in `docs/sources.md` with a script over the raw data, never by
  hand, and state with it what measured it (client, address, date, sample), claiming nothing
  beyond that sample.
- A signed-in source uses an account the user chose; they put its session cookie or credentials
  in `.env` themselves. A cookie goes only to code you have read.
