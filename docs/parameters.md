# Parameters

A run takes these inputs, all checked before it starts. The CLI reads them from files:

| File | Versioned | What it holds |
|---|---|---|
| `profiles/<name>.profile.yaml` | no (only `example*.profile.yaml`) | Who you are, what you look for and exclude. |
| `profiles/<name>.keywords.yaml` | no (only `example*.keywords.yaml`) | The searches run by the sources that search by keyword. |
| `settings.yaml` | no (only `settings.example.yaml`) | The **settings**: only what you change over the defaults of the code ([the settings](#the-settings)). |
| `.env` | no (only `.env.example`) | API keys and other secrets. |

The API keeps the same parameters in its database instead, the settings included ([the API's settings](#the-apis-settings)); only the secrets stay in `.env`.

The example profile is commented key by key, and the defaults of the settings ([`config/defaults/settings.yaml`](../src/indijobhunter/config/defaults/settings.yaml)) comment which sources are on and each step's model. Every command reads the files through `FileParameterStore`, the files' origin of the parameters ([glossary](codebase.md#glossary)): a profile file is named `<name>.profile.yaml`, the name in lowercase letters, digits and dashes, and its keywords are found next to it. The name is the profile's key: its output folder is under it, so several profiles live side by side, one file each. The database holds one profile, under the key `profile`.

## Validation

Every file is validated by a strict Pydantic model (the settings laid over their defaults first): an unknown key is an error, never silently ignored. `validate` reports every problem at once, each with the full path of the faulty key:

```bash
uv run indijobhunter validate --profile profiles/me.profile.yaml --settings settings.yaml
```

```
me.profile.yaml: work_mode.acepted — Extra inputs are not permitted
settings.yaml: sources.linkedin.max_detail_requests — Input should be greater than or equal to 0
```

Source and output options are checked by the module that uses them, so `sources.<name>.<key>` errors name the right source. `run` performs the same checks before the first step, and the API before it saves the settings (`check_source_and_sink_options`).

## The profile

```yaml
identity:
  name: Alex Martin
  title: AI Automation Engineer
  summary: Freelance engineer building LLM agents...
  skills: [Python, LangGraph, RAG]
  experiences:          # positions, newest first: a role or a description each
    - {role: Freelance AI engineer, company: Self-employed, location: "Lyon, France",
       start: Jan 2023, end: Present, description: "- Built a support triage agent..."}
  languages: [fr, en]
looking_for: >-
  Missions where I build AI agents, RAG systems, MCP servers or business automations for
  companies.
avoid: Level-1 support, legacy maintenance without AI.
title_exclusions: [Testeur]
contract_types: [freelance]
durations: [intermediate, long]
min_project_budget: 1000
min_daily_rate: 550
work_mode:
  accepted: [full_remote]
  countries: [FR, "150"]
  residence_country: FR
  time_zones: {from_utc_offset: -1, to_utc_offset: 3}
cv:                     # optional: what a tailored CV shows beyond the identity
  email: alex.martin@example.com
  location: Lyon, France
  links: [github.com/alex-martin-example]
  education: ["MSc Computer Science, Example University, 2015 - 2017"]
  certifications: []
```

The web interface's onboarding starts from a profile of one's own, on the defaults (`config/own_profile.py`: freelance, full remote, no title word, no minimum rate or budget; hybrid would need a home city before the user chose it); for the CLI, a file is written by hand from `profiles/example.profile.yaml`. Every profile is scored on the same criteria, written against the profile and `looking_for` only (`work_fit`, `skills_fit`, `role_fit`, `clarity`, in `analysis/criteria.py`), so the profile holds none: what makes a score personal is what the user writes they look for.

What each part does, and where it acts:

| Key | Acts in | Effect |
|---|---|---|
| `identity` | relevance, score, triage summary, keyword generation, application draft, tailored CV | What the LLM steps know about you: who you are, what you did. Each position of `experiences` has a `role`, `company`, `location`, `start` and `end` (dates as you write them on a CV, "Apr 2023", "Present") and a `description` (1,500 characters at most), each optional but a position needs a role or a description; 20 positions at most. A profile file written before positions were structured, each experience a line of text, is refused: write each as `{description: ...}`, which is what the update did to the API's profile. |
| `cv` | tailored CV; its `links` also the application draft | What a CV tailored to an offer shows beyond the identity: `email`, `phone`, `location` and `links` (5 at most), added to the CV when it is drawn and never sent to a model, but for the links, which the application draft reads to show where an offer asks for examples of work, then `education` (6 lines at most) and `certifications` (10), which the CV's step reads and writes in English. No run reads any of it, so a change here never makes a run judge again what it excluded (`Profile.fingerprint`). |
| `looking_for`, `avoid` | relevance, score, triage summary, keyword generation, LinkedIn import; `looking_for` also the application draft and the tailored CV | What you look for, then what you want to avoid, in your own words (2,000 characters at most each): they tell the LLM steps the missions you want, which your past alone does not. A run needs `looking_for` (a profile can be saved without it: the onboarding saves the identity first, with both texts as the LinkedIn import guessed them, one `- ` line per point, or empty when filled by hand); `avoid` is optional. The relevance filter rates an offer that is clearly something to avoid 0 or 1, so it is dropped below the threshold; avoiding is not a scoring criterion, but the score's first criterion asks for work that is not something to avoid. The LinkedIn import reads `looking_for` to choose what of the profile comes first. |
| `identity.languages` | code, before any LLM call | The languages you work in (ISO 639-1 codes; "FR" or "fr-FR" is read as "fr", a name such as "French" is refused). An offer whose text is written in another language is excluded (`excluded_at: language`, with `offer_language`), as soon as its text is known: when collected for the sources that list full offers, otherwise once its detail page is read, before the extraction. The language is detected in code (langdetect) on at least 200 characters with a clear guess; a shorter text or an unclear guess keeps the offer. |
| `title_exclusions` | code, before any LLM call; keyword generation | Eliminatory: an offer whose title contains one of these terms is excluded (`excluded_at: title`). Whole words, case and accents ignored: `Test` does not exclude `Testeur`, so list the variants you mean. A term edge that is not a letter or digit needs no word boundary (`.NET` matches `ASP.NET`). No model applies them; of the LLM steps, only keyword generation reads them, to propose new ones. At most 50, of 60 characters each. |
| `contract_types` | sources, code | `freelance` (default), `permanent` (CDI), `fixed_term` (CDD), `internship`, `apprenticeship`. Sources that can filter by contract search only these. An offer whose stated contract types are all outside the list is excluded (`excluded_at: contract`), first on what its source states, then on what the extraction reads. An offer that states none is kept, marked to check (unless every type is accepted). The core treats every type alike; the interface does not offer the choice (freelance is the product's positioning), so only a profile file sets another type. |
| `durations` | code | The mission durations you accept among `short` (under 2 months), `intermediate` (2 to under 6) and `long` (6 months or more), all three by default. An offer whose duration is known and outside them is excluded (`excluded_at: duration`), first on the duration its source states, then on the one the extraction reads (a figure of months in the text, the longest it states: "3 to 6 months" is 6, "6 months renewable up to 18" is 18, and a renewal without a figure adds nothing). An offer that states none, neither on its site nor in its text, is kept, marked to check (unless all three are accepted); the inbox sorts it with the long missions unless it is a fixed-price project ([why](decisions.md#a-mission-that-states-no-duration)), but this filter never excludes it on that assumption. A short mission the text names without a figure ("mission courte", "a few weeks") is read as one month. |
| `min_project_budget` | code | A fixed-price project whose highest budget is at or below this amount, in euros, is excluded (`excluded_at: budget`): before any LLM call for an offer its source lists in full, once its detail page is read for one listed as a summary, and on the budget the extraction reads in the text when the source states none ("My budget is $1,500–$2,500"). A budget in dollars or pounds is compared in euros ([rates](decisions.md#pay-in-euros-dollars-and-pounds)); one in another currency, an offer with a daily, hourly or monthly pay and one without a stated budget are kept. A source's budget is checked before the text is read, so a monthly pay its source lists as a fixed price under this minimum is excluded there, as a budget: it pays a day under a usual freelance minimum anyway. Absent: no minimum. |
| `min_daily_rate` | code | An offer whose daily rate, the top of its range, is below this amount, in euros, is excluded (`excluded_at: daily_rate`), first on the rate its source states, then on the rate the extraction reads. A fixed price is held to it too, spread over the days its work takes ([the fixed-price filter](#the-fixed-price-filter)). An offer that states only an hourly rate is compared on that rate over an 8-hour day; one that states only a monthly pay, on that pay over 20 working days (`WORKING_DAYS_PER_MONTH` in `domain/money.py`: $2,500 a month is $125 a day), even when its source listed the amount as a fixed price ([why](decisions.md#what-a-source-states-prevails-over-the-text)), unless the offer is employment only, whose salary is no daily rate ([why](decisions.md#pay-in-euros-dollars-and-pounds)). A rate in dollars or pounds is compared in euros ([rates](decisions.md#pay-in-euros-dollars-and-pounds)), one in another currency never excludes; every rate is shown in its own currency. Only a known top excludes: an offer that states no rate, or only a floor ("from 450"), is kept. Absent: no minimum. |
| `work_mode` | sources, code | `accepted` lists the work modes you accept among `full_remote`, `hybrid` and `onsite`: an offer in another mode is excluded (`excluded_at: work_mode`), whatever its onsite days; one that states no mode is kept, marked to check (unless every mode is accepted). An offer whose text sets where the person works ("Localisation : Nantes") and never mentions remote work counts as hybrid, still marked to check ([why](decisions.md#what-a-source-states-prevails-over-the-text)). `countries` lists the countries where the offers are searched, one to five (`MAX_COUNTRIES`: LinkedIn runs one search per place and keyword, [costs](models-and-costs.md#costs)), as codes: ISO 3166-1 alpha-2 (`FR`), `"150"` for Europe and `"001"` for the whole world, each region standing for its countries (`domain/places.py`; a name such as `France` is read as its code, an unknown one is refused). The sources search these places, and an offer that does not say it is remote, located elsewhere, is excluded. `residence_country`, required, the country you live in, a country and never a region (`FR`, or a name): a remote offer reserved to residents of other countries is excluded ([work-mode filter](#the-work-mode-filter)). `home_area`, where you can go for hybrid or onsite work: `city_id`, GeoNames' id of a city of 15,000 people or more (the interface's city search finds it from its name; [the city table](#the-city-table)), and `radius_km`, from 1 to 500. A run needs it when `accepted` holds `hybrid` or `onsite` (`runner.py`, as it needs `looking_for`), with a city the table holds; a profile can be saved without it, and reads with a city a rebuilt table lost, which a run then refuses. `time_zones`, optional, the time zones you can work in ([time-zone filter](#the-time-zone-filter)). `countries`, `residence_country` and `time_zones` serve remote work: without `full_remote` in `accepted`, the sources search the home city's country alone (`WorkModePolicy.countries_searched`; an area across a border searches its own country only), and LinkedIn, whose searches keep their first cards, the home city within the radius, across a border too ([LinkedIn](sources.md#linkedin)), the time zones are not checked, and the interface does not ask them (what the profile holds is kept for a later return to remote work). |

### The fixed-price filter

A fixed price says nothing of the work it pays for: $3,000 is fair for a week of work and not for three months. So an offer whose only pay is a fixed price, its source's budget (`SourceFacts.budget_max`), else the one its text states (read by the extraction), with no daily, hourly or monthly pay stated by the source or read in the text, in euros, dollars or pounds, is held to `min_daily_rate` over the days its work takes (`analysis/effort.py`), once it passed the other filters of `qualify_offer` and before its score:

1. **A model counts the days** (step `effort`, [models](models-and-costs.md#one-model-per-step)): what the offer asks to deliver, each part's days for an experienced freelancer working 8 hours a day, and their sum as a range, the fewest and the most days (`EffortEstimate`: what it counted first, then `effort_days_min` and `effort_days_max`). An effort the offer states ("about 40 hours") is taken as it is. It reads the offer's title and text only: neither the price nor the site's expected duration, which would anchor the count, nor the profile nor the minimum, so it estimates and never decides. It answers no days when the work cannot be counted: a vague offer, a price for a part of the work the offer does not delimit, or ongoing work.
2. **Code decides**: the top of the price in euros divided by the fewest days (a single figure is both bounds); under the minimum, the offer is excluded (`excluded_at: fixed_price_rate`). An offer the model could not count is kept, as an unclear offer always is.
3. **The offer keeps the estimate** (`QualifiedOffer.effort`), and its page shows the days and what the price pays a day over the fewest, with what the model counted, so the estimate can be checked.

No call is made for any other offer, nor under a profile without a minimum daily rate. The minimum budget still applies first, on the total alone. A duration a site labels ("1 to 3 months") is never turned into days of work: it is a calendar window ([why](decisions.md#pay-in-euros-dollars-and-pounds)).

### The time-zone filter

`work_mode.time_zones` holds the time zones whose working hours you can work in, as UTC offsets in hours, west to east (`from_utc_offset: -1`, `to_utc_offset: 3` for someone in Paris who can also work UK or Gulf hours; each from -12 to 14). Absent: any time zone. Checked only when the profile accepts full remote: on site or hybrid near home, the hours are those of the place.

The extraction reads the working hours an offer requires when it ties them to time zones ("must work US Eastern hours", "at least 4 hours of overlap with CET"): the range of UTC offsets of the zones named, the hours of overlap when it gives a number, and the words that say so, which code checks in the offer's text (a requirement the text does not hold is dropped). Code then decides (`analysis/time_zone.py`): an overlap of so many hours widens the offer's range by the rest of an 8-hour working day (four hours with UTC-5 can be worked from UTC-9 to UTC-1), and an offer whose range does not meet yours is excluded (`excluded_at: time_zone`), before the score. An offer that names no time zone is kept, and is not marked to check, as most offers name none. No source states a time zone, so the filter runs only in `qualify_offer`.

### The work-mode filter

The LLM only reads the facts (the work mode, the country of the work, and for remote work the countries or regions where candidates must live, all as codes, with the words that set that limit, and the words that set where the person works); the decision is code, a place of work the text sets with no remote word reading as hybrid:

- **A mode not in `accepted`**: excluded, whatever the number of onsite days.
- **Onsite or hybrid, outside `home_area`**: excluded (`outside_home_area`). The offer's place is the source's locality (its key fact, usually the end client's), else the place the extraction reads in the text; it is read as a city of [the city table](#the-city-table), in the offer's country when it is known, else in the home city's ("Saint-Denis" is the one near Paris for someone living in France), else in a country the area reaches: with no country known, "Kent" for a home in England is no city (the county), never Kent in Washington, and "London" for a home in Paris is kept as uncertain until the extraction reads its country. A city farther from the home city than `radius_km`, as the crow flies, is out, and so is a place that gives only a country other than the home city's. A place that gives no city (a region such as "Île-de-France", a town under 15,000 people, nothing) keeps the offer (`uncertain`). The area decides alone, across borders too: Geneva is in an area of 40 km around Annecy, whatever `countries` holds.
- **No mode stated, in a country outside `countries`**: excluded (`country_not_accepted`). An offer that does not say it is remote and is located abroad cannot be done from where you work. Without `full_remote` in `accepted`, such an offer is judged by `home_area` instead, as for a hybrid one (`outside_home_area`): it could be worked neither remote nor on site elsewhere; inside the area, or with no place, it is kept, marked to check.
- **Full remote, accepted**: kept, unless it is reserved to residents of countries or regions that do not hold `residence_country` (`remote_region_not_accepted`): "100% Remote (Poland)" or "US only" for someone living in France, even with Europe in `countries`, which only says where the offers are searched; "Remote, EU only" or "anywhere in the world" fits. The limit counts only when the extraction quotes the words that set it, which code finds as whole words: at least two of the title or the text (a lone "US" is in any "join us"), or where the source says candidates must live (Himalayas' `candidates_based_in`); a limit the offer does not hold is dropped, as it would exclude. A source may state the limit itself, as codes (`SourceFacts.remote_regions`): Upwork's client names where it requires or prefers its freelancers, read from each relevant job's own query, and both exclude ([Upwork](sources.md#upwork)). A company's or a client's address, an office, a currency, the source's country or locality is no limit. An offer that states no limit is kept.
- **No mode and no country stated**: kept (`uncertain`): there is nothing to exclude it on.

The filter runs on what a source states in `pre_filter_offers`, on the work mode, country, locality and remote regions it states (Free-Work gives the first three, LinkedIn the locality and country, and the work mode when it is searched signed in), and again at the start of `qualify_offer`, once a source's details are read (Upwork's remote regions); then in `qualify_offer` on what the extraction read. An offer a source declares hybrid far from your home, or places in a country you do not work in, is therefore excluded before any LLM call, and one its source reserves to freelancers living elsewhere before the extraction (Upwork's, whose details are read after the relevance).

A profile that refuses full remote leaves out the sources of remote work only (Upwork, Himalayas; `remote_only` in their `SourceSpec`), whose every offer the filter would exclude: the run does not read them, and the Sources page says so. A run that names one of them (`--source upwork`), or whose sources switched on are all of them, is refused at its start rather than reading nothing.

### The city table

`src/indijobhunter/domain/cities.tsv.gz`, bundled with the package and read once per process (`domain/cities.py`; about half a second, and some 30 MB of the process's memory once read): GeoNames' cities of 15,000 people or more (31,783, from [GeoNames](https://www.geonames.org) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), modified: city sections such as Paris' and Lyon's arrondissements left out, columns and names in other scripts dropped), each with its id, name, first-level region, country, coordinates, population and the other names Latin-script languages write it with ("Varsovie", "Köln"). `scripts/build_city_table.py` builds it from GeoNames' files; run it again to bring it up to date (a city it drops, such as one fallen under 15,000 people, makes a run of a profile around it refused until the user chooses another). Nothing leaves the machine: the city search (`GET /cities`) and the filter read the table.

An offer's place is a site's free text: the reader strips a work mode or a department number in parentheses, a postal code, an arrondissement ("Paris 15e"), LinkedIn's "Greater ... Area" and "et périphérie", then reads each part as a name, parts split by commas, slashes, bars, semicolons, colons and " - ". Every city found counts: a job with offices in Paris and Lyon is judged on the nearest. A part that names a country is read as a city only when a city of that name lies in that country ("Luxembourg", "Monaco"); a bare two-letter code is no country ("GE" is a Swiss canton, "CA" a US state). A country alone excludes a hybrid or onsite offer only when the area reaches no city of the table in it: an area of 40 km around Annecy reaches Switzerland (Geneva). Measured on 2026-11-28 with this reader, on the hybrid and onsite offers of Free-Work, Collective.work and freelancermap (254, three days of an AI and automation profile's keywords) and of older CLI runs (822), 91 % and 86 % of the places gave a city; most of the others named a region ("Île-de-France", "Hauts-de-Seine") or a town under 15,000 people.

## The search keywords

The keywords are a parameter of the profile, in a file next to it: `profiles/me.profile.yaml` is searched with `profiles/me.keywords.yaml`.

```yaml
keywords:
  - LLM
  - IA générative
  - AI agents
  - automatisation
```

Each keyword is its own search in every source that searches by keyword, and the words of one keyword are all required: prefer one or two words, 40 characters at most each. A list holds 10 keywords at most, in the interface as in a file (`MAX_KEYWORDS`): the searches make most of a run's time and cost ([costs](models-and-costs.md#costs)). LinkedIn searches by meaning rather than literally: it reads a short or common word loosely ("IA" alone, "agent IA", "MCP") and fills its results with offers from other trades ([sources](sources.md#the-guest-search-measured)). The file is yours to edit; a run reads it as it is and never calls an LLM for keywords. It is required only when an enabled source searches by keyword.

`keywords --generate` proposes a first list from the profile's identity, `looking_for` and `avoid` (one call of the `search_keywords` step; at most 20, among which the interface lets the user keep 10, and the CLI writes the first 10 to the file, printing the others), in order of priority: mission titles and kinds of mission, as an offer's title or description names the work, first those of what the profile looks for, in French and English when the market uses both, then those its skills open, and last at most two broad terms of the field, only when they find what the precise ones miss; never terms generic beyond the field nor short or common words LinkedIn would read loosely. A tool appears only inside a title ("consultant SAP") or alone when the boards title offers after it, the mission being to set it up or build with it: a tool the person only uses, such as a scheduling or form app, finds offers of every trade or none, so the prompt asks never to propose it, even when the profile cites it (no code drops one). The same call proposes up to 10 new title words, from the profile and the title words it already has, which the command prints for the user to add to `title_exclusions` (the interface adds them one by one); code drops any the profile already has or that would match a keyword, a skill, the profile's title or what it looks for. It prints the model's rationale and the cost. Without `--generate`, the command shows the file; `--overwrite` replaces an existing one.

```bash
uv run indijobhunter keywords --profile profiles/me.profile.yaml --settings settings.yaml --generate
```

When the list changes, the sources that search by keyword read the last day again (`DEFAULT_LOOKBACK_DAYS`), so offers published before a new keyword existed are found; a change of the profile has every source read it again, and the offers a former profile excluded are judged again ([memory](memory.md#what-memory-holds)). Each source remembers the list it last read its whole window with: while a source failed, stopped at its page limit or left offers in error to retry, that source reads the window again on the next run, and a source left out of a run catches up once it is back.

## The settings

One object, `Settings` (`config/settings.py`), holds how the app runs and what the user chooses around the runs: the sources and their options, a model per LLM step, the relevance threshold, the daily run and its time, the lowest score the inbox shows, when offers move to its archive and the time zone; for the CLI, also where its memory and its outputs go.

### Defaults and overrides

Every setting has a default in the code, and one only: [`config/defaults/settings.yaml`](../src/indijobhunter/config/defaults/settings.yaml) for which sources are on and each step's model, commented key by key, each source's options module (`sources/<name>.py`) for what it reads, and the fields of `Settings` for the rest. What is stored is only what differs from the defaults (`overrides_of`), and it is read laid over them (`settings_from`): a mapping is merged key by key, any other value replaces its default. So `sources: {linkedin: {max_results_per_keyword: 15}}` changes one option and keeps LinkedIn's others, and a list is replaced whole. A step's model travels as a block: `models: {score: {model: ...}}` names a model of its own, whose output format is its own or the code's default one, never that of the default model, and it is stored whole, so a later default model never lends it its format; the step keeps its default fallback, unless the change names one (`fallback: null` for none). A default changed in the code reaches every install that kept it, and a value set back to its default is no longer stored, so it follows the code again ([why](decisions.md#one-settings-object-defaults-in-the-code)).

| Key | Default | What it sets |
|---|---|---|
| `sources.<name>` | every source on | Each source's options ([sources](sources.md)): `enabled`, a boolean (`enabled: false` switches a source off), and numbers that size what it reads, each between the bounds its module sets (`number_options`), as a click on the Sources page may set them. At least one source. |
| `models.<step>` | one per step: the [benchmark](models-and-costs.md#model-benchmark)'s choice for the offer steps | The step's model by its OpenRouter id (`model`, optionally `structured_output`), with its fallback; every step has one. Another model can change a lot what a run costs ([models and costs](models-and-costs.md)). |
| `relevance_prefilter.threshold` | 5 | The light relevance filter: offers rated below the threshold (0 to 10) are excluded. An offer rated on the summary its source lists is rated again on its full text and its source's facts, after its detail page, with the same threshold. |
| `daily_run_enabled` | false | Whether the API starts the daily run ([API](api.md#the-daily-run)); runs on demand stay. Off until the user switches it on, as a run spends their model credit. |
| `daily_run_time` | `07:00` | Time of the daily run, in `time_zone`, without an offset. |
| `daily_run_due_from` | none: any day | The daily run's first day, in `time_zone`, never sent: drawn by the code when the daily run is switched on or moved (its time or `time_zone`), today while that time is still to come, else tomorrow, and cleared when it is switched off, so a change never starts a run at once ([API](api.md#the-daily-run)). |
| `time_zone` | none: UTC | The user's time zone, an IANA name (`Europe/Paris`), which the time of the daily run, the morning report's and the inbox's offers new today follow; the interface saves the browser's at the first visit, the Settings page changes it. A name the system does not know is refused. A country does not give it (the United States hold six), so it is not taken from the profile. |
| `min_score_shown` | 50 | The inbox hides the offers left to review scored below it (50 to 100: an offer scored under 50, `MIN_SCORE_KEPT`, is never stored); they stay stored, and one the user decided on always shows. Set in the inbox, beside its filters, by steps of 5. |
| `archive_after_days` | 15 | The inbox moves an offer found longer ago to its archive, whatever its status but applied (1 to 15, `MAX_ARCHIVE_AFTER_DAYS`). |
| `output_dir` | `output` | Folder of the `json_files` output. |
| `sinks` | `[json_files, console]` | A CLI run's output modules, in order. May be empty: the run still returns its result. See [outputs](outputs.md). |

The run reads the sources, the models, the threshold and, in the CLI, the outputs; the others act around it: the inbox reads the lowest score shown and when offers move to its archive, the API's scheduler the daily run and the time zone, which the morning report and the inbox's new offers follow too. None of them reaches the LLM steps' texts, always in English.

A setting or a source removed or renamed in the code takes what is stored of it along, in the same change: a migration rewrites the stored overrides of every install, and no reader of the former name is kept ([decision](decisions.md#what-an-update-does-to-an-installs-data)). A source the code does not know is refused, switched off or not, so a typo never leaves a source read.

What never changed from one deployment to the next is a constant of the code, beside what it serves: the sites' addresses and pauses (`sources/`), the models' temperature (0), timeout and output caps (`llm/client.py`), the morning report's time (09:00, `api/health_report.py`), parallel branches (`graph/build.py`), memory's 30-day window and the deduplication (`memory.py`, `dedup.py`), keywords and title words proposed (20 and 10, `analysis/search_keywords.py`), the offers' retention (30 days) and the request rate per address (`api/`).

### The CLI's file

`settings.yaml` (`--settings` for another file) holds only what the user changes over the defaults, each key under its full path: a source's option under `sources.<name>`, a step's model under `models.<step>`. [`settings.example.yaml`](../settings.example.yaml), to copy by hand, sets the CLI's outputs and shows a commented example. The file must exist; empty, it runs on the defaults. `validate` and `run` check it laid over the defaults, each problem on its key's path ([validation](#validation)).

### The API's settings

The API has no settings file: its settings live in its database, the single row `app.settings`, whose `overrides` hold what differs from the defaults ([database](database.md#schemas-and-tables)), read and written through `PostgresParameterStore` and set in the interface ([Sources and Settings pages](interface.md#screens)).

- `GET /settings` returns the settings that apply: the defaults with what the user changed, every source with its options.
- `PATCH /settings` takes only the fields that change, laid over the settings in force as these are over the defaults, checks the result's sources as a run would (`check_source_and_sink_options`), and stores only what differs from the defaults ([API](api.md#parameters)). The interface sends each change alone, so a default no field changed keeps following the code, even in a page loaded before a new version.
- A change reads and writes the row in one transaction that holds it (`change_settings`): two changes at once, the time zone the interface saves while a switch saves, both apply.
- It refuses the CLI's fields, `output_dir` and `sinks`: the API keeps its runs' results in its database and adds its own output to each run, so neither is stored and the settings' outputs read as none (`CLI_ONLY_SETTINGS`, [outputs](outputs.md)).
- It refuses `daily_run_due_from` too, which the code draws from the daily run's changes (`SET_BY_THE_CODE_SETTINGS`, below).
- The settings name the sources and the models, never a key: the secrets stay in `.env` ([environment](#environment)).

Two pages of the interface set every setting but the CLI's, the onboarding's last step offering the daily run too and the inbox the lowest score it shows: the Sources page, the sources' switches and, folded under each, its options (their labels, hints and bounds from `GET /sources`); the Settings page, the daily run and the relevance threshold, when offers move to the archive, each step's model and its fallback, picked from [OpenRouter's list](models-and-costs.md#openrouters-list), and the time zone ([screens](interface.md#screens)). With the API, the profile and its keywords live in the database too ([database](database.md)), and `PostgresParameterStore` also reads the user's decisions of the last two weeks in the inbox for the run's [triage summary](run-graph.md#the-summary-of-the-triage).

## Environment

`.env` is loaded by every command:

| Variable | Needed for |
|---|---|
| `OPENROUTER_API_KEY` | Every LLM step, all through OpenRouter. A missing key is reported before the run starts. |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` (or `LANGSMITH_AGENT_ID` and `LANGSMITH_AGENT_ENVIRONMENT`), `LANGSMITH_ENDPOINT` | Optional tracing, see [observability](models-and-costs.md#observability). |
| `INDIJOBHUNTER_DATABASE_URL` | The API started by hand: the database it owns, which holds the parameters, results and memory ([database](database.md#access)); the compose file gives the API its own. |
| `INDIJOBHUNTER_APP_PASSWORD` | The API: the web interface's password, 15 characters at least and random rather than a phrase (`openssl rand -base64 18`; `./start.sh` generates one for the whole app), without which it does not start ([API](api.md)). |
| `LINKEDIN_LI_AT`, `LINKEDIN_JSESSIONID` | Optional: the user's LinkedIn session, for its signed-in search ([giving LinkedIn a session](sources.md#giving-linkedin-a-session)). |
| `HTTP_PROXY` | Optional: a proxy (`socks5://` or `http://`, with its login), through which a request a site blocks is retried at once and one it refuses for now at its third refusal in a row, on a new proxy session when the site refuses the proxy's address too: LinkedIn's guest pages on a server, which LinkedIn rate-limits there (its signed-in search never does), and a site that checks a server's address with Cloudflare, as Upwork does for its pages, and at times for its search and its visitor token's address too ([decision](decisions.md#http_proxy-fallback-for-cloudflare-blocked-sources)). |

The API's variables, and those the compose file reads (the database's password, the interface's address): [HTTP API](api.md), [deployment](deployment.md#the-variables).
