# Sources

A source module reads one site and returns its offers in the common format. Eight sites, one module each:

| Source | Site | What it reads | Searches by keyword | Detail page |
|---|---|---|---|---|
| `free_work` | Free-Work | Public JSON API of job postings | yes (or the whole feed) | not needed: offers are complete |
| `linkedin` | LinkedIn | Its job search, public, or signed in with the user's session | yes | yes, for relevant offers (public pages) |
| `codeur` | Codeur.com | Public RSS feed of client projects | no: every new project | yes, for relevant offers |
| `collective` | Collective.work | Its search page's own API (GraphQL) | yes | not needed: offers are complete |
| `freelancermap` | freelancermap | Search page (JSON embedded in the page) | yes | not needed: offers are complete |
| `himalayas` | Himalayas | Public search API (documented) | yes | not needed: offers are complete |
| `welcome_to_the_jungle` | Welcome to the Jungle | Public API of its job preview, no account | yes (a job title, read by meaning) | yes, for relevant offers |
| `upwork` | Upwork | Its public job search (GraphQL), signed out through a browser's fingerprint | yes | not needed: offers are complete |

Each one is enabled and tuned under `sources.<name>` of the settings: whether it is on by default is in [`config/defaults/settings.yaml`](../src/indijobhunter/config/defaults/settings.yaml), its options and their defaults in its module's options model, and a change goes in the CLI's `settings.yaml` or, for the API, on the Sources page ([parameters](parameters.md#the-settings)). Every option but `enabled` is a number with both bounds, and the module names it for the interface (`options_text`: a label and a hint in English and French), so a click never sizes a run without a limit.

Every site was analysed before writing its module (its public API, the network requests of its pages, its JavaScript), and every request is one the site serves to visitors, except LinkedIn's signed-in search, made with an account the user chose. A site that refuses other clients may be read as a browser, by code imitating one or through a paid scraping service: Upwork is the only such site, read by imitating a browser ([decision](decisions.md#which-sites-and-how-they-are-read)). A site's `robots.txt` and terms of use are left to whoever runs the app to weigh, and each source can be switched off ([decision](decisions.md#sources-as-standalone-modules)).

## The contract

A source is deterministic code, defined in [`sources/base.py`](../src/indijobhunter/sources/base.py):

- **`fetch_offers(request) -> FetchResult`.** Every source receives the same `SearchRequest`: `since` (return the offers published after it), `keywords`, the profile's `scope` (contract types, countries as codes, accepted work modes, and the home area of a profile that refuses full remote, `SearchArea`: its city's id in the city table, name and country, and its radius in km). Of what its search supports, it sends a filter that drops only offers the analysis filters would drop too; a filter that also drops offers they keep as uncertain (a radius drops the offers that name no precise city) only when its search keeps its first results, as the first results of a search narrowed to where the filters keep are then mostly offers they keep: LinkedIn sends the home area, Free-Work's radius is not sent ([decision](decisions.md#the-countries-where-one-can-work)). A city sent by its name is checked against the place the site says it searched, with the city table, the country searched instead when they differ, and a radius in another unit is rounded up, never short of the area ([LinkedIn](#linkedin)). It may ignore the rest, since the analysis filters apply all of it. It returns the offers of its result pages (`RawItem`, with their `facts` in the common format), the cursor to resume from, and whether it stopped before reaching `since` (`truncated`). A source that searches by keyword lists on each item the keywords that found it (`RawItem.keywords`, in the order searched): the run counts from them what each keyword found and qualified on each source. A source that signs in marks the items only its signed-in search found (`RawItem.found_signed_in`; an item its public pages list too is public), which the stored offer keeps ([outputs](outputs.md#the-output-format), `signed_in_sources`).
- **`fetch_offer_details(offer) -> OfferCandidate`**, for sites that list only a summary. It completes one offer from its detail page and sets `has_full_details`. The graph calls it only for new offers that passed the relevance filter, one at a time per source, so no request is spent on an offer already seen or off-topic. The default returns the offer unchanged.
- **`supports_keywords`**: True when `fetch_offers` narrows its search with the keywords.
- **`close()`** releases what the source holds open, its HTTP clients. The run closes the sources it built when it ends, completed or failed, since the API builds new ones for every run. The default holds nothing.
- **Registration**: `register_source(SourceSpec(name, options_model, factory, url_key, display_name, logo, logo_on_dark, description, options_text, remote_only))`. `url_key` returns the key shared by every URL variant of one of the site's offers, which the exact deduplication uses. `display_name` and `logo` are how the interface shows the source: the site's name as people write it, and its own icon (square, SVG or PNG, under 20 KB, an SVG's drawing inside its `viewBox`, which the conformance kit checks, since a drawing past it is cut) in `sources/logos/`, with `logo_on_dark` when the icon is too dark to read on the dark theme; `description` is what the site offers, one short sentence in English and in French (`{"en": ..., "fr": ...}`), shown beside each source where the user chooses them (the Sources page, the onboarding's last step included). `options_text` gives each option but `enabled` its label and hint in both languages, for the Sources page. `remote_only` marks a site of remote work only (Upwork, Himalayas): a run whose profile refuses full remote leaves it out (`runner.py`, [parameters](parameters.md#the-work-mode-filter)), and the Sources page says it is read only while the profile accepts full remote. The API serves them (`GET /sources`), so the interface knows no source. Factories must not touch the network, since `validate` builds them.
- **Errors**: a source raises only `SourceError`, whose kind (`network`, `access_denied`, `unexpected_format`) ends up in the `source_failed` event; the other sources carry on.
- **Never an LLM, never memory.** A source translates its site's values to `SourceFacts` (a Free-Work `remoteMode` of `partial` becomes `hybrid`), so the analysis never sees a site's own vocabulary.
- **The key facts come first.** What a site states in its structured fields (location, work mode, contract, a rate or a budget in the site's currency, company; the currency is an ISO 4217 code in `SourceFacts.currency`, none meaning euros) prevails over what the extraction reads in the text, which only fills what the source leaves out: the site's location is usually the end client's, while the text often presents an intermediary (an IT consultancy, a recruiter) and its own headquarters. Two exceptions: a free label set by the poster (a key of `extra` ending in `_label`, such as LinkedIn's "Full-time"), which the text overrides, and the language, which some sources set from the site rather than the offer.
- **The mission's duration**, when a site states it, is `SourceFacts.duration`, one of three buckets: `short` (under 2 months), `intermediate` (2 to under 6) and `long` (6 months or more), from `duration_of` for a site's months. Free-Work's `durationValue` and `durationPeriod` (`month`, `year`, `day`: the values of 600 freelance postings on 2026-11-17), freelancermap's `duration` (months), Welcome to the Jungle's `contract_duration_max`, else `contract_duration_min` (months), and Upwork's expected duration label ("Less than 1 month" short, "1 to 3 months" intermediate, "3 to 6 months" and "More than 6 months" long). A range takes the bucket of its longest bound ([decision](decisions.md#eliminatory-decisions-are-code)). A site that labels the duration in words gives them too, as `SourceFacts.duration_text` (Upwork's label), which the inbox shows. The other sites state none; the extraction reads it in the text.
- **The text keeps its layout.** A site's HTML description becomes Markdown (`html_to_markdown` in [`sources/html.py`](../src/indijobhunter/sources/html.py)): paragraphs, headings, lists, bold and italics stay, links keep their text only, images, scripts and styles go. The interface shows it as the site does, and the LLM steps read the same structure.

Sources read their site through [`sources/http.py`](../src/indijobhunter/sources/http.py), a polite HTTP client each module configures: it spaces the requests of a collection (fixed or random delay), retries HTTP 429, 5xx and the statuses or redirects the site uses to refuse after each of the module's waits, logging each retry with the page (host and path, never the query) and the status, returns None for a missing page (HTTP 404), and turns every other failure into a `SourceError`. A refused answer's `Retry-After`, in seconds, lengthens a wait up to the module's longest, so a site's own figure is honoured within the module's bounds. A network failure a moment may cure (a timeout, a refused or reset connection, a server that hung up) is retried after the same waits, logged with its type, so one late in a long collection does not lose the pages read before it; an unsupported address, a redirect loop or an undecodable answer is not. Every request carries an honest user agent with a link to the project, except LinkedIn's signed-in search ([LinkedIn](#linkedin)). Upwork keeps its own client in its module instead ([Upwork](#upwork)).

**A run that stops** ends its sources' reading at once. The graph sets `reading_until_the_run_ends` (`sources/base.py`) around each call to a source, its collection or a detail page; the client looks at it before each request, retries and resends through the proxy included (the shared client and Upwork's own, whose pace alone would miss it after a request of 3 seconds or more), and every module's default `sleep` is `sleep_unless_the_run_ends`, which sleeps a second at a time and looks at it after each, so the pace between two requests (up to 20 seconds signed in to LinkedIn) and the waits after a refusal (up to a minute) end within a second. Either raises `CollectionStopped`, a `BaseException` as `KeyboardInterrupt` is, so no module's `except Exception` reads past it; the run's node turns it into the run's stop or pause, and a stopped run commits nothing ([stopping a run](api.md#behaviour)). A source called outside a run (a test, the benchmark) reads to its end. A new module keeps that default `sleep`, which a test checks for every registered source.

**The proxy fallback** is shared, because it is not specific to a site: with `HTTP_PROXY` in the environment (the operator's own proxy, its address in `.env`), a request a site refuses with Cloudflare's check or an access refusal (HTTP 401 or 403) is retried through that proxy, on a second client routed through it, spaced like any other request of the collection. When the site refuses the proxy's address too, a fresh client, whose new connections a rotating proxy serves from another address, sends the request once more and serves the later ones, once per request: then a block fails the request and a refusal is waited out. A request the site refuses for now (HTTP 429, a status of its own such as LinkedIn's 999, a redirect to a sign-in wall) is waited out after the module's first two waits and sent through the proxy at its third refusal in a row (`REFUSALS_BEFORE_PROXY`), the same rule for every source, Upwork's own client included ([Upwork](#upwork)); the refusals are counted per request, so a site that slows a reader down now and then is only waited out, and a module gives two waits at least. The refusals are counted in a row: another answer between two (a 5xx) starts the count again. A 5xx, the site's own failure, is only waited out, and with the shared client a proxy that fails after a switch for a refusal for now (out of credit, down, its login refused) or an address the client cannot take, hands the requests back to the direct address and its waits for the rest of the run. Every source that reads its site through `sources/http.py` gets it, except LinkedIn's signed-in search, whose session never leaves the machine's address ([LinkedIn](#linkedin)), and the direct Upwork module reads the same variable for its own client. Only `HTTP_PROXY` is read (`HTTPS_PROXY` and `ALL_PROXY` are not), and the client builds its clients with httpx's environment ignored, so the proxy is a fallback and never the default (`SSL_CERT_FILE` and `SSL_CERT_DIR` are ignored too, a private certificate authority needing its own trust store). A client that has switched to the proxy stays on it for the source's later requests of the run, its detail pages included: the requests after the refusal are paid for, where the ones before it were served directly ([why](decisions.md#http_proxy-fallback-for-cloudflare-blocked-sources)). The switch and each fresh proxied client are logged with the page, the request's rank since the collection started and how the site refused it (Cloudflare's check or the status), which says how far the site served the address before refusing it; Upwork's module logs its reason and rank too. A proxy address the client cannot take (an unknown scheme, a `socks5://` without the `socks` extra, a malformed port) fails the source rather than escaping as an unexpected error, except after a refusal the source would otherwise wait out, which it then waits out. The proxy URL (which carries the provider's credentials) is never logged, and a request that fails through the proxy reports only the failure's type. The fresh client can reach another address only through a rotating proxy (a new address for each new connection, which providers call rotation per request and set by default; expected from how such proxies work, not measured here); a sticky session (one address for a set time, chosen in the login or the account) sends the second attempt from the address just refused ([decision](decisions.md#http_proxy-fallback-for-cloudflare-blocked-sources)).

## Free-Work

Free-Work's public API (`/api/job_postings`) returns complete offers with structured fields: remote mode, contract types, daily rate, skills, location, duration.

- **Collection.** One query per keyword (`searchKeywords`, sorted by date with `order=date`), each paged down to the cursor, merged by offer id. The cursor is capped at the start of the collection, so an offer published while the queries run is not skipped. Without any keyword, it reads the whole feed, its cursor capped the same way.
- **Key facts.** `remoteMode` (`full`, `partial` as the page's "Télétravail partiel", `none`) is the work mode, and `contracts` the contract types (the page's "Freelance" badge is `contractor`). Free-Work itself leaves the work mode empty on about 40 % of its offers (42 of the 100 newest on 2026-11-09). Aggregators copy its offers (Collective, through Indeed, without these fields): the deduplication analyses the offer from Free-Work when both list it ([run graph](run-graph.md#deduplication)).
- **Filters sent.** The profile's contract types become the API's `contracts` filter (`freelance` becomes `contractor`). No remote, location or rate filter is sent: offers without a declared remote mode would be lost, and about 70% of offers state no rate.
- **Its place filters, not sent.** `locationKeys`, a place's key from `GET /api/locations/search?search=<name>` (`fr~nouvelle-aquitaine~gironde~bordeaux`, with the place's country and coordinates), and `locationRadius`, in km (10 to 200 in its page), are honoured: measured on 2026-11-29 with `httpx` from a residential address (`data` and `IA`, freelance, around Bordeaux, Lyon and Paris at 10, 30, 100 and 200 km, 300 offers each at most), no offer lay beyond the radius, and every offer of the same search in France within 30 km of the city came back at 30 km. They are not sent, for a profile with a home area either: the source reads every offer of each keyword down to its cursor, so the home-area filter loses nothing, while 120 and 107 of the 300 newest offers of these searches in France named no city ("Île-de-France", "Paris" as a department, "France"), which the radius keeps only when the region's centre falls within it (around Paris at 30 km: 36 of 78 and 52 of 96 offers placed in Île-de-France alone, none of the 6 and 5 placed in France alone), and which the filter keeps as uncertain.
- **Limits.** `max_pages` per query (100 offers a page); a collection that stops there is `truncated`.
- **A refusal keeps what it read.** A refusal that outlasts the retries (or HTTP 401, 403, a network failure) keeps the offers of the pages already read and holds the cursor, so the next run reads the window again; the collection counts as truncated, so its window is not marked as read, and the refusal shows only as a warning in the log and the trace's `truncated`, not among the run's failed sources. A failure before any page was read, or an answer in another shape, fails the source.

## LinkedIn

The job search linkedin.com serves visitors, with no account and no cookie; and, when the user gives a session, the same search as LinkedIn's own web app sends it signed in, whose cards state each offer's work mode. Both read the same query: LinkedIn's search reads its words, and ignores its work-mode filter signed in as signed out ([measured](#the-signed-in-search-measured)).

- **`fetch_offers`.** `GET /jobs/search` lists the first 60 offers of a search in one request, as HTML cards (title, company, location, date). One request per keyword and per location, over a date window from the cursor (plus a margin of 2 hours for LinkedIn's indexing delay, `LOOKBACK_MARGIN_HOURS`, a year at most). The query is the keyword, with "freelance" when the profile accepts only freelance and "remote" when it accepts only full remote (`search_query`), the words LinkedIn's search reads where it ignores its filters. The locations: the English name of each of the profile's places, however many (a region such as `Europe` besides its countries, whose results it does not hold; `Worldwide` when the profile names none; a profile names 5 places at most, [limits](api.md#limits)); for a profile that refuses full remote, its home city instead ("Bordeaux, France"), with the area's radius as `distance`, in miles rounded up, so the cards kept are near home rather than across the country, where the filter would drop most of them ([measured](#the-guest-search-measured)). The city is checked once a collection on the public results page: the place it says it searched must be the same city for the city table, in any of its names and with the country it names ("Bordeaux, Nouvelle-Aquitaine, France", "Cologne, North Rhine-Westphalia, Germany" for Köln, not Lille in France for Lille in Belgium); otherwise the country is searched instead, and a warning says so. The first `max_results_per_keyword` cards are kept. A location LinkedIn does not know is replaced by the United States without a word: when the search bar of the results page shows another place than the location asked, its offers are skipped and a warning is logged. A job posted once per city (same title and company) is kept once.
- **Key facts.** The result card gives the company and the location (the top card's location, often the end client's country or city, as "Czechia" for an offer whose text presents a US company; its last part gives the offer's country when it names one, which the country filter applies before any LLM call); the detail page adds the criteria and, on some offers, a pay range. A range in euros per day ("€550.00/daily - €600.00/daily") is the offer's daily rate; any other range (a salary, a rate per hour, another currency, or a daily rate the poster filed per year, "€400.00/yr - €500.00/yr") is a label the text overrides (`pay_label`). LinkedIn shows guests no work mode: the signed-in search reads it on its cards; otherwise the extraction reads it in the text, as it reads a rate the page does not state ("£600 - 700 p/d").
- **The signed-in search.** When `LINKEDIN_LI_AT` and `LINKEDIN_JSESSIONID` hold a session ([giving one](#giving-linkedin-a-session)), `fetch_offers` reads `GET /voyager/api/voyagerJobsDashJobCards` instead of the results page: the job cards of the web app's search, through its internal API (Voyager). One request per keyword and place, with the same query, the same date window, the same distance around a home city (`distance:List(<miles>)` among its filters, [measured](#the-signed-in-search-measured)) and `max_results_per_keyword` cards: the search's first page only: a run that read up to 120 cards in five places, instead of 30 in one, collected more than four times the offers for about as many qualified ([measured](#the-signed-in-search-measured)). No work-mode filter, which LinkedIn stopped reading by 2026-11-20 ([measured](#the-signed-in-search-measured)), so the cards come in every work mode and the pre-filter drops those the profile refuses. Each card's location line ends with the work mode ("Paris, Île-de-France, France (Hybrid)"), which becomes the offer's `remote_policy`, a key fact the extraction does not override. A place is searched by its LinkedIn id, which the public results page gives for its name: one guest request per place and collection; a place the page gives no id for is searched as a guest (a warning says so), and a refused page stops the collection as any guest refusal does. Detail pages stay guest pages, so the account only searches: one request per keyword and place (50 for 10 keywords and 5 places, about 12 minutes at the pace below, each place adding to the run's length and to what the account searches). Its cards are marked as found signed in, unless the public page lists the job too in the same collection (after a fallback, or for a place searched as a guest), and the offer stored keeps the mark (`signed_in_sources`), so the public search's own results can be measured without them.
- **Signed in, like a person.** The requests are 8 to 20 seconds apart, the searches (a keyword in a place) in a new random order each collection, with the headers LinkedIn's web app sends from a desktop Chrome: a session sent with the project's user agent would stand out at once. A failure (a redirect to the sign-in or a checkpoint page, HTTP 401, 403, 429, 999 or 5xx, an answer without job cards) is never retried, nor sent through `HTTP_PROXY` (the session would appear from a second address right after a refusal, and an ended session is no address's fault): the guest search takes over for the rest of the collection, the cards already read are kept, and a warning says what to do (renew the two variables after a refusal, update the source after an unexpected answer). A value of the two variables that is no cookie value (pasted with a space or typographic quotes) is refused at the start with a warning naming the variable, so the search stays signed out.
- **`fetch_offer_details`.** `GET /jobs-guest/jobs/api/jobPosting/{id}` gives the full description, the criteria (seniority, employment type, job function, industries) and the pay range, within `max_detail_requests` per run; beyond, or once LinkedIn refuses, an offer keeps its summary.
- **What LinkedIn ignores.** Guest searches ignore the filters on work mode, contract type and sort order, those of a signed-in search included, and since 2026-11-20 the signed-in search ignores its work-mode filter too, and the search is an AI search that reads the query's intent (measured below): when the profile accepts only freelance, the word "freelance" is added to each query, and "remote" when it accepts only full remote; the analysis filters do the rest. The poster's employment type is often wrong (freelance missions are labelled "Full-time"), so it is a label the text overrides (`employment_type_label`), never a contract type, for the extraction as for the full-text relevance pass. `OR` is not a union (the stronger term crowds out the other), so each keyword stays its own search; and a region does not replace its countries (its results are another selection, not the sum of its countries', signed out as [signed in](#the-signed-in-search-measured)), so every place of the profile is searched, a region besides its countries (France and Europe).
- **Pacing.** A random delay of 1.5 to 3 seconds between requests (100 detail pages read 0.8 to 2.5 seconds apart met no refusal from a residential address, see below; from the production server on 2026-11-08, about one request in ten was refused at that pace, and LinkedIn took 82 % of that run, 290 seconds for 30 searches and 343 for 62 detail pages). A refusal (HTTP 429 or 999, or a redirect to the sign-in wall) is retried after 15 then 60 seconds, each retry logged with the page and the status, and, refused a third time with `HTTP_PROXY` set, sent through the proxy, which then serves the guest requests of the rest of the run, as any source's ([the proxy fallback](#the-contract)); a persistent one keeps what was read and holds the cursor, so the next run reads the window again. On 2026-11-25 and 26, without the proxy, the production server's detail pages, read right after a signed-in collection of 33 requests, were refused on 10 of 63 and on 7 of 54 (the very first one of the 26th among them): waited out, the refusals took 3 minutes 30 and 5 minutes 45 of runs of 15 and 16 minutes, while the other pages took about 2.4 seconds each, and every relevant LinkedIn offer waited for its page; on the 26th no page was refused after the 22nd, the next 32 read in 75 seconds. A detail page weighs 7 to 25 kB.
- **Terms of use.** LinkedIn's terms forbid automated collection. The source reads it anyway, for the user's own search, and resells nothing ([decision](decisions.md#which-sites-and-how-they-are-read)): its public pages slowly, and its signed-in search with an account whose session the user puts in `.env` ([decision](decisions.md#linkedin-signed-in-whenever-the-user-gives-a-session)). LinkedIn can restrict an account that searches automatically: leave the two variables empty to read only public pages, or set `enabled: false`.

### The guest search, measured

Measured on 2026-11-04 with `curl` and in a signed-out browser, from a residential address, mostly on `data engineer` in France over 7 days; "60/60" means the same 60 offers as the reference search. Two endpoints serve the same ranking: the results page `GET /jobs/search` (the first 60 cards, with a count in its header) and the guest API `GET /jobs-guest/jobs/api/seeMoreJobPostings/search` (10 cards from `start`, no count), which the page calls when the visitor scrolls.

| Parameter | Values | Measured effect |
|---|---|---|
| `keywords` | free text | Matched on the title and the description, ranked by relevance; see below. |
| `location` | a place name | `France`, `Paris`, `Europe`, `Worldwide` recognised. A name LinkedIn does not know (`Nowhereland`) silently searches the United States. A region ranks by relevance, not by country: `Europe` gave 15 UK offers and 7 French ones out of 60. |
| `geoId` | `105015875` (France) | Same 60 offers as `location=France`. |
| `distance` | miles, with a city | `Paris` alone: 1,000+ offers, 37 of 60 in Paris proper; with `distance=5`: 931, 45 of 60. Again on 2026-11-29, in a signed-out browser from a residential address (10 searches, the cards' locations read from the page): see below the table. |
| `f_TPR` | `r<seconds>` | Any number of seconds: `r3600` gives 49 offers, all posted in the last hour; `r86400` 698; `r93600` 760; `r604800` 2,000+. Longer than 30 days works too: `r5184000` reaches back 49 days, `r31536000` 8 months. Without it, results go back more than a year. |
| `f_AL=true` | Easy Apply | Honoured: 752 offers instead of 2,000+; the 6 checked are applied to on LinkedIn. |
| `f_EA=true` | fewer than 10 applicants | Honoured: 418 offers; the 6 checked say "Be among the first 25 applicants". |
| `f_C` | company ids | Honoured: `f_C=25906` gives that company's 25 offers only. |
| `f_JT` (`F`, `C`, `T`, `I`), `f_WT` (`1`, `2`), `f_E` (`2`, `4`), `sortBy` (`DD`, `R`) | | Ignored on both endpoints: the same 60 offers in the same order. The signed-out page offers only the date, company, Easy Apply and fewer-than-10 filters. |
| `start` on `/jobs/search` | | Any value above 0 is redirected (HTTP 303) to `start=0`. `pageNum` is accepted and ignored. |
| `start` on the guest API | 0 to 990 | 10 cards per call from that offset: `start=0` and `start=10` are cards 1-10 and 11-20 of the results page, `start=60` the first new ones. Served up to `start=990`, so 1,000 offers per search; `start=1000` is HTTP 400. 2 calls out of 23 came back empty (a 26-byte `<!DOCTYPE html>` body) and were full when asked again. The page's own scrolling asks for `start=25, 50, 75...` and so skips 15 offers each time. |

**A city and its distance**, measured on 2026-11-29 in a signed-out browser from a residential address (10 searches over 7 days, each card's location read from the page). `Bordeaux` and `Bordeaux, France`, the form the source sends, are both searched as "Bordeaux, Nouvelle-Aquitaine, France" (id 104787182), and `Köln, Germany` as Cologne: the page offers 0, 5, 10, 25 and 50 miles, 25 by default. `développeur` around Bordeaux: 200 offers at 5 miles, 226 at 19, a value the page does not offer (Rions, 28 km away, in; the offer placed only in the region out), 230 at 50 (that one in), 260 at 100 (Mont-de-Marsan and Angoulême, about 105 km away, in). `data engineer freelance`: 16 offers at the default 25 miles, all in Bordeaux and its suburbs, against 4 near it among the first 60 cards of the same search in France (526 offers).

**Keywords.** The search is not literal:

- **Padding.** Literal matches come first, then the ranking fills the 60 cards with related offers, and the header's count includes them. `n8n` over 26 hours: the description of the offers at positions 1 and 6 names n8n, none of the 10 checked from position 11 on. `Puppeteer` over 26 hours: none of the 6 checked names it. Deep pages drift the same way: at `start=400` and beyond, 1 to 5 titles in 10 still name data for `data engineer`.
- **Several words** are a soft AND: of 10 offers checked in `n8n freelance` (26 hours), none contained both words, 6 one of them, 4 neither. `AND` is the same as a space (50/60).
- **Quotes** do not force an exact match: `"LLM"` 56/60 with `LLM`; `"agent IA" freelance` still listed 24 estate-agent offers out of 60.
- **`OR`** is no union of the first 60: `Playwright` and `Flutter` alone give 118 distinct offers; `Playwright OR Flutter` gives 9 of the first and 27 of the second.
- **`NOT`** excludes sometimes: `data engineer NOT senior` dropped the senior titles from 11 to 1 (`not` in lower case to 0), `IA freelance NOT immobilier NOT patrimoine` the estate offers from 20 to 1, but `agent IA freelance NOT immobilier` kept 28. **`-word`** is no exclusion: `LLM -stage` returned only internships.
- **Case, accents, plurals.** `LLM` and `llm` 54/60, `ingénieur data` and `ingenieur data` 54/60, `agent IA` and `agents IA` 37/60.
- **Across languages**, whole words meet, acronyms and contract words do not: `intelligence artificielle` and `artificial intelligence` 45/60, `automatisation` and `automation` 39/60, `IA` and `AI` 3/60, `freelance` and `indépendant` 3/60.
- **Short or common words drift.** `IA` alone lists 10 real-estate offers out of 60 (an estate network's name starts with "iad"), `IA freelance` 31; `agent IA freelance` reads "agent" as an estate agent; `Make`, `MCP` and `TJM` bring unrelated offers.
- **The added "freelance".** On a precise keyword it moves the results towards freelance: `data engineer freelance` has 567 offers instead of 2,000+, and 8 of its first 15 are "Contract" or "Other" against none of 12 without it. On a weak keyword it takes over (`IA freelance` above).
- **Overlap.** The 19 keywords of an AI and automation profile, each with "freelance", France, 26 hours: 972 cards, 488 distinct offers.
- **Stability.** The same search a few seconds later returns the same 60 offers in the same order. The order is not by date (25 of 59 neighbours out of date order).

**Result card** (5,471 cards read): the offer id (`data-entity-urn`), title, company and its page, location, the day posted (`time[datetime]`) and a relative time precise below a day ("43 minutes ago"), the company logo, the offer URL, and sometimes one insight (`job-posting-benefits__text`: "Be an early applicant" on 53%, "Actively Hiring" on 9%). No pay on any card, no work mode, no contract type, no text.

**Detail page** (172 pages read): title, company, location, the relative posting time (`posted-time-ago__text`), the applicants (`num-applicants__caption`: "Be among the first 25 applicants" on 107, "N applicants" on 60, "Over 200 applicants" on 5), how to apply (`apply-link-onsite`, Easy Apply, on 57; `apply-link-offsite`, the employer's site, on 115, its address not given to guests), the description (HTML), the criteria (seniority level, employment type, job function, industries), and a pay range on 24 (`compensation__salary-range`): a daily rate on 7, all in euros ("€550.00/daily - €600.00/daily"), otherwise per year, month or hour, sometimes a daily rate filed as yearly ("€400.00/yr - €500.00/yr"). Employment types: Full-time 119, Contract 29, Internship 8, Part-time 5, Other 5, Temporary 5, Volunteer 1. Some pages show a recruiter's name: personal data, not read. No structured data (JSON-LD).

**Pace.** About 300 requests in 36 minutes, among them 100 detail pages 0.8 to 2.5 seconds apart: no HTTP 429 or 999 and no sign-in redirect. A server's data centre address may be treated differently.

### LinkedIn's AI search, measured

LinkedIn replaced its keyword search with an AI search that reads a request in plain language, and lets a visitor type a filter into it ([its help page](https://www.linkedin.com/help/linkedin/answer/a6889044)). It retires its classic job search gradually from September 2026, and its help page, read on 2026-11-20, lists the filters left (date posted, company, experience level, employment type, remote, Easy Apply, in my network, under 10 applicants) and announces sorting by date and the hybrid and on-site filters as coming ([help page](https://www.linkedin.com/help/linkedin/answer/a9677065)). Measured on 2026-11-08 with `curl`, signed out, from a residential address: about 215 requests 6 to 9 seconds apart (2 refusals), in France unless said, and 159 detail pages read with regular expressions (full remote, hybrid or on site, freelance or salaried, as each text states it).

| What | Measured effect |
|---|---|
| Signed-in filters | `f_SAL=f_SA_id_225001:272001` (remote) and `$f_SA_id_226001:274001` (contract), from a signed-in search on `/jobs/search-results/`, are ignored by guests, like `f_WT`: the same 60 offers in the same order, on `/jobs/search` and on the guest API. `/jobs/search-results/` redirects guests (HTTP 307) to `/jobs/search`. The words of the query are the only lever. |
| Wording | `AI Engineer freelance remote`, `AI Engineer freelance full remote`, `AI Engineer contract remote` and the sentence `freelance AI engineer, fully remote` (7 days) share 27 of their first 30 offers: the search reads one intent. |
| A sentence of intent | In French, `missions freelance en télétravail pour développer des agents IA` lists sales, telemarketing and closing jobs: the contract and work-mode words crowd out the subject. In English, a sentence on building AI agents stays on topic, no better than a short keyword. |
| The word "remote" | `AI Engineer freelance` over 7 days: 748 offers, 611 with "remote"; among the first 20 detail pages, full remote stated by 2, then 6, hybrid or on site by 8, then 4. The 11 offers of the first 30 that "remote" dropped: 4 permanent or fixed-term, 2 hybrid, an internship, 4 stating neither. On ten AI keywords over 24 hours, "remote" raised the AI-titled offers stated full remote from 2 to 4, all salaried, and lowered the AI titles among the first 60 cards from 70 to 57, replaced by remote gig platforms and sales jobs. |
| Locations | `France`, `Europe` and `United Kingdom` share 3 (France and Europe) and 0 (France and the United Kingdom) of their first 30 offers; `Europe` lists mostly British and Polish offers. |
| Overlap of keywords | Ten AI and automation keywords with "freelance", 24 hours: 216 distinct offers in their first 60 cards, 70 with an AI title. `AI agents` found 43 of these, `automatisation` 17 more, `IA générative` 7, `n8n` 2, `LangGraph` 1; `GenAi`, `LLM`, `RAG`, `LangChain` and `MCP` none (`MCP` listed no AI offer at all). Keeping 30 cards per keyword: 121 distinct, 40 AI titles. |
| Size of a day | The header counts are small over 24 hours (`AI agents freelance` 64, `n8n freelance` 21): 60 cards hold most of a day's results. |
| What France offers | Of the 81 AI-titled offers read (24 hours): none both freelance and full remote; 4 full remote, all salaried; 12 freelance, none full remote. Most mentions of remote work are part-time remote in a permanent job. |

What each keyword brings is counted in every run, per source ([outputs](outputs.md)): a keyword that brings nothing on LinkedIn may still find offers on the sources that match words.

### LinkedIn's work mode, measured

A signed-in visitor sees the work mode after the location ("Dublin, County Dublin, Ireland (Hybrid)"). Looked for on 2026-11-09 in every response a guest gets, with `curl`, signed out, from a residential address, on an offer shown as hybrid when signed in and on two offers whose text says full remote:

| Where | Measured |
|---|---|
| Result card (`/jobs/search`, guest API) | Title, company, location, date, logo, link: no work mode. |
| Detail page (`/jobs-guest/jobs/api/jobPosting/{id}`) | Location without "(Hybrid)" or "(Remote)", the criteria (seniority, employment type, job function, industries) and the text: no work mode. |
| Offer page (`/jobs/view/{id}`, the page search engines index) | The same top card and text, no structured data (JSON-LD), no hidden field: no work mode. Two requests in a row: the second refused (HTTP 429). |
| `f_WT=1`, `2`, `3` (on site, remote, hybrid) on the guest API, with `location` or with `geoId` | Ignored: the same offers in the same order as without it. |
| The offer's text | Of the 52 LinkedIn offers of the production inbox without a work mode (2026-11-09), none states one in its text that the extraction missed (a regular expression for remote, hybrid, on site, télétravail, présentiel, office, days a week): the work mode exists only in LinkedIn's signed-in data. |
| A country as the location | Of 9 offers located by a country only ("Germany", "United Kingdom"), 7 state full remote in their text; of 55 located by a city, 5. A hint, not a fact, so not read as a work mode. |

LinkedIn gives guests no work mode, so the guest search leaves it to the text; the signed-in search reads it on its cards ([below](#the-signed-in-search-measured)). The public page's own code was read on 2026-11-10 (the signed-out page in a browser, its network requests and its three JavaScript bundles): the guest endpoints are only the scrolling (`seeMoreJobPostings`, which forwards the page's own query parameters plus `start`), a detail page, the search bar's suggestions (skills, places), job alerts (signed in) and the search history; no work-mode, job-type or experience parameter appears in the code, and a page such as `/jobs/remote-ai-engineer-jobs` is only the keywords "Remote Ai Engineer".

### The signed-in search, measured

Measured on 2026-11-10 from a residential address, signed in with the author's account: about 140 signed-in requests 4 to 20 seconds apart (about 110 detail reads and 30 searches), no refusal and no security check. A server's data centre address was not measured. Mostly on `AI agents`, `IA générative`, `LLM` and `automatisation`, each with "freelance", in France over 7 days, 30 cards a request.

| Parameter | Values | Measured effect |
|---|---|---|
| `keywords` | free text, encoded as a form does | With "+" for a space, read: `AI agents freelance` in France over 26 hours, remote or hybrid, 785 offers. With "%20", not read: 3 unrelated offers, the same for any place. Accents percent-encoded (`IA générative`) are read. |
| `locationUnion:(geoId:<id>)` | LinkedIn's place id | Honoured: the United Kingdom (101165590) gave 16 offers, all British; Europe (100506914) offers in Spain, France, Italy, Germany. The id is the public results page's hidden `geoId` field for a place name (France 105015875). On 2026-11-20 a region is no superset of its countries: `automatisation freelance remote` over 26 hours, read to its last page in Europe (81 cards), held 2 of the 23 cards of the same search in France and 26 of the 55 in the United Kingdom. Against the 393 offers of the 10 keywords read in Europe (below), the France and United Kingdom searches of 3 of them (`AI agents`, `LLM`, `automatisation`; up to 60 cards asked, 18 to 25 returned in France, 55 to 60 in the United Kingdom) added 76 offers, 7 of them remote with an AI title; against the first 30 cards of each keyword in Europe, 127, 13 of them remote with an AI title. |
| `distance:List(<miles>)` | among `selectedFilters`, with a city's id | Honoured on 2026-11-29, from the author's signed-in browser at a residential address (4 requests 9 to 11 seconds apart, `développeur` around Bordeaux, id 104787182, over 7 days, 60 cards): 147 offers without it, 135 at 5 miles (Cestas and Rions, 15 and 28 km away, out, and the region alone), 143 at 19 (Rions in, the region alone out), 147 at 50. A city's id comes from the public results page for its name, as a country's. |
| `locationFallback:<name>` | a place name | Ignored: France, Europe and the United Kingdom gave the same French offers, the account's own country. |
| `workplaceType:List(…)` | `1` on site, `2` remote, `3` hybrid, several at once | Honoured on 2026-11-10. Remote: 120 of 120 cards remote over the 4 keywords (`AI agents freelance`: 5,084 offers without the filter, 1,409 with it), and the 5 filtered offers read one by one were remote. Remote and hybrid: 120 of 120 cards remote or hybrid. Not applied on 2026-11-20: remote alone, on `AI agents`, `LLM` and `IA générative` with "freelance" over 26 hours (3 requests of 30 cards), kept 39 distinct cards in the window for Europe, 18 remote, 17 hybrid, 3 on site and 1 with no work mode, and 52 for France, 12 remote, 26 hybrid and 14 on site; each card still states its mode. The same day, `AI agents freelance` in France over 7 days gave the same 25 cards in the same order and the same total (180 offers) with no work-mode filter, with remote (`List(2)`, with the origin `JOB_SEARCH_PAGE_QUERY_EXPANSION` or `JOB_SEARCH_PAGE_JOB_FILTER`) and with on site (`List(1)`, `JOB_SEARCH_PAGE_JOB_FILTER`): the filter is not read (`List(2,3)` not tried). The session was valid (every card states its mode, which guests never get). |
| `timePostedRange:List(r<seconds>)` | any number of seconds | Honoured: cards 0.7 to 26 hours old for `r93600`. |
| `count` | 25, 30, 60 | Honoured: 60 cards in one request (again on 2026-11-20). |
| `start` | an offset | Honoured on 2026-11-20: with `count=60`, `start=60` gives cards 61 to 120, none repeating the first page's (7 searches). The total (`paging.total`) is an estimate that grows from one page to the next (`LLM freelance remote` in Europe over 26 hours: 147 on the first page, 178 on the second; `LangChain freelance remote` 85, then 96 with 96 cards read): a search ends at a page shorter than `count`. |
| "remote" in `keywords` | a word of the query | On 2026-11-20, in France over 7 days: `AI agents freelance remote` gave 55 offers instead of 180, 18 of its first 25 cards remote, 6 hybrid and 1 on site, against 11, 6 and 8 without the word; `fully remote AI agents freelance` 45 offers, also 18, 6 and 1. Whether those cards stay on topic was not checked. Over the 9 keywords of an AI and automation profile, each with "freelance", in Europe over 26 hours, 30 cards a request, the same day: without the word, 101 distinct cards, 32 remote (45 hybrid, 22 on site, 2 with no work mode), 21 of them with an AI or automation title (a rough regular expression on titles, which also matches unrelated automation jobs); with it, 120 distinct cards, 105 remote (11 hybrid, 2 on site, 2 with none), 63 of them with such a title. AI-training gigs (Alignerr, Prolific) are 7 of the 21 and 27 of the 63; leaving them out and counting once a job posted in several countries, 14 against 32. 7 of the 21 found without the word are not among the 63. The share of such titles falls slightly (69 of 101, 74 of 120). Every total falls (`RAG` 83 offers to 39, `automatisation` 121 to 71), and the narrowest keywords also lose remote offers: `n8n` 6 remote cards without the word, 3 with it; `LangGraph`'s 5 cards with it are language-training gigs. The guest results page for `AI agents freelance` in Europe over 26 hours (1,000+ offers) held 28 of the signed-in search's 30 cards in its first 60 (18 in its first 30); with "remote", 15 (13). The totals are far smaller than on 2026-11-10: `AI agents freelance` in France over 7 days, 5,084 offers then, 180 now, and 196 without any date window. |
| `jobType:List(C)` | contract | Not sent: it is the poster's employment type, which labels freelance missions "Full-time" (below), so it would drop real missions. |

Measured on 2026-11-20 as well, signed in with the author's account from a residential address (28 requests, 27 of them 8 to 20 seconds apart, no refusal), on the 10 keywords of an AI and automation profile, each with "freelance remote", in Europe over 26 hours. "Remote with an AI title" counts the cards LinkedIn labels remote whose title a rough regular expression reads as AI or automation, AI-training gigs (Alignerr, Prolific...) left out. LinkedIn says it may personalise results with the account's profile and search activity ([help page](https://www.linkedin.com/help/linkedin/answer/a9677065)): these figures come from one account.

- **Past the first 30 cards.** Read to their last page or to 120 cards, the 10 keywords gave 393 distinct offers (783 cards), 315 remote, 100 remote with an AI title; their first 30 cards each, as a run reads them, 133, 101 and 43. Reading that far took 17 requests of 60 cards (10 first pages, 7 second ones). The later cards hold fewer such offers on average (131 of 534 against 94 of the 249 first 30 cards), unevenly: `IA générative` 12 in its first 30 and 45 in the next 90, `AI agents` 17 and 40, `LLM` 12 and 16, `GenAi` 13 and 4, `RAG` 9 and none in its next 11. Read to their end: `n8n` 4 cards, `LangGraph` 5, `RAG` 41, `Forward Deployed Engineer` 76, `automatisation` 81, `LangChain` 96; `AI agents`, `LLM`, `GenAi` and `IA générative` go past 120 (149 to 232 by the second page's estimate). Every card was posted within the window.
- **Several keywords in one query** narrow instead of uniting: `AI agents LLM RAG LangChain LangGraph freelance remote` gave 47 cards (an estimate of 48), all among those of the single keywords; the sentence `freelance remote missions building AI agents, LLM, RAG or n8n automations` 77, 57 of its first 60 among them (2 new remote offers with an AI title).
- **The new search page.** LinkedIn's AI search page, `/jobs/search-results/`, is drawn by the server: 7 MB of HTML and component data for 25 offers, "99+ results" instead of a count. Its arguments are `keywords`, `geoId`, `distance`, `start`, `f_TPR`, `f_C`, `f_AL`, `f_EA`, `f_JIYN`, `f_TAJ`, `f_VJ` and `f_SAL`, without `f_WT`. For `AI agents freelance` in Europe over 26 hours, it listed 25 offers, 18 of which the Voyager search returned in its own 25 a few minutes later, the first two in the same places: the same engine. Its remote filter, `f_SAL=f_SA_id_225001:272001`, was applied there on 2026-11-20, not to every card the next day (below): 22 cards stating a work mode, all remote, against 6 remote, 12 hybrid and 6 on site without it (4 offers in common). No way to send that filter to the Voyager search is known.
- **Its filters**, chosen one by one in a browser signed in with the author's account on 2026-11-21, the page's address and network requests read after each: a choice changes the address, then the page posts that address to `/flagship-web/jobs/search-results/` and redraws its results from the answer (about 120 kB compressed, 4.8 MB decompressed); none of the page's 250 requests during the date and location changes went to `/voyager/api/`. The page offers date posted, company, Easy Apply, workplace type, experience level, employment type, in my network, under 10 applicants and verified, beside topic suggestions ("Gen AI", "LLM", "Robotics"); the hybrid and on-site choices, which LinkedIn's help page announces as coming, are already there.

| Filter | In the address |
|---|---|
| Date posted | `f_TPR`: `r86400` (past 24 hours), `r604800` (past week), `r2592000` (past month), as on the guest search. |
| Workplace type | `f_SAL=f_SA_id_225001:<ids>`: remote `272001`, hybrid `1621001`, on site `296001`; several joined by commas (`f_SA_id_225001:1621001,272001`). |
| Employment type | `f_SA_id_226001:<ids>` in `f_SAL`: full-time `272015`, part-time `273001`, contract `274001`, internship `275001`, volunteer `272002`. |
| Several filters | Joined by `$` in `f_SAL`: `f_SA_id_225001:296001$f_SA_id_226001:274001`. |
| Location | `geoId`, absent while the account's own country (France) is searched. Typing "Europe", the place box suggested European Union (`91000000`), European Economic Area, EMEA and European Single Market, not Europe; with European Union, a remote offer was located "European Union" itself. |

- **The page over HTTP.** From a client outside the browser (httpx with only the `li_at` and `JSESSIONID` cookies and a Chrome user agent, as the source's signed-in client sends them), two requests on 2026-11-20 answered 200 with the whole page, about 7.2 MB of HTML and component data for 25 offers, the second with the remote filter applied (above). From the signed-in browser itself on 2026-11-21 (`fetch`, three requests a few seconds apart), with `keywords`, `geoId=100506914` (the Voyager search's id for Europe), `f_TPR` and the remote filter: 5.6 to 5.7 MB and 25 offers each; `start=25` gave 25 others, none in common with the first, its first offer the one the page's own "Page 2" button showed (that button keeps `start` out of the address); `count=60` was ignored (the same 25). Paging to `start=50` from a client outside the browser was measured the same day (below). The work-mode lines of those two pages: 19 remote of 22, then 24 of 24; the 3 others on the first page are unexplained (22 of 22 on 2026-11-20). In the page saved on 2026-11-20, a card shows the title, the company, the place ending with its work mode ("Paris (Hybrid)") and a relative posting time ("Posted 1 hour ago", "1 day ago"); no absolute timestamp was found near the cards, where the Voyager cards give one. At 25 offers a request, 120 would take 5 requests where the Voyager search takes 2 (paging measured to the third page).
- **The page against the Voyager search.** On 2026-11-21, signed in with the author's account from a residential address (43 requests 8 to 20 seconds apart, no refusal), on the 10 keywords of an AI and automation profile in Europe over 26 hours. The page, read from a client outside the browser with the query `<keyword> freelance` and its remote filter, 25 offers a request to its third page: 26 requests, 181 MB decompressed, 335 distinct offers, no page repeating an offer of an earlier page of its keyword, 199 of them remote, 84 hybrid, 30 on site and 22 with no work mode; those promoted at least once (123) were 49 remote, the others 150 of 212. The Voyager search as the source sent it then (`<keyword> freelance remote`, 60 a request to 120): 17 requests, 6 MB decompressed, 351 offers, 256 remote. Remote with an AI title, AI-training gigs left out: 92 on the page (3.5 a request) against 119 for the Voyager search (7.0 a request), 61 found by both; after one request per keyword, 45 against 89. Gigs among the remote offers with an AI title: 50 on the page, 27 for the Voyager search, so leaving "remote" out of the query did not keep them out. 183 of the page's 335 offers showed "1 day ago" and 3 no time, against about 40 of the Voyager search's 351 older than 24 hours by their timestamps; the page gives no exact time, and the browser showed `f_TPR=r93600` as "Past 2 days", so the page's window was likely wider than 26 hours.

A production run on 2026-11-21 read each signed-in search up to 120 cards in five places, where the run of the day before had read 30 cards in Europe alone, so its figures mix both changes, the share of each not known: LinkedIn gave 432 offers instead of 96 (181 dropped by the pre-filter for their work mode instead of 73), and 4 qualified instead of 3. Three of the four were found by 3 to 5 keywords each; the fourth only by a keyword added that day. The run took 44 minutes instead of 7, 15 of them collecting from LinkedIn and 25 reading its detail pages, and cost more than twice as much. Where a card stood in its search is recorded nowhere, so which page each offer came from is not known.

The points below were measured on 2026-11-10, when the filter applied.

- **Card**: the offer's id, title, company, the location line ending with the work mode (118 of 120 cards without the filter, all with it), the posting time (`LISTED_DATE`, in milliseconds), sometimes a pay line, "Promoted" (57 to 80 % of a page; sponsored offers recur across keywords) and "Easy Apply". No employment type.
- **The filter and the subject.** Remote only: AI titles fall (25, 26, 24, 18 of 30 for the 4 keywords become 19, 9, 15, 10), but the remote AI offers rise (12, 6, 13, 4 become 19, 9, 15, 10): 36 distinct over the 4 keywords against 24 without the filter. Remote and hybrid: AI titles stay (25 to 26, 26 to 25, 24, 18 to 17) and the accepted AI offers rise from 52 to 71 distinct. A single query on `AI Engineer freelance` had suggested the opposite (7 remote AI offers with the filter, about 8 without).
- **Against the guest search.** On the same 4 keywords, the guest results page read signed in offer by offer (49 reads) gave 31 accepted AI offers, 13 of its on-topic offers being on site. Only 12 offers were common to both searches' pages: two rankings of pools of hundreds or thousands of offers over 7 days.
- **Overlap of keywords.** Over the 4 keywords, 30 cards each: 93 distinct offers of 120 without the filter, 87 with the remote filter. `AI agents` and `LLM` share 12 to 13 offers, `automatisation` 2 to 7 with each other keyword; the offers found by several keywords are mostly sponsored.
- **A signed-in detail read** (`GET /voyager/api/jobs/jobPostings/{id}` with `WebFullJobPosting-65`): the work mode on 50 of 61 production offers, 39 of the 49 whose mode was unknown (15 hybrid, 23 on site, 1 remote); the employment type is the guests' label (7 of 28 freelance missions say "Full-time"); applicants and views always 0. Not used: a request per offer, for less than the cards give.

- **Another reader, set aside** (2026-11-10). spinlud's headless-browser scraper found nothing on a page variant its selectors did not know.

### Giving LinkedIn a session

The signed-in search needs the two cookies of a browser signed in to the account the user chose; no password is ever given to the project.

1. In a browser profile kept for this use (so the everyday session is never shared), sign in to linkedin.com with that account.
2. Open the developer tools (Cmd+Option+I in Chrome), the **Application** tab, then **Storage › Cookies › https://www.linkedin.com**.
3. Copy the value of `li_at` into `LINKEDIN_LI_AT`, and that of `JSESSIONID` (`"ajax:…"`, quotes optional) into `LINKEDIN_JSESSIONID`: in `.env` locally, in the deployment's variables on the server ([deployment](deployment.md)).
4. Close the browser without signing out: signing out ends the session. When LinkedIn ends it anyway, the run's log says so and the guest search takes over until new values are set.

## Codeur.com

Clients post projects for freelancers there, mostly small and fixed-price (websites, automation, AI, mobile apps).

- **`fetch_offers`.** Visitors get neither search nor filters, so the module reads the public RSS feed of every project (`/projects.rss`, 35 a page) and keeps every project published since the cursor, whatever the profile's keywords: the run's title filter, relevance step and, once the project page is read, budget choose among them. A relisted project keeps its first date, so the feed is read down to the first page whose newest project is not after the cursor. Projects hidden from visitors are skipped.
- **Why not the keywords.** Its clients, small French businesses, write their needs in their own words. From 2026-11-18 to 23, the feed listed 121 projects, 14 to 29 a day. An AI and automation profile's 10 keywords (`LLM`, `RAG`, `GenAi`, `AI agents`, `automatisation`...), matched on whole words of the title, categories and excerpt, kept 2, both on 2026-11-18. They missed four AI projects, written "développeur IA", "assistant IA", "plateforme SaaS avec IA" and "agents IA", one with a budget of 10,000 € and more.
- **Budget.** The feed gives every project a budget bracket ("Moins de 500 €", "500 € à 1 000 €"...), which becomes `budget_min`/`budget_max`.
- **`fetch_offer_details`.** The project page: full description, profiles wanted, competition (quotes received, average quote, estimated delay), and the budget as the client set it, which replaces the bracket. "200 à 500 €/jour" becomes a daily rate; otherwise the profile's `min_project_budget` can exclude the project. Its address is the feed's link, read only when it is on `https://www.codeur.com`, so a feed naming another host never sends a request there.

## Collective.work

A French job board listing missions posted on it (by freelance platforms such as LeHibou, FreelanceRepublik, LittleBig Connection or Cherry Pick, by IT consultancies and companies, often with their daily rate) and offers it gathers from other sites (Free-Work, LinkedIn, Indeed, Welcome to the Jungle, career pages).

- **`fetch_offers`.** `POST https://api.collective.work/graphql`, the query `PublicPages_SearchJobs` the search page itself sends, its search as JSON variables, 30 complete offers a page ([measured](#its-search-api-measured)). One search per keyword in the full text (`query`), with `contractTypes: ["FREELANCE_CONTRACT"]` when the profile accepts only freelance and its countries (`locationsV3`) when the site knows each of them (France for now); no work mode, which the site would apply to its guesses for the offers it gathers (below). Each is ranked by relevance within the smallest of the site's time windows that covers the cursor less a day (`RelevanceLast3Days`, `RelevanceLast7Days`, `RelevanceLastMonth`), since gathered offers are dated by day: a daily run reads the last 3 days, a run after a day skipped the last 7. Every page of it is read (`from`, by 30) to the search's total, up to `max_pages_per_keyword` (25); the offers published more than a day before the cursor are left out, and the deduplication drops those already seen.
- **The site's origin.** The API answers only a request carrying the site's own `Origin` and `Referer` (`https://www.collective.work`): without them, HTTP 429 at once, "Rate limit exceeded", with no limit stated ([decision](decisions.md#collectivework-through-its-search-pages-own-api)). The project's honest user agent goes with them.
- **Freelance only.** The site's freelance filter also returns fixed-term jobs, and gathered offers in any contract, so, when the profile accepts only freelance, only the offers it marks `FREELANCE` are kept. Its shortfall, kept on purpose (2026-11-26): on a gathered offer that mark is the site's guess, not the source board's, and it rarely says freelance, so most gathered offers are dropped whatever their real contract: of the 620 offers gathered in one day's `GenAi` search, 27 were marked `FREELANCE` ([measured](#its-search-api-measured)). The site's own offers, all freelance in that sample, are not affected.
- **Its own offers' facts.** `workPreferences` lists the work modes the offer allows (`REMOTE`, `HYBRID`, `ON_SITE`, one or several). The offer page shows them as "Mode de travail : Télétravail, Hybride". One mode is that mode; several are hybrid, even with remote among them, since they never confirm full remote. Measured on 2026-11-10 on the 146 latest freelance offers posted in France: hybrid 83, hybrid or on site 38, on site 19, remote or hybrid 4 (one text says hybrid, three say nothing), remote or on site 2, remote alone none. `budgetBrief` is the site's rate field, as free text ("500", "750€ / jour", "400-450", "< 400€ selon profil", "TJM HT max 504 €", "à partir de 450"): one amount is the rate, two a range, an amount after "<", "max" or "jusqu'à" an upper bound, after ">", "+", "min", "à partir de" or "dès" a lower one. Since a rate read here can exclude the offer, a label in another unit (per hour, month or year) or currency, an amount outside 100 to 3,000 or more than two amounts read as unknown; an unread label goes to `extra` (`daily_rate_label`) for the extraction, which the offer text overrides. `minSalary`, `maxSalary` and `salaryFrequency` are filled only on gathered offers (monthly or yearly salaries), so they are not read.
- **The page cap.** A search with more pages than `max_pages_per_keyword` keeps its most relevant offers, and so does one with more results than the site serves (1,500: past it, the site answers its last page again); a cursor older than the site's month is searched over the month. None is reported as truncated, the log saying what was left out: as for Welcome to the Jungle, a search is read by relevance within a window that ends now, so reading it again (what a truncated collection makes the next run do) would leave out the same offers, and the site serves nothing older than its month.
- **A refusal keeps what it read.** Unlike the page cap, a refusal that outlasts the retries (or HTTP 401, 403, a network failure) leaves part of the window unread: the offers of the pages already read are kept, the cursor holds so the next run reads the window again, and the collection counts as truncated, so its window is not marked as read; the refusal shows only as a warning in the log and the trace's `truncated`, not among the run's failed sources. A failure before any page was read, or an answer in another shape, fails the source.
- **From a server.** The site serves a server's data centre address directly: runs from a server read its search pages from 2026-11-11 to 23 without a refusal, and its API answered a search from a server's API container on 2026-11-26 (one request, with the site's origin). On 2026-11-25, a server's first run was refused on one page partway through the collection, and the rest went through `HTTP_PROXY`; a direct request was served again the same day. An API page weighs about 110 kB ([measured](#its-search-api-measured)), the proxy's paid traffic for each page sent through it.
- **Gathered offers.** An offer taken from another site keeps that site's address, so the exact deduplication merges it with the same offer read by that site's own source. Collective's remote and contract fields are used only for its own offers: for gathered ones they are guesses, which its work-mode filter would apply all the same (with `REMOTE`, no offer it gathered from Free-Work, all said on site, while three such offers qualified through Collective in the two production runs of 2026-11-25 and 26, none of which the Free-Work source had found), so that filter is not sent. Gathered offers are dated by day, at midnight, so the window starts a day before the cursor: an offer gathered after a day's run, dated that day, is read the next day. One mission can appear twice on the site (posted, and gathered), which is why the similar-title deduplication also compares offers of one source.

### Its search API, measured

Measured on 2026-11-26 in a browser (the search page's filters chosen one by one, its network requests read), then outside it with `httpx` and the project's user agent, from a residential address. The search page is rendered on the server from the same query (its data, `/_next/data/<build>/jobs/fr.json`, 118 kB for 30 offers, carries the site's build id in its address, so it changes at each of the site's releases), then asks the API at each change of a filter. The API's introspection is closed; the input below is what the page sends, every field of it, and an unknown field (`size`, `limit`, `first`) is refused (`BAD_USER_INPUT`). Unless said, `query` is `GenAi`, with the freelance filter, at about 15:25 UTC.

| Variable | Values | Measured effect |
|---|---|---|
| `query` | free text | The full text, description included, widened by the site to related words (`matchingWords` in the answer): `GenAi` also matches `IA`, `intelligence artificielle` and `artificial intelligence`, so 1,500 results ("50 000+") over all time; in quotes, the same. `LLM` matches `LLMs / Large language models`. The search page's `search` parameter. |
| `title` | free text | The title only, widened the same way: 18 results in 24 hours, against 702 for `query`. It missed own offers on topic whose title says "AI" or "Gen AI" ("AI Engineer - n8n & AI Agents"); `LLM` in titles over 24 hours: none, against 147 in the full text. Not sent. |
| `sort` | `Relevance` (the page's default), `RelevanceLast24h`, `RelevanceLast3Days`, `RelevanceLast7Days`, `RelevanceLastMonth`, `Latest`, `CreatedAtDesc` | A `RelevanceLast…` value keeps only that window, ranked by relevance: the oldest offer was 23.9 hours old in the 24 hours, 3.3 days in the 3 days, 7.3 days in the 7 days and 27.9 days in the month (`LangGraph`, own offers). `Latest` ranks every offer by date, with no window. |
| `from` | an offset | 30 offers a page, `pagination.total` giving the search's size, at most 1,500. Past the total, an empty page; at 1,500, the site's last page again (`from` 1500 is read as 1470). |
| `contractTypes` | `FREELANCE_CONTRACT` (the page's "Freelance / Contrat"), others | Keeps the site's own freelance and fixed-term offers, but not gathered offers, which come in any contract: of 702 results in 24 hours, 64 marked `FREELANCE`. |
| `workPreferences` | `REMOTE` (the page's "Uniquement à distance", `locationTypes[]=REMOTE` in its address), `HYBRID`, `ON_SITE`, several | Keeps the offers that allow one of the modes (several: either); `REMOTE` keeps an offer allowing remote among others. On `LLM` over 7 days: 919 results, 652 with `REMOTE`, 106 with `HYBRID`, 168 with `ON_SITE`, 757 with `REMOTE` and `HYBRID`. On a gathered offer it applies the site's guess: `GenAi` over 24 hours, 517 with `REMOTE`, 1 of the 37 own offers, and none of those gathered from Free-Work. Not sent. |
| `offerLanguages` | `fr`, `en`, `es` | The offer's language: `fr` and `en`, 676 of 702; `fr` alone, 45. Not sent: the language filter of the run reads the text. |
| `exclusive`, `externalJobs` | `true`, `false` | `exclusive: true` or `externalJobs: false` keeps the site's own offers only (37 and 42 of 702). Not sent: of the 9 offers Collective brought to two production runs (2026-11-25 and 26), 8 were gathered ones no other source had found. |
| `locationsV3` | the site's place ids | France is `cmkms5jqn0030hc5mlb9npa4a`, as the page sends it; a city has one too (Bordeaux `cm9g3q95m0cl9h15q18pfatfm`, seen on 2026-11-29), which the page finds through `Collective_GetLocationAutocomplete`, a query that answers a visitor `UNAUTHENTICATED`. |
| `locationRange` | km, with a city | The page's slider (by 20 km, 40 by default), in its search's address and input, seen on 2026-11-29, not measured. Not sent: it would lose the offers that name no city, as Free-Work's radius does, and the source keeps a keyword's most relevant offers up to its page cap (below), which only its broadest keywords reach (`GenAi`). |
| `hasDailyRate`, `skills`, `companies`, `dailyRates`, `salaryEur`, `fromTopRecruiter`… | | In the page's input, not measured beyond `hasDailyRate` (gathered offers kept). |

**What a day holds.** `GenAi`, freelance, last 24 hours: 702 results, 657 distinct (pages ranked by relevance repeat some offers, as pages ranked by date did, 1,263 distinct among 1,500; whether the site then left others unserved is not known): 37 of the site's own, all freelance (28 hybrid, 5 on site, 3 hybrid or on site, 1 remote), 504 gathered from LinkedIn, none freelance, and 116 from Indeed, Workable, career pages, Free-Work and Welcome to the Jungle, 27 of them freelance. The 24-hour window held the 620 gathered offers dated that day at midnight and none of those dated the day before.

**Weight.** A page of 30 offers with their descriptions weighs about 110 kB, without them 11 kB; a server-rendered page weighed about 760 kB. Read through the source on 2026-11-26 with a freelance, full-remote profile over the last 23 hours: `GenAi` and `LLM` in 44 seconds, 18 offers kept. With the freelance filter alone, the ten keywords of an AI and automation profile held 105 pages over 3 days (`GenAi` 1,500 results, `LLM` 656, `AI agent` 276, `automatisation` 184, the six others 9 to 127), 80 at 25 pages a keyword at most, and 39 over 24 hours (`GenAi` 724, `LLM` 148, the eight others 4 to 38). A data and AI engineer's eight data keywords, in France over 3 days (the location filter leaves out the offers gathered worldwide): 17 pages, read through the source in 31 seconds.

## freelancermap

The IT project board of the German-speaking market: contract projects posted by agencies and companies, mostly in Germany, many in German, some in English and fully remote. freelancermap.com shows the same projects as freelancermap.de, in English.

- **`fetch_offers`.** The search page (`/projects`) is rendered on the server with its results embedded as JSON (the `ProjectSearch` component), full descriptions included. One search per keyword over the days since the cursor plus one (`created`, two at least: whether the site counts whole days or periods of 24 hours is not known, and what is older than the cursor is dropped), newest first, with the German-speaking countries included, the profile's contract types, its work modes when it refuses one, and Europe when its countries are all European. Signed out, a search shows its first 22 projects only: one that finds more while the oldest shown is still after the cursor is reported as truncated, its newest projects kept. A daily run's window stays under that limit with these filters.
- **Key facts.** `projectContractType.type` is the contract (`contracting` freelance, `permanent_position` permanent; `employee_leasing`, the person hired by the agency, a label the text overrides); `remoteInPercent` the work mode (100 fully remote, 1 to 99 hybrid; 0 is no mode, since projects that state their mode only in their text say 0 % too); the city and the country; `created` is a timestamp; `duration` (months) and `beginningText` go to `extra`; the skills' English names. No pay: the field is empty. The poster's name, a person's, is never read.
- **No detail page**: the description is in the results. The projects in German are excluded before any LLM call by the language filter, when the profile works in other languages.

### Its search, measured

Measured on 2026-11-10 and 11 with `curl`, each parameter confirmed by the filter the page echoes back (`initialState.filter`).

| Parameter | Values | Measured effect |
|---|---|---|
| `query` | free text | Its words all required (`AI agent` is read as `AI` and `agent`). |
| `created` | days, any number | `AI`, every country and type: 61 projects for 1 day, 94 for 2, 127 for 5, 165 for 7, 365 for 30, 452 for 45. |
| `excludeDachProjects` | `0` | The English site hides German, Austrian and Swiss projects by default: `AI` over 7 days, 59 without it, 165 with `0`. |
| `remoteInPercent[]` | `100`, `1`, `0` | `100`: 43 of 165, all fully remote; `1`: 62, a remote share between 20 and 91 %; several values add up. `0` holds the on-site projects and those that state no share: a UK agency's "Remote - Outside IR35" contract says 0 %. |
| `projectContractTypes[]` | `contracting`, `permanent_position`, `employee_leasing` | `contracting`: 125 of 165, all contracts; `permanent_position`: 7, all permanent; `permanent`: no project (not a value). `employee_leasing` not sent. |
| `continents[]` | `1` (Europe) | 157 of 165. |
| `sort` | `1` | Newest first. |
| `pagenr` | | Signed out, `2` gives the first page again: 22 projects a search at most. |

**The work-mode filter** sends only the modes the profile accepts, and none when it accepts all three. With `0` added for the projects that state no share, a day's search passes the 22 projects every day for a broad keyword (`AI`: 8 fully remote in a day, 31 with `0`; `automation`: 4 and 25), so a profile that refuses on site misses the projects whose mode is only in their text.

**A week of offers** (the 9 keywords of an AI and automation profile, freelance, fully remote, Europe, to 2026-11-11): 27 projects, all in Germany, 4 of them in English (agentic systems, an AI security engineer for AI agents, knowledge-graph research, a platform engineer), none on Free-Work or Collective.work; over one day, 6, all in German. The French keywords found nothing.

## Himalayas

A board of remote jobs only, from companies worldwide, many of them contract roles open to Europe. Its public search API is documented for integrations and needs no key within its rate limit (a free key raises it).

- **`fetch_offers`.** `GET https://himalayas.app/jobs/api/search`, one search per keyword and per country of the profile, with the profile's contract types and `sort=recent`, every page read (20 jobs a page) up to `max_pages_per_search` (5); the jobs updated after the cursor are kept. A region is refused by the API: the world in the profile means one search over every country; Europe is left out, since a job open to it is open to each of its countries, so only the profile's countries are searched, and a profile with no country (Europe alone, say) searches every country. Like Welcome to the Jungle's, a search is read whatever the cursor, so the cap is not reported as truncated.
- **Key facts.** Every job is full remote (the site lists remote jobs only, [decision](decisions.md#which-sites-and-how-they-are-read)); `employmentType` is the contract (`Contractor` freelance, `Full Time` permanent, `Temporary` fixed-term, `Intern` internship); the pay has a period (hourly, weekly, fortnightly, monthly or annual), never a day, so it stays a label (`pay_label`) the text overrides; `locationRestrictions`, the countries candidates must be based in, goes to `extra` for the extraction, as "anywhere", "Europe" (the site's 52 places, followed by any other countries), the names, or "N countries" past 12; `seniority` too. `pubDate` is when the job was last updated: the date the cursor reads.
- **No detail page**: a job carries its full description (sanitised HTML).
- **Its rate limit.** One request every 3 seconds; an HTTP 429 (or 5xx) is waited out for 20 seconds (the `Retry-After` it sends), then a minute, a third HTTP 429 in a row going through `HTTP_PROXY` when it is set ([the proxy fallback](#the-contract)). A refusal that outlasts them (or HTTP 401, 403, a network failure) keeps the jobs already read, page by page, and holds the cursor, so the next run reads the window again; the collection counts as truncated (a warning in the log, the trace's `truncated`), so its window is not marked as read. A failure before any page was read, or an answer in another shape, fails the source.

### Its search, measured

Measured on 2026-11-10 and 11 with `curl`, from its documentation and each parameter's effect.

| Parameter | Values | Measured effect |
|---|---|---|
| `q` | free text | `AI agent`: 2,997 jobs over every country and type. |
| `country` | an ISO code or a country name | `FR` and `France` give the same 138 jobs for `AI agent`, worldwide ones included (13 of 20 contract ones state no restriction); `GB` 55 contract ones. `Europe`, `EU`, `150`: HTTP 400 "Invalid country". |
| `employment_type` | `Full Time`, `Part Time`, `Contractor`, `Temporary`, `Intern`, `Volunteer`, `Other` | `Contractor` keeps 24 of 138 in France, all contract. Several values joined by a comma (`Contractor,Full Time`: 136); repeated, only the last counts (112, all full time). An unknown value: HTTP 400. |
| `exclude_worldwide` | `true` | Keeps the jobs restricted to a list of countries: 11 of 24. Not sent. |
| `sort` | `recent`, `salaryDesc` | `recent` puts the newest first, but not strictly (an October job among November ones on the first page). |
| `page` | from 1 | 20 jobs a page; `totalCount` gives the end. |
| `seniority`, `company`, `timezone`, `worldwide` | | Documented, not sent. |

**Its rate limit**, measured on 2026-11-11 with distinct searches every 2 seconds: 32 answered, then HTTP 429 ("Rate limit reached. Get a free API key for higher limits") with `Retry-After: 20`, and answers again 21 seconds later; about 30 requests a minute, where its documentation says 60. Cloudflare keeps an answer an hour (`s-maxage=3600`), and an answer from its cache is not counted, which is why repeating the same searches never met the limit. A server's data centre address meets the same limit.

**A week of contract offers** (the 9 keywords of an AI and automation profile, France, Europe, the United Kingdom, the Netherlands and Ireland, from 2026-11-03): 20 offers, 10 of them AI training or labelling gigs (mercor 6, micro1 3), which the relevance filter sets aside; the other 10 include three AI engineering missions open to Europe found on neither Free-Work nor Collective.work (an LLM fine-tuning role, a backend AI role at 7,500 euros a month, LLM ops for 3 to 6 months).

## Welcome to the Jungle

A French job board, mostly permanent jobs, whose freelance offers come from companies and studios that state the work mode in a field. Visitors see the jobs matching a job title without an account (`/fr/get-started/jobs-preview`); the page is rendered from a public API on `api.welcometothejungle.com`, which answers the project's honest client, while the site's own pages refuse it (HTTP 403).

- **`fetch_offers`.** `GET /api/v3/public/jobs`, one search per keyword with the profile's contract types, every page read (10 jobs a page, ranked by relevance) up to `max_pages_per_keyword` (10), the jobs published after the cursor kept. A longer search keeps its most relevant jobs; it is not reported as truncated, since every run reads each search whatever the cursor, so the cap leaves out the least relevant jobs, never a part of the window.
- **Key facts.** `contract_type` is the contract; `remote` is the work mode (`fulltime` fully remote, `partial` and `punctual` hybrid ([why](decisions.md#which-sites-and-how-they-are-read)), `no` on site, `unknown` none); the offices give the city and the country (no country when they are in several countries); `published_at` is a timestamp; a pay `daily` in euros is the daily rate, any other pay a label (`pay_label`) the text overrides; `experience_min`/`experience_max` go to `extra`.
- **`fetch_offer_details`.** `GET /api/v3/organizations/<company slug>/jobs/<job slug>` (the item's `native_id`; the job's reference answers 404): the description, key missions, profile wanted and company as Markdown, the `tools` as skills (the site's `skills` are soft skills, named in five languages, left out), the language, the contract duration and start date.
- **Addresses.** An offer's address is `/fr/jobs/<reference>`, which redirects to its page on the site; Collective.work keeps `/jobs/<reference>` for the jobs it copies, and both share one key, so the exact deduplication merges them.

### Its search, measured

Measured on 2026-11-10 with `curl`, from the parameters in the job preview's JavaScript (the enums of its preferences form and the function that turns them into the query).

| Parameter | Values | Measured effect |
|---|---|---|
| `job_title` | free text, required | Missing: HTTP 422 "Missing field: job_title". A search by meaning on the job titles, with a relevance cut-off: `AI Engineer` and `freelance` 30 jobs, `LLM` 28, `intelligence artificielle` 35, `IA générative` 34, `Comptable` 0, `RAG`, `n8n`, `LangChain` 0. `AI agents` and `agent IA` find 605, almost all real-estate agents of one network. |
| `contract_type[]` | `freelance`, `full_time` (shown as CDI), `temporary`, `internship`, `apprenticeship`, `part_time`, `graduate_program`, `idv`, `vie`, `volunteer`, `other` | Honoured: `freelance` keeps 30 of 10,000+ for `AI Engineer`, all freelance. As a plain value instead of an array: HTTP 422. |
| `page` | 1 to `page_count` | 10 jobs a page; past the last page, an empty list. `per_page`: HTTP 422 (unexpected field). No sort and no date filter: results are ranked by relevance (`search_result.score`). |
| `locations` | JSON array of places (`country`, `country_code`, `label`, `city`...) | Honoured: France gives 1,433 of 10,000+. Not sent: freelance results are few, and the country filter applies to every offer. |
| `remote[]` | `fulltime`, `partial`, `punctual`, `no`, `unknown` | Ignored: the same jobs as without it. |
| `experience_level[]`, `salary`, `include_empty_salary` | | In the form's query, not checked. |

**A week of freelance offers** (the 12 keywords of an AI and automation profile, published from 2026-11-03 to 2026-11-10): 112 distinct, 79 in the week, 62 of them real-estate agents found by "agent". The 17 others are tech missions: 11 fully remote, 4 hybrid; daily rates stated on 10 of the 112 (210 to 800 euros). In a collection with the author's keywords, Collective.work brought 1 of the 15 tech missions of that week (5 of its offers had a Welcome to the Jungle address).

**Other routes.** The site's search used to be an Algolia index; its public key now answers only requests carrying the site's referer, so it is not used. Company pages (`/api/v3/organizations/<slug>/jobs`) list one company's jobs only.

## Upwork

A marketplace of contract work: a client posts a mission and freelancers apply, so every offer is a gig, many of them AI, automation and data work a small studio takes. Signed out, the site reads its listings from its own GraphQL search, and refuses a plain client with Cloudflare's check. This module therefore carries its own client, `_CurlSite`, which imitates Chrome's TLS and HTTP fingerprint through `curl_cffi` ([decision](decisions.md#which-sites-and-how-they-are-read)), as Cloudflare now checks Safari's ([below](#the-fingerprint-measured)).

- **`fetch_offers`.** `POST /api/graphql/v1?alias=visitorJobSearch`, one search per keyword (`userQuery`), `sort: recency`, 50 jobs a page, up to `max_pages_per_keyword` (4): 200 jobs a keyword, about two days of the site's postings. A page whose oldest job is already known ends the search, and only the jobs published after the cursor are kept, merged by job id across keywords. No filter is sent: the filters below narrow a search the analysis makes anyway, on the profile's own terms, and would drop offers the filters cannot see.
- **Key facts.** Every job is a client's contract (`freelance`). The search answers each job's full description, identical to the job page's on the 3 compared (2026-11-12), with its skills, so the offers are complete: no detail page. The description is plain text with the site's highlight markers (`H^…^H`) around the words the search matched, which nothing reads and the module strips: unlike the job pages, it carries no HTML to turn into Markdown. Pay is in US dollars, the marketplace's only currency (`SourceFacts.currency`): an hourly job's bounds become `hourly_rate_min` and `hourly_rate_max`, a fixed price both bounds of the budget (`budget_min` and `budget_max`), and an amount of zero is one the client left unset. So the pre-filter compares them in euros before any LLM step, an hourly rate with the minimum daily rate over an 8-hour day and a fixed price with the minimum budget, and the inbox shows them. A weekly retainer, which no field states, goes to a label the extraction reads instead (`pay_label`, "$1,500 / week"). A job paid by the month has no type of its own: its client lists the monthly amount as a fixed price, and the extraction reads the period in the text, which sets the budget aside ([why](decisions.md#what-a-source-states-prevails-over-the-text)). An hourly job whose client sets no range, and a fixed-price amount of zero, leave the search's answer with no pay at all: the module reads every pay field it answers (the hourly bounds, the fixed amount, the weekly retainer), so such a job's pay is only what its text states, which the extraction reads (an hourly job with no range, checked on its page on 2026-11-25, showed no amount there either). The engagement's expected duration becomes the duration (`SourceFacts.duration`, with its words in `duration_text`), and the experience level goes to `extra`. Every job is remote (`full_remote`: Upwork is a marketplace of remote work), so the work-mode filter keeps it and no badge asks to check its mode; a rare gig that asks for days on site is kept too ([why](decisions.md#which-sites-and-how-they-are-read)). The search states no country limit (the job page's `onSiteType` and the countries candidates must be in come from another query per job), so a limit the text states ("US only") is still read by the extraction and filtered on. Skills drop a parent skill whose child is listed, as the site's own code does.
- **Addresses.** The site addresses a job by its ciphertext, alone (`/jobs/~0221208...`) or in a slug (`/freelance-jobs/apply/Some-Title_~0221208.../`): both share one key, the ciphertext's digits. The id is a different number, `~02` followed by it.
- **The visitor token.** The search takes a visitor token as a bearer, valid 24 hours. One is asked per collection from the address the site's own script asks it from when its cookie (`UniversalSearchNuxt_vt`) is missing: `POST /nx/search/api/visitor/gql-token` (`TOKEN_URL`, `visitorGqlTokenUrl` in the page's config), empty, with the `Origin` and `Referer` the script's requests carry, which answers `accessToken` and `expiresIn`. No page is loaded: Cloudflare checks the site's pages more than this address, which answered where every page was checked ([measured](#the-visitor-token-measured)). A refused search — Cloudflare's check (`cf-mitigated`), HTTP 401 or HTTP 403, which a search sent with a token another session fetched may meet — fetches a fresh token and retries once, on the session in use (the same one, or the proxy session the refusal opened, below). A refusal of the token's own request propagates, and an answer with no token fails the source as a changed answer. A refusal that outlasts the retry fails the source, a HTTP 429 or 5xx is waited out for 15 seconds, then 45, a third HTTP 429 in a row going through `HTTP_PROXY` when it is set, as any source's ([the proxy fallback](#the-contract)), and the requests of a collection are 3 seconds apart.
- **A refusal keeps what it read.** A search stopped by a refusal after a page keeps the jobs read and holds the cursor (truncated, a warning in the log), so the next run reads the window again; a check or a failure before any page was read fails the source. An answer in another shape fails it too.
- **Terms.** The source reads what the site serves visitors, with no account: nothing of Upwork's API and MCP terms binds an account ([decision](decisions.md#which-sites-and-how-they-are-read)). Upwork's automation guidance (2026-11-02) does flag scripted reads of the website's pages instead of its API, so the source can be disabled (`enabled: false`). With Safari's fingerprint, a server's data centre address was refused by Cloudflare's check (a run from a server failed the source on 2026-11-12 at 17:21 UTC), while a residential address passed; with Chrome's, the server's own address was served on 2026-12-19, and from 2026-12-20 its pages were checked there while its search and its token's address still answered, until both were checked there too on 2026-12-21 ([below](#the-visitor-token-measured)). It reads the `HTTP_PROXY` fallback every source gets ([above](#the-contract)), on its own client: when a request is blocked (Cloudflare's check, HTTP 401 or 403) or refused for now a third time in a row (HTTP 429), a new client session routed through the proxy replaces the old one and the token is dropped, as a search sent with another session's token may be refused, and the request is sent again at the collection's pace; when the site blocks the proxy's address too, or refuses the token's request there for now, one more new session replaces that one, once per request; the search, bound to its session's token, waits out a refusal for now through the proxy rather than paying a new session and a token request for each. A blocked search is not sent again with the old token, which the new session's address may refuse: it fails back to the search's own retry (above), which fetches a token through the new session, as the searches after it do. Once switched, the session stays on the proxy for the rest of the collection ([decision](decisions.md#http_proxy-fallback-for-cloudflare-blocked-sources)). A rotating proxy suits it, a new session being expected to get another address ([above](#the-contract)); a sticky session (one address for a set time, `sessid` in the login or an interval set in the account) would send each new session from the address just refused. With Safari's fingerprint and a proxy, from a server on 2026-11-25, the collection's first request was refused 70 ms after it started and the rest went through the proxy: 75 offers in 51 seconds.

### The fingerprint, measured

Safari's fingerprint passed from 2026-11-12. From the daily run of 2026-12-18, Cloudflare checked the page the source then read its token from (`/nx/search/talent/?q=design`, the warm-up page; HTTP 403, `cf-mitigated: challenge`) directly, through the proxy and through a fresh proxy session, so the source failed at its first request, with the same `curl_cffi` (0.17.0) as the day before, when it read 97 offers. Measured on 2026-12-19 signed out, `curl_cffi` 0.17.0, one warm-up page each, then a search of `python` (10 jobs) when it set the token, 3 seconds apart; "challenged" is Cloudflare's check (HTTP 403, `cf-mitigated: challenge`), no token set:

| Fingerprint (`impersonate`) | Residential address | The server's data centre address, no proxy |
|---|---|---|
| `safari`, `safari18_0`, `safari17_0`, `safari_ios` | challenged | challenged (`safari`) |
| `edge` | challenged | not measured |
| `firefox` | token and search | challenged |
| `chrome` (`chrome152`) | token and search | token and search |

From the server's address with `chrome`, one token then 24 searches 3 seconds apart (12 keywords, pages at offsets 0 and 50) all answered HTTP 200 with 50 jobs, none checked. So the source imitates `chrome`, the alias `curl_cffi` points at its latest Chrome, and from that address it needs no proxy while Cloudflare serves it; the proxy fallback stays for a check.

From the daily run of 2026-12-20, Cloudflare checked the warm-up page from the server's address with `chrome` too, then through both proxy sessions, and that day's rerun failed the same way. Measured that evening from the server, `curl_cffi` 0.17.0, signed out, no proxy unless said:

- **Every page, every fingerprint, checked at the server's address.** Thirteen fingerprints (`chrome`, `chrome146`, `chrome142`, `chrome136`, `chrome131`, `chrome124`, `chrome120`, `chrome_android`, `firefox`, `firefox144`, `safari`, `safari260`, `edge`) on the warm-up page, and `chrome`, `firefox` and `safari` on four more pages (the home page, the job search, a category page, the sign-in page): all challenged. An `Accept` header for JSON or a script's `Sec-Fetch-*` headers did not change it. From a residential address at the same hour, `chrome` and `firefox` read all five pages, `safari` none.
- **The search answers there.** Its `POST` without a token answered HTTP 401 with `chrome` and `firefox`, not a check (`safari`'s was checked). With a token read through the proxy, three searches of `python` from the server's address answered HTTP 200 with 50 jobs each: the token is not refused for leaving from another address than the page's.
- **A rotating proxy passed the page about a third of the time.** Fresh sessions of a rotating proxy with `chrome`, one warm-up page each: 11 set the token in 34, over five series; the next day, almost never ([below](#the-visitor-token-measured)).

### The visitor token, measured

From the daily run of 2026-12-21, the source, which then read its token from the warm-up page through up to ten proxy sessions, failed again: Cloudflare checked the page from the server's address and through all ten. Measured that day from the server, `curl_cffi` 0.17.0, `chrome` unless said, signed out, a fresh session each time:

- **The proxy no longer passes.** Through fresh sessions of the rotating proxy, the warm-up page set the token 2 times in 12, then none in 42 (seven each with `chrome`, `chrome131`, `chrome120`, `firefox`, `edge101` and `safari`). Three more pages (the home page, the job search, `/freelance-jobs/`) were checked directly and through the proxy, and so was the search through the proxy, while from the server's address it still answered HTTP 401 without a token, not a check. From a residential address, the warm-up page set the token with `chrome` and `firefox`.
- **The token's own address.** The search's script (`UniversalSearchNuxt/_nuxt/entry.*.js`) keeps the token in the cookie `UniversalSearchNuxt_vt` and, when it is missing, posts to the page config's `visitorGqlTokenUrl`, `/nx/search/api/visitor/gql-token`, which answers `{"accessToken": "oauth2v2_…", "expiresIn": 86400}`; the top navigation's own, `/nx/top-nav-ssi/visitor-gql-token`, answers the same, and the script's other route, `/api/v3/oauth2/token`, takes a client secret only the site's servers hold. An empty `POST` from the server's address:

| Headers of the `POST` | Token answered |
|---|---|
| `Accept: application/json` alone | 2 in 6, the others checked |
| with `Origin`, `Referer` or both, as the script's requests carry | 38 in 38 |

- **The source with it.** A collection of four keywords over four days, the token asked that way and no proxy set: 9 pages, 241 offers in 25 seconds, every request from the server's address (18:20 UTC). The source itself an hour later, the proxy set: the token's address checked the server's address and the first proxy session, answered the second, and the searches followed through the proxy, 234 offers in 34 seconds.
- **An hour later, the server's address checked there too.** At 19:28 UTC the token's address checked the server's address 10 times in 10, and the search without a token was checked there as well; through fresh proxy sessions the token's address answered 10 times in 12, where the warm-up page had answered none in 42 that morning.

### Its search, measured

Measured on 2026-11-12 signed out, from a residential address, with `curl_cffi` imitating Safari (not measured again with Chrome's fingerprint, whose answers the source reads the same way), on `AI agent` unless said: its own query (`visitorJobSearchV1`), its parameters from the JavaScript bundle of the job search.

| Parameter | Values | Measured effect |
|---|---|---|
| `userQuery` | free text | `AI agent`: 1,193 jobs. The search has no date filter: the cursor comes from paging down. |
| `sort` | `recency`, `relevance+desc`, `client_total_charge+desc`, `client_rating+desc` | `recency` newest first. `relevance+desc` gave none of the same ten jobs. |
| `paging` | `offset`, `count` 10, 20 or 50 | Honoured up to 50: `count: 100` answers 50. `offset: 50` continues the list, `offset: 1000` still answers (1,193 jobs, so 24 pages). |
| `jobType` | `hourly`, `fixed` | Honoured: `fixed` 371 of the 1,193, all fixed-price. |
| `contractorTier` | `EntryLevel`, `IntermediateLevel`, `ExpertLevel` | Honoured: `ExpertLevel` 576, all expert. |
| `budget` | `0-99`, `100-499`, `500-999`, `1000-4999`, `5000-` | Honoured on fixed-price jobs and needs `jobType: fixed` (`5000-`: 20 jobs, all $5,000 or more; `100-499`: 127, $100 to $499). Sent alone it keeps the hourly jobs too (842 of 1,193). |
| `workload` | `as_needed`, `part_time`, `full_time` | Hours a week, on hourly jobs: `as_needed` and `part_time` 832 of the 1,193; the fixed-price jobs it returns state no engagement. |
| `durationV3` | `week`, `month`, `semester`, `ongoing` | Narrows the total (`week` 523, `semester` 469, `ongoing` 613 of 1,193), but the durations it returns do not match the value asked (`week` lists "1 to 3 months"), so not sent. |
| `clientHires` | `0`, `1-9`, `10-` | Honoured: `10-` 492 of 1,193. |
| `verifiedPaymentOnly`, `proposals`, `previousClients` | | Refused signed out: `verifiedPaymentOnly` is not a field of the visitor request (a GraphQL validation error). |
| `title`, `ontologySkillUid`, `category2Uid`, `location`, `timezone`, `userLocationMatch`, `visitorCountry`, `hiringNow`, `upworkNowJob`, `highlight` | | In the site's own query builder, not measured; `highlight` is sent as false, since its markers (`H^word^H`) nothing reads. |

**A job.** The search gives its title, its full description, its skills, its type (hourly, fixed-price or a weekly retainer), the hourly range, the fixed amount, the experience level, the expected duration and the creation and publication times. Signed out it gives no client fact: no country, spend, payment verification nor applicant count.

**What it brings.** Measured the same day through a paid scraping service and Upwork's MCP server: about 20 gigs a day within a budget of $50 an hour or $1,150 fixed, of which one title in 87 was already in production memory (1,904 offers seen): Upwork's gigs are its own.

**Other routes, measured and dropped.** Upwork's official API (`api.upwork.com/graphql`, OAuth 2): since mid-2026 a key may be requested only by an account with identity and payment verified, at least $25,000 earned or spent in its lifetime and a Job Success Score of 90 % or more, reviewed in about a week. Its MCP server (`mcp.upwork.com/mcp`, free): Upwork's recommendations for the freelancer profile in a few calls a run, on the user's own account and under its terms (no continuous monitoring, no agent ranking postings, outputs kept 30 days). A paid scraping service ($0.001 a start and a job): 500 jobs in 7 seconds for $0.50, client facts included, through its own account-free sessions and proxies, details cut at 300 characters. Another paid scraping service: the same jobs and addresses with the client's facts and the applicant count, at $0.0002 a job and $0.001 a start, about 3 cents a day's window in one query a collection (the keywords joined with `OR`, the title exclusions as `NOT title:(...)`), sized from the window since the service has no date filter; not used, since a refused request retries through `HTTP_PROXY` ([decision](decisions.md#http_proxy-fallback-for-cloudflare-blocked-sources)). And a plain client: refused (HTTP 403, or Cloudflare's check) whatever its headers, where a browser was served.

## Collection time, measured

With a data and AI engineer's profile, a limited run of Free-Work and Collective.work on a fresh clone, on 2026-11-24, collected 146 offers in 25 s, before the code filters, and kept 7 of the 12 it rated; read through its API (2026-11-26), Collective.work takes that profile's keywords 31 s over 3 days read back ([Collective.work](#collectivework)). The sources go in parallel in a run, so its collection lasts about its slowest source; these two sites need no detail page.

## Keywords and languages, measured

A keyword is searched as written, in whatever language, and each site treats it its own way. Measured on 2026-11-07 with eight French and English pairs ("Automatisation" and "Automation", "Agents IA" and "AI Agents", "Ingénieur IA" and "AI Engineer"...), the author's settings, France and the last 14 days, collection only:

| Source | What a French or English keyword finds |
|---|---|
| LinkedIn | Mostly the same offers either way (about two thirds shared within its 30 per keyword): its search matches across the two languages. But a short French phrase with "IA" can drift: "Agents IA" found real-estate agents, "Consultant IA" property advisers, where "AI Agents" and "AI Consultant" found AI roles. |
| Free-Work | Some terms are one for the site ("Intelligence artificielle" and "Artificial Intelligence": the same 495 offers), others are not ("Automatisation" and "Automation" share 6 of about 90). A two-word English query also matches its second word alone: "AI Consultant" brought 474 offers, most of them any consultant. |
| Collective | Some terms are one ("Agents IA" and "AI Agents", "Consultant IA" and "AI Consultant": the same offers); otherwise the French term finds more ("Intelligence artificielle" 75, "Artificial Intelligence" 1; "Automatisation" 150, "Automation" 37), except for job titles written in English in France ("Data Engineer" 108, "Ingénieur data" 34). |
| Codeur | Neither: it reads its whole feed (above). Its client projects are written in French. |

The same pairs were then judged as a run judges them (France and Europe, the code filters, then the relevance filter on the author's profile, $0.21). Counting the offers rated 6 or more, one language of a pair found 64 to 90 % of what the two found together: the English term did better for job titles and for "AI agents" (LinkedIn's drift above), the French one for fields ("IA générative", "Intelligence artificielle", "Automatisation"). The second language of a pair still added a few good offers, partly because each search returns a capped list in its own order.

Almost every offer found, whichever the keyword's language, is written in French: the language of the keyword is not the language of the offers, but the words the market uses. Job titles are often written in English in France ("AI Engineer", "Data Engineer"), fields and activities in French ("automatisation", "intelligence artificielle", "IA générative"). This is why keywords stay free text in any language, while the app itself is in English ([decision](decisions.md#english-only)).

## Platforms not covered

Surveyed on 2026-11-10 for a freelance AI profile, full remote, France and Europe: each site's offers over a week, their overlap with the sources above, how the site can be read.

| Platform | Why |
|---|---|
| Malt, Crème de la Crème | No mission board: a freelancer only receives the missions a client or the platform proposes. Malt's pages are also behind a Cloudflare challenge. |
| LeHibou, FreelanceRepublik, Cherry Pick, LittleBig Connection, Freelance.com | They post their missions on Collective.work and Free-Work (FreelanceRepublik: 4 of 4 checked on Collective; Cherry Pick: 38 missions on Collective in the week, 31 on its own board). LeHibou's site is behind a Cloudflare challenge, Freelance.com's board is signed in. |
| Comet, Club Freelance (now Mindquest), Coworkees (now Freelance.com) | Comet closed its freelancer space; all three post on Free-Work. |
| Indeed, HelloWork, APEC, Wellfound | Bot protection (Cloudflare, DataDome, Turnstile). |
| The Make community forum | About one mission a week, a copy of a Codeur.com project. |
| The n8n community forum | Its "Jobs" category (Discourse's public JSON) never held an interesting offer over a month; the real n8n missions are on LinkedIn. |
| Glassdoor | Its freelance offers are Free-Work's: in a week's sample capped at 100 offers a keyword, 31 of the 39 freelance offers carried Free-Work's syndication suffix ("(IT) / Freelance") and the 8 others were mostly not AI ([measured](#glassdoor-measured), 2026-11-11). |
| France Travail | Its API is closed to individuals (since 2026-10); 80 of its 86 freelance AI offers of the week came from Collective.work. |
| Remote OK, We Work Remotely, Remotive, Jobicy, Working Nomads, Arbeitnow, Braintrust, Freelancer.com, Hacker News | Next to no freelance AI mission open to France: full-time jobs, AI-training gigs, budgets far under 400 EUR a day, or about one offer a month. |
| Applicant tracking systems (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, Teamtailor, Personio, JOIN, Softgarden, Talentsoft; Welcome to the Jungle's, Flatchr, Taleez, DigitalRecruiters, Softy, Werecruit, Beetween, Jobaffinity) | Each company's own job board, read company by company. Across all of them, at least 8 AI engineering roles typed freelance or contract a week in Europe, mostly hybrid or on site outside France; about 3 full remote, most of them limited to one country; "contract" is often a fixed-term job. In France, outside Welcome to the Jungle's ATS, one freelance AI mission was open, also on its job board; the French ATS sampled held almost no freelance AI posting, though about 13 % of the jobs on Welcome to the Jungle's ATS never reach the job board the current source reads ([surveyed](#applicant-tracking-systems-surveyed), 2026-11-20). |

### Glassdoor, measured

Measured on 2026-11-10 and 11 from a residential address, in France (glassdoor.fr, location id 86). Glassdoor's job offers come from Indeed's platform.

- **What answers.** `curl` is refused (HTTP 403, a Cloudflare challenge), with or without a browser's headers. `httpx` with a desktop Chrome's headers (`User-Agent`, `sec-ch-ua`, `Sec-Fetch-*`) is served the search page and its API, without any cookie. An offer's own page (`/job-listing/...`) is refused (403, a challenge), and after about forty requests from the same address, a desktop browser met a Turnstile page there ("Réservé aux humains"). A headless Chrome is refused, a Chrome driven with a visible window served. The projects that read it at scale (JobSpy, the paid scraping services) impersonate Chrome's TLS fingerprint through residential proxies; data centre addresses are reported refused.
- **Its search API.** `POST /job-search-next/bff/jobSearchResultsQuery`, a JSON body: `keyword`, `locationId` and `locationType` (`COUNTRY`), `numJobsToShow` (30), `pageCursor` (from `paginationCursors`), and `filterParams`, a list of `{filterKey, values}`: `fromAge` (1, 3, 7, 14, 30 days), `remoteWorkType` (1, remote only), `jobType` (`fulltime`, `parttime`, `contract`, `internship`, `temporary`, `apprenticeship`, `entrylevel`), `jobTypeIndeed` (`ZG59D` "Indépendant / freelance", `5QWDV` "CDI"...), `sortBy` (`date_desc`). `llm` in France over 7 days: 265 offers, 6 remote only, 23 freelance.
- **A card.** Title, employer, place (`locationName`, `locId`), `ageInDays` (a day, no time), `jobType`, `remoteWorkTypes` (rarely filled), pay (`payPeriod`, `payPeriodAdjustedPay` p10/p50/p90, its source), Indeed's attributes ("CDI", "Télétravail", "Indépendant / freelance"), one or two sentences of text (`descriptionFragmentsText`) and `seoJobLink` (`?jl=<listing id>`). The full text is in the search page opened with `?jl=<listing id>`, which embeds that offer's description.

**Compared with Free-Work** on 2026-11-11: the 9 keywords of an AI and automation profile, France, the offers published from 2026-11-03.

| | Glassdoor (a paid scraping service, up to 100 a keyword, $0.22) | Free-Work (its API) |
|---|---|---|
| Offers | 387, a sample capped at 100 a keyword (`llm` alone has 265 over the week): 229 full time, 65 internships, 35 contract, 37 untyped, 21 with another or several types | 286 |
| Freelance | 39 (a contract, or "freelance" in the offer): 31 with Free-Work's syndication suffix ("(IT) / Freelance"), 21 of them matched one by one to an offer in Free-Work's results for the same keywords; 8 others, of which one AI automation mission (also on Collective.work through Indeed), the rest not AI or not freelance | 214, of which 30 in the Glassdoor sample (same company and a similar title) |

### Applicant tracking systems, surveyed

Surveyed on 2026-11-20 for a freelance AI profile, full remote, France and Europe: whether the job boards companies publish through their applicant tracking system (ATS) hold freelance missions a source could read. An ATS board belongs to one company, so a source needs the list of companies first.

- **How it was measured**, without any paid call:
  - Stapply's free dataset of ATS jobs (`kalil0321/ats-scrapers`): a daily snapshot of every job open on the boards it knows, here the one of 2026-11-20, with the ATS's own label (`commitment`) and fields Stapply derives from it (`employment_type`, `engagement_type`), the country (`country_iso`) and the publication date (`posted_at`);
  - Workable's feed of all its customers' jobs, and its job board's API, searched with 12 keywords of an AI profile, contract jobs of the last 30 days;
  - one request to each of 900 boards, 300 drawn at random per ATS from the `storesignalhq/ats-job-boards` directory, on Greenhouse, Ashby and Recruitee: the same order as the dataset (0, 1 and 5 jobs with an AI title, freelance or contract, in Europe, against 3, 11 and 24 among the dataset's 7,363, 4,171 and 2,972 companies).
- **What counts.** A job is freelance when its type says so (Stapply's `independent_contractor`, read from Lever's, Recruitee's and Personio's labels; a "Freelance", "Contractor" or "B2B" label on Lever, JOIN or Softgarden) or its title does (freelance, contractor, indépendant, freiberuflich...); contract when its type is Contract and says no more (Lever, Ashby, Workable, SmartRecruiters, Recruitee, JOIN; on Talentsoft, a public post open to contract civil servants), which mixes freelance work with fixed-term employment; fixed-term, seasonal, internship and permanent types are left out. Greenhouse and Teamtailor give no type: their figures come from the title alone. AI is read in the title (AI, IA, LLM, GenAI, machine learning, agentic, RAG, n8n, automation...); an AI engineering role is an engineer, architect, scientist, developer or researcher among those titles, AI-training and evaluation gigs, test, marketing and sales titles left out, each one read.

| ATS | Public reading | Contract type | Robots and terms |
|---|---|---|---|
| Greenhouse | `boards-api.greenhouse.io/v1/boards/{slug}/jobs`, documented, no key | None: only the custom fields a company exposes (`metadata`) | Allowed (`/embed/` only is disallowed); no clause on third parties |
| Lever | `api.lever.co/v0/postings/{slug}?mode=json` (EU accounts on `api.eu.lever.co`), documented, with `commitment`, `location` and `team` filters | `categories.commitment`, free text per company ("Contract", "Freelance", "Contractor", "B2B"...); `workplaceType`, `country` | Allowed, one request a second (`Crawl-delay: 1`); its documentation says published postings may be scraped by third parties |
| Ashby | `api.ashbyhq.com/posting-api/job-board/{slug}`, documented for a company's own careers page | `employmentType`: `FullTime`, `PartTime`, `Intern`, `Contract`, `Temporary`; `workplaceType`, `isRemote`, the address's country | The API host has no robots file (HTTP 401); `jobs.ashbyhq.com` disallows `/api/` |
| Workable | Every customer's jobs in one feed, `www.workable.com/boards/workable.xml` (gzip, 147 MB, refreshed hourly, published for job boards); its job board's API, `jobs.workable.com/api/v1/jobs` (`query`, `location`, `employment_type`, `workplace`, `day_range`, `pageToken`); one company's jobs at `apply.workable.com/api/v1/widget/accounts/{slug}` | `jobtype`: Full-time, Part-time, Contract, Temporary, Other; `remote` | Allowed on the feed, the API and `apply.workable.com`; the board disallows its `/search?` pages. Workable also offers an official connector of its job search for AI assistants |
| SmartRecruiters | `api.smartrecruiters.com/v1/companies/{id}/postings`, documented as public | `typeOfEmployment`, a label per company | Its robots file disallows everything to every agent but LinkedIn's: not probed |
| Recruitee | `{slug}.recruitee.com/api/offers/`; from 2027-02-10 it needs a token each company generates, its XML feed staying open | `employment_type_code`: `fulltime_permanent`, `fulltime_fixed_term`, `contract`, `freelance`...; `remote`, `hybrid`, `on_site`, `country_code` | No clause found |
| Teamtailor | An RSS feed per company (`/jobs.rss`, also on a company's own domain), 100 items at most; JSON-LD on each job page | None in the feed (`remoteStatus`, `tt:country`, `pubDate` are); a job page's JSON-LD `employmentType` said FULL_TIME on 9 of 24 jobs whose title says freelance | `/jobs` allowed; the terms bind its customers only |
| Personio | `{slug}.jobs.personio.de/xml` | `employmentType`: `permanent`, `intern`, `trainee`, `freelance`; no country, only the office | Allowed; no clause found |
| JOIN | An API with a token per company | A contract type per country ("Freelance", "Contract", "Employee"...) | Its sitemap answered a Cloudflare block (HTTP 403) to an honest client; its terms forbid automated access |

**Open jobs on 2026-11-20** (Workable: its own feed; the others: Stapply's snapshot, with the number of companies it reads).

| ATS | Open jobs | In Europe | In France | Freelance, Europe | Contract, Europe | AI title, freelance or contract, Europe | AI engineering roles among them | Published in the last 90 days | In the last 14 days |
|---|---|---|---|---|---|---|---|---|---|
| Greenhouse (7,363 companies) | 208,640 | 17,172 | 1,121 | 197 (title) | 81 (title) | 3 | 2 | 2 | 0 |
| Lever (2,377) | 70,632 | 11,854 | 1,720 | 409 | 3,157 | 122 | 23 | 8 | 2 |
| Ashby (4,171) | 65,549 | 3,324 | 371 | 112 | 196 | 11 | 3 | 3 | 1 |
| Workable (all customers) | 170,725 | 41,261 | 1,632 | 2,802, freelance or contract | | 142 | 17 | 9 | 4 |
| SmartRecruiters (11,876) | 401,017 | 100,953 | 29,439 | 259 | 3,046 | 26 | 17 | 11 | 5 |
| Recruitee (2,972) | 42,444 | 36,233 | 2,719 | 615 | 1,247 | 24 | 10 | 6 | 3 |
| Teamtailor (3,192) | 68,095 | 51,526 | 11,571 | 304 (title) | | 10 | 8 | 5 | 1 |
| Personio (5,564) | 35,929 | no country on 34,035 | | 485 in all | | 25 in all | 0 | 0 | 0 |
| JOIN (25,584) | 29,646 | 28,656 | 881 | 1,095 | 696 | 22 | 3 | 1 | 0 |
| Softgarden (912) | 35,266 | 34,974 | 390 | 192 | 2 | 0 | 0 | 0 | 0 |
| Talentsoft (164) | 20,412 | 14,857 | 12,923 | 53 | 4,348 (public posts) | 11 | 6 | undated | undated |
| **All the above** | | | | | | | **89** | **45** | **16** |
| Welcome to the Jungle, already a source | 88,315 | 67,136 | 57,841 | 1,938 | 224 | 24 | 11 | 11 | 6 |

- **What the AI titles are**, read one by one: mostly AI-training and evaluation gigs (language specialists, annotation, panels of experts), test automation, marketing automation and sales. Of the 45 AI engineering roles published in the last 90 days, outside Welcome to the Jungle, most are in Poland, Czechia, the United Kingdom, Ireland and Belgium, hybrid or on site, many through staffing firms; 15 are full remote, 2 of which say they are open across Europe, the others naming one country. "Contract" is as often a fixed-term employee as a freelancer: French consultancies on SmartRecruiters type jobs Contract without saying more, a Polish B2B contract is a freelance one.
- **In France**, 10 AI engineering roles open outside Welcome to the Jungle: 1 freelance mission (also on Welcome to the Jungle), 2 consultancy jobs typed Contract, 1 part-time prompt-engineering gig, and 6 posts of one public employer open to contract civil servants.
- **New roles a week.** The jobs open on 2026-11-20 and published in the 14 days before give 16 AI engineering roles in Europe, 6 of them full remote: about 8 a week, 3 of them full remote, as a lower bound, since a role filled within the 14 days is gone from the snapshot. Himalayas alone brings about three AI engineering missions open to Europe a week ([measured](#himalayas)). Workable's job board, searched with 12 keywords of an AI profile over 30 days, gave 627 contract jobs: 196 in Europe, 26 of them with an AI title (the feed's AI engineering roles among them), and 4 in France, none of these 4 an AI engineering role.
- **Overlap**, 16 roles checked on 2026-11-20 against the current sources: 6 full-remote ones, the 3 French ones typed freelance or contract by a private employer, 7 hybrid or on site, from every ATS above. Himalayas, which lists remote jobs only, carried 2 of the 6 full-remote ones; Welcome to the Jungle the French freelance mission; Free-Work none of the 3 French ones. LinkedIn was not measured: its guest search answered HTTP 429 to the research address after a few searches.
- **Finding the companies.** No ATS lists its customers, except Workable through its feed. Free lists: Stapply's dataset (the companies it reads per ATS are in the table, refreshed daily, the scrapers MIT-licensed), the `storesignalhq/ats-job-boards` directory (15,647 boards on Greenhouse, Lever, Ashby, Workable, SmartRecruiters and Recruitee, checked on 2026-11-16, CC BY 4.0), Common Crawl's URL index (HTTP 502 and 504 on most queries on 2026-11-20). None is specific to France. Reading every board of these lists is one request per company and per day, tens of thousands for the main ATS. Paid services that already merge ATS boards: Fantastic.jobs ($4 per 1,000 jobs through a scraping marketplace, with a contractor type and a work arrangement read by an LLM; $45 for 5,000 jobs a month directly), TheirStack (200 free credits a month, then from $49 for 1,500 jobs), a paid scraper over the directory above ($1 per 1,000 jobs, plus $0.30 a run over 500 boards), Mantiks (190 euros a month, a freelance filter, mostly job boards), Techmap ($29 a month for 30,000 postings). Search APIs to find boards by query: Google's Custom Search JSON API is closed to new customers, Brave costs $5 per 1,000 queries, SerpApi from $10.
- **Footprint in France**, companies in France per ATS as TheirStack infers them from job ads (read on 2026-11-20): Welcome to the Jungle 1,882, Taleez 1,095, Flatchr 1,035, Workday 756, Teamtailor 567, SmartRecruiters 534, Recruitee 305, Beetween 184, Workable 179, Lever 164, Greenhouse 128, Talentsoft 127, Ashby 83, Softy 46, Personio 14.

**The French ATS**, sampled on 2026-11-20 board by board (375 requests in all, none met a challenge or a CAPTCHA; one host answered a plain HTTP 403), on boards found through web searches, some of which included "freelance": the freelance counts are upper bounds. Across 135 boards, 4 freelance postings had an AI or data angle, none about LLMs or agents.

| ATS | Public reading | Freelance value | Boards | Postings | Freelance | Of which tech or AI |
|---|---|---|---|---|---|---|
| Welcome to the Jungle's ATS (Welcome Kit) | `www.welcomekit.co/api/v1/embed?organization_reference={ref}`, documented without sign-in, the reference in the company's career page; JSON-LD on job pages; robots allows all, the terms forbid automated tools as the job board's do | `contract_type` "Freelance"; no work mode; `websites_urls` lists where a job is published (`wttj_fr`: the job board) | 22 | 451 | 16 | 2 software, 1 of them AI |
| Flatchr | `careers.flatchr.io/company/{slug}.json`, documented; the contract list at `api.flatchr.io/contracts` | `contract_type_id` 5; `remote` `notime`, `parttime`, `fulltime` | 19 | 187 | 2 | 0 |
| Taleez | `{slug}.taleez.com/api/careez` (taleez.com's robots disallows `/api/`, the companies' hosts nothing); a sitemap of every customer's jobs (10,828), without contract type | `contract` `FREELANCE`; `remote` | 16 | 335 | 67 | 15, at one IT consultancy, 0 AI |
| DigitalRecruiters | `POST api.digitalrecruiters.com/public/v1/careers-site/job-ads?domainName={career host}`, from the career site's code; `Crawl-delay: 10` | `contract_type_id` 5, "Freelance / indépendant" | 11 | 2,489 | 2 | 0 |
| Talentsoft | An RSS feed per site, 20 items at most; the full list in HTML only | Contract ids per customer | 10 | 698 | 0 | 0 |
| Softy | `{slug}.softy.pro/offers`, JSON in the page | `filter[contract_type]=7` | 14 | 923 | 638, 633 of them on one franchise's board | 0 |
| Werecruit | `careers.werecruit.io/fr/{slug}`, JSON in the page (`window.allOffers`); a sitemap of 20,235 offers from 1,217 companies | `Type` 2, "Indépendant" | 19 | 4,932 | 645, 635 of them commission-only sales agents | 3 |
| Teamtailor, French boards | RSS, above | Title only | 20 | 633 | 48, 37 at two recruitment firms | 4 data and software, 0 AI |
| Beetween | WordPress career sites, `/wp-json/wp/v2/job`, a contract taxonomy with Freelance and `job_remote` | Freelance | 1 (the vendor's own; the default customer host answered HTTP 403) | 12 | 0 | 0 |
| Softgarden | `{slug}.career.softgarden.de/jobs.feed.json` | `employmentType` CONTRACTOR | 3 | 123 | 0 | 0 |
| Jobaffinity | No public list: an API with credentials from the vendor | | | | | |

- **Beyond the job board.** Of the 451 Welcome Kit jobs, 60 (13 %) were not published on Welcome to the Jungle's job board, all from the 7 sampled companies without a profile there, 4 freelance among them (the AI one included). Two of these 4 were looked up in the job board's API and were missing from it; a freelance job published on the job board, looked up the same way, was there. An incubator's multi-company board on Welcome Kit held 647 jobs from 114 companies, 16 of them freelance, searchable through its page's own search key.

## Add a source

A minimal source for a hypothetical JSON job board:

```python
# src/indijobhunter/sources/example_board.py
"""Example Board source: a hypothetical JSON job board, its newest missions in one request."""

from collections.abc import Callable
from typing import Any

import httpx
from pydantic import Field

from indijobhunter.domain.items import RawItem, SourceFacts
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.base import (
    LOGO_FOLDER,
    BaseSource,
    FetchResult,
    OptionText,
    SearchRequest,
    SourceError,
    SourceOptions,
    SourceSpec,
    register_source,
    sleep_unless_the_run_ends,
)
from indijobhunter.sources.http import PoliteHttpClient
from indijobhunter.sources.values import iso_datetime

BASE_URL = "https://jobs.example.test"
REQUEST_DELAY_SECONDS = 1.0


class ExampleBoardOptions(SourceOptions):  # unknown keys in the settings are rejected
    max_items: int = Field(default=100, ge=1, le=500)  # how much it reads: a bounded setting


class ExampleBoardSource(BaseSource):
    """Example Board's newest missions, complete as listed; no keyword search."""

    name = "example_board"

    def __init__(
        self,
        options: ExampleBoardOptions,
        client: httpx.Client | None = None,  # a mocked site in the tests
        sleep: Callable[[float], None] = sleep_unless_the_run_ends,  # a stop ends its waits
    ) -> None:
        self._options = options
        # Pacing, retries and errors: the shared client turns any failure into a SourceError.
        self._http = PoliteHttpClient(
            min_delay_seconds=REQUEST_DELAY_SECONDS,
            max_delay_seconds=REQUEST_DELAY_SECONDS,
            client=client,
            sleep=sleep,
        )

    def fetch_offers(self, request: SearchRequest) -> FetchResult:
        self._http.start_collection()
        payload = self._http.get_json(f"{BASE_URL}/api/missions")
        # Every value of the answer is read here, so an answer of another shape is a SourceError
        # (the conformance kit sends some), never a KeyError or a TypeError.
        try:
            rows = list(payload["missions"])[: self._options.max_items]
            items = [self._item_from_row(row) for row in rows]
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SourceError(
                SourceErrorKind.UNEXPECTED_FORMAT, f"unreadable missions: {exc!r}"
            ) from exc
        items = [item for item in items if item.published_at > request.since]
        newest = max((item.published_at for item in items), default=None)
        return FetchResult(items=items, new_cursor=newest)

    def close(self) -> None:
        self._http.close()

    def _item_from_row(self, row: dict[str, Any]) -> RawItem:
        return RawItem(
            source=self.name,
            native_id=str(row["id"]),
            url=row["url"],
            published_at=iso_datetime(row["published_at"]),  # UTC when it states no time zone
            title=row["title"],
            text=row["description"],
            # The site's fields, translated to the common format.
            facts=SourceFacts(company=row.get("company"), skills=list(row.get("tags") or [])),
        )


register_source(
    SourceSpec(
        "example_board",
        ExampleBoardOptions,
        ExampleBoardSource,
        display_name="Example Board",
        logo=LOGO_FOLDER / "example_board.svg",  # the site's own icon
        description={
            "en": "What the site offers, in one sentence.",
            "fr": "Ce que le site propose, en une phrase.",
        },
        options_text={  # each option but `enabled`, for the Sources page
            "max_items": OptionText(
                label={"en": "Offers read", "fr": "Offres lues"},
                hint={"en": "The newest first.", "fr": "Les plus récentes d'abord."},
            ),
        },
    )
)
```

Every module of `sources/` is imported at start-up and registers itself: there is no list to edit, in the core or in the interface. Give it its switch in the defaults of the settings, [`config/defaults/settings.yaml`](../src/indijobhunter/config/defaults/settings.yaml), every install then having it (`enabled: false` for a source that should run only once switched on, such as a paid one); its options default in its options model, each a number with `ge` and `le` bounds, named in its `SourceSpec` (`options_text`):

```yaml
sources:
  example_board:
    enabled: true
```

Then:

1. **Conformance.** Add a case to [`tests/test_source_conformance.py`](../tests/test_source_conformance.py): how to build the source against a mocked site, and the `SourceFacts` fields it fills there (`extra`'s keys as `extra.<key>`). The kit checks every source the same way: its name, logo and description in both languages declared, every option a bounded number with its label and hint in both languages, built without network, offers in the common format, the `SourceFacts` fields its case declares, own URLs recognised, details completed or left unchanged, every client it opens closed by `close()`, failures (a site down, unreachable or answering something else) turned into `SourceError` or into a partial result that holds the cursor. A source reworked to read its site another way keeps its case's fields, unless its decision says why one goes.

   ```python
   def _example_board_site(request: httpx.Request) -> httpx.Response:
       return httpx.Response(200, json=json.loads((FIXTURES / "example_board.json").read_text()))


   CASES = {
       ...,
       "example_board": Case(
           build=lambda handler: ExampleBoardSource(
               ExampleBoardOptions(), client=_client(handler), sleep=lambda _: None
           ),
           site=_example_board_site,
           facts=frozenset({"company", "skills"}),
       ),
   }
   ```
2. **Tests of its own**, on synthetic fixtures in `tests/fixtures/` (no real offer, company or person).
3. **Its search filters**, as measured on the site: which parts of the scope it sends, by [the contract](#the-contract)'s rule, and `remote_only=True` for a site of remote work only.
4. **Settings and docs.** Its switch, commented, in `config/defaults/settings.yaml`, a section in this page with each filter it sends or leaves out and why, and its box on the architecture diagram; the [`add-source`](../.claude/skills/add-source/SKILL.md) procedure lists every place that names the sites.

[`free_work.py`](../src/indijobhunter/sources/free_work.py) (a JSON API with pagination) and [`linkedin.py`](../src/indijobhunter/sources/linkedin.py) (HTML pages in two phases, random pacing, a redirect read as a refusal) are complete examples.
