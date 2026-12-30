# Outputs

A run returns its result (`RunResult`: the summary and the offers, best first) to whoever started it, and sends its events to the output modules listed under `sinks` in the CLI's `settings.yaml`. Output modules are optional: with an empty list, the result is still returned. The API's runs ignore `sinks` and write to the database alone (`postgres_results`, below).

## The output format

The format is a versioned contract (each record's `schema_version`, `"1.0"`), defined in [`domain/output.py`](../src/indijobhunter/domain/output.py) as Pydantic models, so another program can rely on its fields.

**`QualifiedOffer`**, one record per offer:

| Field | Content |
|---|---|
| `schema_version`, `run_id` | The format's version and the run that emitted the offer. |
| `offer_id`, `title`, `published_at`, `sources`, `urls_by_source` | Identity of the offer; `sources` lists every source merged into it, `urls_by_source` the address where each one lists it (an aggregator's copy points to the site it took it from). |
| `signed_in_sources` | The sources of `sources` that found it only signed in, with an account of the user's (LinkedIn's signed-in search). A source absent here found it on its public pages, alone or besides the signed-in search: a public copy, in the same collection or merged later, makes it public, so what a public search finds is never undercounted. The mark is set when the offer is stored and by the copies merged into it; an offer found again under the same id is already known and keeps it. In the database: `offer->'signed_in_sources' ? 'linkedin'` for the offers LinkedIn found only signed in, `offer->'sources' ? 'linkedin' and not offer->'signed_in_sources' ? 'linkedin'` for those its public search found. |
| `status` | `qualified`, `excluded` or `error`. |
| `excluded_at` | The step that excluded it: `closed` (its source says it takes no more applications), `title`, `language`, `work_mode`, `contract`, `relevance`, `budget`, `daily_rate`, `duration`, `time_zone`, `fixed_price_rate` or `score` (scored under 50, its `score` kept), with `title_exclusion` for the term that matched and `offer_language` for the language detected. |
| `relevance` | The relevance rating (0 to 10) and its reason. |
| `extracted` | What the extraction read: client, daily rate or hourly rate, a monthly pay, a fixed price as numbers (the source's, else the text's, and none for a monthly pay) and the pay as written (`budget_text`), the duration (its words, `duration_text`, and its months), language, location, stack, contract types, the time zones it asks for with the words quoted, work mode (with the country and the remote limits, as codes, the words that set where the person works, `place_of_work`, and `mode_from_place_of_work` when the mode is the hybrid read from them, and the words that limit remote work to some regions). |
| `work_mode` | The work-mode verdict (`kept`, `excluded`, `uncertain`), its reasons (`work_mode_not_accepted`, `outside_home_area`, `country_not_accepted`, `remote_region_not_accepted`) and what is missing (`remote_policy`, or `place` for a hybrid or onsite offer whose place gives no city). |
| `effort` | For an offer whose only pay is a fixed price, under a profile with a minimum daily rate: what the model counted in its work, then the fewest and the most working days it takes (`effort_days_min`, `effort_days_max`, none when it could not count them), which the [fixed-price filter](parameters.md#the-fixed-price-filter) divides the price by. None for any other offer. |
| `score` | The 0-100 score with the rating and explanation of each criterion. |
| `unconfirmed_requirements` | What the profile requires that a qualified offer does not state, neither in its text nor in its source's facts: `work_mode`, `contract` or `duration`, when the profile accepts only some work modes, contract types or durations. The interface marks such an offer to check before applying. |
| `costs`, `total_cost_usd` | Tokens and cost of every LLM step spent on the offer, failed attempts included. |
| `error` | Why an LLM step failed on every attempt (`status: error`). |
| `candidate` | The offer as collected: text, the facts its source stated, and `found_signed_in` when its source found it only signed in. |

**Events**, in the order they are sent:

| Event | When |
|---|---|
| `offer_qualified` | An offer went through every step. Qualified offers come first, best score first, whether or not they leave a requirement unconfirmed (`unconfirmed_requirements`). |
| `offer_excluded` | An offer stopped at a filter, with `excluded_at`. |
| `offer_error` | An LLM step failed on every attempt. The offer is not recorded as seen, so the next run retries it. |
| `offer_merged` | A collected offer was recognised as an offer already known, with the rule that matched (`site_key`, `url`, `native_id`, `fuzzy`) and `found_signed_in` when its source found that copy only signed in. |
| `source_failed` | A source could not be read, with the kind of error. The other sources carried on. |
| `run_completed` | The run's summary: offers per source, and the qualified offers per source (an offer found on several counts for each); per source that searched by keyword, the offers each keyword found and how many of them the run qualified (with the copies merged into them); offers per status, merges, offers already seen (left aside as known), the new offers that stopped at each step (pre-filter, relevance, qualification) per reason (the filter that excluded them, or `error`), failed sources, the average score of the qualified offers, cost per step and total, and what the run learned from the triage (learned, reused, too few decisions or failed, with the decisions read and the preferences learned), how many days back a source with no cursor read (`lookback_days`), and the runs of its failed sources again (`reruns`), whose totals it includes: a rerun's `run_completed` carries the run it completed, under its id ([API](api.md#behaviour)). Each collected item is already seen, merged, or one of the offers per status, so what each step kept follows from these counts (the interface draws it as the run's funnel). |

## Included output modules

- **`json_files`** writes one folder per run, `output/<profile key>/runs/<UTC start time>_<run id>/` (the profile file's name for a CLI run), with `events.jsonl`, `offers.jsonl` (one line per offer, its last version) and `summary.json`. Each file is written atomically.
- **`console`** prints the run's result for a person: how many offers it kept out of those collected, a table of the kept ones, best score first (score, title, client, daily rate, work mode, link), why the others went, in words and by count (each exclusion's reason, such as the work-mode verdict, the title word, the language or the contract; offers a source listed twice, merged, or beyond a limited run's limit), a hint naming the most frequent reason when it kept none, the offers in error and the failed sources, a table of what each keyword kept and found on each source, then the cost per step.
- **`postgres_results`** writes the run and its offers to the database (`app.runs`, `app.offers`, one row per qualified offer, the excluded and failed ones being only counted in the run's summary; a merge adds its source to the stored offer; a dry run is recorded without its offers). It is not listed in the settings: the API adds it to the runs it starts (`extra_sinks`), whose own `sinks` are always empty (`CLI_ONLY_SETTINGS`). See [database](database.md).

## Delivery

While the run goes, each offer it qualifies is handed to every module as soon as its way ends (`emit_offer`, not for a dry run): `postgres_results` writes it, so the inbox shows it at once, `console` prints a line for it, `json_files` waits for the run's end. `emit` then delivers every offer again with the run's results, the sources merged into an offer included; a module that cannot take an offer at once only logs it.

Output modules run before memory is committed. If one raises, the run fails with `output sink '<name>' failed: <cause>` in the CLI, `the output '<name>' failed (the API's logs tell why)` in the API, which keeps the cause in its logs only, and nothing is committed: the next run redoes the work. Delivery is therefore at-least-once, and a module must accept receiving the same events twice.

## Add an output module

A module receives the typed events of a finished run, and each offer qualified while it goes:

```python
# src/indijobhunter/sinks/best_urls.py
from indijobhunter.domain.output import Event, OfferEvent, RunSummary
from indijobhunter.sinks.base import register_sink


class BestUrlsSink:
    name = "best_urls"

    def emit_offer(self, event: OfferEvent) -> None:
        """Nothing while the run goes: the best URLs are printed once it ends."""

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        for event in events:
            if isinstance(event, OfferEvent) and event.type == "offer_qualified":
                if event.offer.score and event.offer.score.score >= 80:
                    print(event.offer.score.score, *event.offer.urls_by_source.values())


register_sink(BestUrlsSink.name, lambda settings: BestUrlsSink())
```

Import it in `sinks/__init__.py`, then list it in `settings.yaml`:

```yaml
sinks:
  - json_files
  - console
  - best_urls
```

The factory receives the loaded `Settings`, so a module can read its own configuration. Notion, Slack or a periodic digest would be built this way.
