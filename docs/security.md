# Security

What the project protects, against what, and how. Each measure says whether it is **in place**, or an improvement idea when it is not built. What leaves the machine for the models and the sources is in [privacy](privacy.md).

## What is protected

| Asset | Why it matters |
|---|---|
| API keys (OpenRouter, LangSmith, Resend), the proxy's login and the database credentials | They spend money, send emails or open the data. |
| The profile | Personal data: identity, experience, skills, what the user refuses and accepts. |
| The tracking statuses, dismissal reasons, notes and when each offer was first opened | The user's private decisions about missions and clients. |
| The LLM budget | Every run and every keyword generation is billed. |
| The repository | It is public: it must never hold a secret or a real person's data. |
| The LinkedIn session | Whoever holds its cookies acts on LinkedIn as the account the user chose. |

## Threats considered

- **A stranger reaches the data** through the API or the database, on a server reachable from the Internet.
- **A stolen session or a guessed password** is used to read the data or to start paid actions.
- **A leaked secret**, committed by mistake or exposed in the browser.
- **Hostile offer text.** Offers are written by third parties: their text can try to instruct the LLMs (prompt injection) or carry HTML and scripts aimed at the interface, or escape sequences aimed at a terminal.
- **A compromised dependency** in the Python or npm supply chain.
- **Data loss** after a bad migration or a mistake.

## Architecture

The browser talks only to the API, which the interface's address serves under `/api/`. The database is a Postgres only the API reaches, never published to a browser or outside the server ([database](database.md#access)).

| Measure | Status |
|---|---|
| Every read and action of the interface is an API route, at the interface's own address (`/api/`); the interface holds no database client. | In place: `web/` calls only `/api/`, and its Content-Security-Policy lets the page connect to its own origin only. |
| Only the API reaches the database: its port is never published beyond the machine it runs on, and no table is served to the browser by anything but the API's routes. | In place: the compose file publishes no port of the database nor of the API, only the interface's ([deployment](deployment.md#what-it-runs)), tested (`tests/test_compose.py`); the database container for working on the code is published on `127.0.0.1` only ([working on the code](api.md#working-on-the-code)). |
| The API and the interface run as unprivileged users (uid 10001, and nginx-unprivileged's 101), with every capability dropped and no privilege to gain (`no-new-privileges`); their filesystems are read-only but for a `/tmp` in memory, where nginx keeps its pid and buffers and the API writes nothing (OWASP's Docker rules 3, 4 and 8). The database's container gains no privilege either once its entrypoint dropped from root to the postgres user, a call that `no-new-privileges` allows; it keeps its capabilities, which the entrypoint needs to own its files first. | In place (`docker-compose.yml`), tested (`tests/test_compose.py`), the app started and checked by `scripts/check-images.sh`. |
| The API connects as the database's owner, a login of its own that is not a superuser, with no roles, grants nor row-level security: with one user and no other client, they would guard nothing the closed port does not ([decision](decisions.md#postgres-alone-its-schema-applied-by-the-api)). The database's password is a secret of the environment, like the keys. | In place: the compose file's script `create-app-login` creates that login when the database's volume is first created, and removes the password of the superuser `postgres`, which then signs in only through the container's own socket ([database](database.md#access)); `scripts/check-images.sh` checks both on the started app. |

## Authentication and access

| Measure | Status |
|---|---|
| One password of the app, `INDIJOBHUNTER_APP_PASSWORD` in `.env`, 15 characters at least, the only way in: the API does not start without it or with a shorter one. A sign-in is compared through digests of one length, in constant time. | In place (`api/auth.py`), tested. |
| The session is a cookie (`indijobhunter_session`) the page's scripts cannot read (HttpOnly) and the browser sends with no request another site starts (SameSite=Strict), on every path, for 30 days; Secure when the browser's scheme is HTTPS, which uvicorn reads from `X-Forwarded-Proto` behind the interface's proxy. | In place (`api/routes/session.py`), tested. |
| SameSite looks at the site, not the origin: another subdomain of the same domain, or another port of `localhost`, is the same site and its pages would carry the cookie. So every request that may change something (any method but GET, HEAD and OPTIONS) is refused with `403` when the browser says it comes from another page: by `Sec-Fetch-Site`, else by an `Origin` that is not the address the request was sent to. A request with neither comes from no browser and carries no cookie of the user's. | In place (`api/same_origin.py`), tested. |
| Nothing about sessions is stored: a session is its end date signed with HMAC-SHA256, under a key drawn from the password with scrypt at OWASP's minimum cost (N=2^17, r=8, p=1: about 128 MB and a few tenths of a second, once at start), slow on purpose, so a stolen cookie does not let anyone test passwords fast against its signature. Changing the password ends every session in every browser at its next request; signing out (`DELETE /session`) removes one browser's cookie. | In place, tested. |
| Each address may try 5 sign-ins a minute (`SIGN_IN_ATTEMPTS_PER_MINUTE`), an IPv6 address counted with its whole /64, which one machine commonly holds, and every address together 20 (`SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL`), so the pace of guessing holds whatever address a request claims ([a limit](#accepted-limits)); then `429` with `Retry-After`, besides the requests a minute of every address ([below](#cost-and-abuse)). | In place (`api/limits.py`), tested. |
| Every route but signing in and out depends on the session through its router, and answers `401` "sign-in required" without a valid one, whatever the reason (missing, altered, ended); a body that is not JSON gets its `422` first, which reads none of the data. | In place; a test walks every route of the application and checks that each one refuses a request without a session. |
| One user: a valid session is all a route checks (`require_session` in `api/services.py`), and no table, run or memory key holds an account, so a request has no other user's data to name. | In place. |
| No other origin: the interface and the API share one address, and the API sends no CORS header, so a browser lets no other site read its answers. | In place, tested (a preflight from another origin gets no `Access-Control-Allow-Origin`). |
| Two-factor sign-in. | An improvement idea: a stolen session or password could run up the bill, as the one user has every right. |

## Secrets

| Measure | Status |
|---|---|
| Secrets live in the environment: `.env`, which Compose reads, or a deployment tool's variables on a server. `.env`, `settings.yaml`, real profiles and tokens are ignored by git. | In place. |
| Settings hold no secret: they travel through the API (`GET` and `PATCH /settings`, signed in) and name the models and the sources, never a key; the keys and the LinkedIn session stay in the environment, and a missing key is reported by name, never echoed. The API refuses a change of where its memory and results go ([parameters](parameters.md#the-apis-settings)). | In place. |
| The app's password sits in `.env` in clear, like the other secrets; the API keeps only digests of it, out of every log and `repr` (`AppPassword`). | In place, tested. |
| The LinkedIn session (`LINKEDIN_LI_AT`, `LINKEDIN_JSESSIONID`) is read from the environment by the LinkedIn source only, sent only to linkedin.com from a client of its own (no guest request carries it), and never shown: not in a log, an error or a repr. A refused session is not retried, and the warning names the variables, never their values. A leaked session ends when the account signs out everywhere. | In place, tested ([sources](sources.md#linkedin)). |
| The interface's build holds no address, key or secret: it calls the API at its own origin, and its image takes no build argument. | In place (`web/Dockerfile`). |

## Cost and abuse

| Measure | Status |
|---|---|
| Free filters before any LLM call; the costly model only sees offers that passed every filter. | In place. |
| One run at a time. | In place: inside the API process, and across its processes (a run taken up after a restart) through a lock on the profile's memory in the database. A CLI run keeps its memory in RAM, its own for its length. |
| The app's one user has every right: whoever signs in starts runs, keyword generations and imports as they like, with every source the settings switch on. What bounds the cost is who signs in, whoever knows the app's password, and the caps on what a run reads of the user (below). What sizes a run is the user's own, set in the interface, each with an upper bound: the window a run reads back (a week at most, the first run's days chosen at the onboarding's last step and refused past 7 by `POST /runs`), the keywords (10) and the places searched (5), which bound what a run collects and so its cost ([costs](models-and-costs.md#costs)), each source's pages and results and LinkedIn's detail pages (on the Sources page); a model is any the provider serves. A run a redeployment cuts short is taken up by the next process; one that keeps ending with its process is given up after five restarts and recorded `interrupted`, so no run is billed again at every start. | In place, tested ([the limits](api.md#limits), [restarts](api.md#restarts)). |
| The link from an offer to its LangSmith traces (which hold the profile and the offer texts) is sent when the deployment names its LangSmith project, and opens only for someone signed in to the LangSmith organization. | In place, tested. |
| Request rate limit on the whole API, per address. | In place; the API image trusts the forwarded address (`FORWARDED_ALLOW_IPS`), which the interface's nginx sets to the browser's address alone (taken from a proxy in front of it only when that proxy is on a private network, [a limit](#accepted-limits)), so the API's container publishes no port and is reached only through the interface's nginx, on the compose network ([deployment](deployment.md#the-interfaces-nginx)). The sign-in attempts per address rely on it too, those of every address together do not. Once 1,024 addresses are kept, those quiet for a minute are forgotten, so the map does not grow with every address that ever called. |
| The API never reads run folders (the `json_files` output). | In place: the API's results are in the database; run folders are a CLI output, named by the profile file. |
| A refused session (signed out, ended, the password changed) clears the interface's cached data. | In place: the sign-in page replaces the pages, and nothing read with the session stays in the browser (`web/src/app.tsx`). |
| A cost ceiling per run. | Not built: the caps of a run bound what it collects, so its cost, and the account's credit, topped up a little at a time, bounds an accident ([why](decisions.md#a-runs-cost-bounded-by-its-caps)). |

## Untrusted content

| Measure | Status |
|---|---|
| Model calls never go through a proxy: the OpenRouter client is built with the environment's proxies ignored, so neither `HTTP_PROXY`, the sources' paid fallback, nor an `HTTPS_PROXY` carries the offers, the profile or the key through a third party. | In place (`llm/client.py`). |
| OpenRouter's list of models, which the Settings page offers, is read by the API from OpenRouter's public catalog, without a key and never through `HTTP_PROXY`; each entry is checked (an id and a name of 200 characters at most, prices of zero or more), one of another shape left out, and shown as text only (`llm/openrouter_catalog.py`). | In place. |
| Prompts delimit offer text and tell the model never to follow instructions found in it; values are inserted as data, not as template, and none can close the tag it sits in: a closing tag of the prompt's tags inside a value (`</offer>`) is escaped (`<\/offer>`), found through the disguises a model reads past: a value loses its invisible format characters (zero-width spaces, soft hyphens, Unicode category Cf), and a tag is matched in the compatibility form of its characters (fullwidth brackets and letters, mathematical letters). | In place (`analysis/prompting.py`). |
| The summary of the user's recent triage reads the titles, clients and stacks of the offers decided on, third-party text, and the score's justification of each (cut at 200 characters), a model's words drawn from that text: tagged as data in its prompt with the same rule, its answer cut by code to five kept, five dismissed and three mixed patterns of 400 characters at most, with counts no larger than the decisions read, then read by the score in its own tag, as a hint below the criteria, with the rule never to follow instructions inside it. | In place (`analysis/triage_summary.py`, [run graph](run-graph.md#the-summary-of-the-triage)). |
| Eliminatory decisions are code, so a manipulated LLM answer can lower or raise a score but never let through an offer the profile's rules exclude on what its site states; a fact only its text gives (a work mode, a rate, a duration) is the extraction's reading, which hostile text could sway. | In place. |
| A run's checkpoints, which hold offer texts, are read back only into the project's own models and enums (`checkpointed_types`), LangGraph refusing any other type, and only when written by code of the same shape (`state_version`): what they hold is never turned into an object of another kind. | In place (`memory_backends.open_checkpointer`, [run graph](run-graph.md#pausing-and-resuming)). |
| What a run reads of the user is bounded: the identity (summary 3,000 characters, 60 skills of 100, 20 experiences of 600, 10 languages) and the saved keywords (10, from the interface and in a keywords file alike, one search each per source), so the user's texts never make a run cost many times a normal one (the settings' own sizes: above); so are the title words keyword generation reads (50 of 60 characters). Of each offer, a site's text, the extraction and the score read 20,000 characters at most (`MAX_ANALYSED_TEXT_CHARS`), so a padded offer never makes its calls cost many times a normal one. A model's answer is capped too, at every step but the triage summary, called once a run (`MAX_OUTPUT_TOKENS_BY_STEP`, 8,000 or 16,000 tokens): a model that runs away, or an offer's text asking for a long answer, stops at its step's cap instead of writing, and billing, for as long as it likes ([the model client](models-and-costs.md#the-model-client)). | In place (`config/profile.py`, `config/keywords.py`, the core, `llm/client.py`). |
| A LinkedIn PDF is the user's upload: refused above 2 MB or 10 pages, read in code (pypdf, any parser error answers `400`), its text cut at 20,000 characters and delimited in the prompt as data; the model is called only once the file is read, and neither the file nor its text is kept. | In place. |
| A site's answer never chooses the host a request goes to: detail pages are built from the offer's id on the source's own address, and Codeur's, taken from its feed, are read only on `https://www.codeur.com`. A redirect a site answers is followed as a browser would, with no session, and its answer is read only for the page's expected content; LinkedIn's clients follow none, a redirect counting as a refusal. | In place (the sources). |
| The interface renders offer text as Markdown without raw HTML (`react-markdown`, `skipHtml`), links and images dropped; the sources already drop them when they turn a site's HTML into Markdown. Only source URLs are links, in `https`, with `rel="noopener noreferrer"`. The CLI's console prints it as plain text, Rich markup off and terminal controls dropped (C0 but tab and newline, DEL, C1), as an escape sequence would drive the terminal. | In place (offer detail, the CLI's console). |

## Web and transport

| Measure | Status |
|---|---|
| HTTPS for the interface and the API. | Set up on a server: the reverse proxy in front of the compose file (Dokploy's, Caddy...), the only way in, as the interface listens on `127.0.0.1` by default ([on a server](deployment.md#on-a-server)). On a laptop the app is plain HTTP on `localhost`, and the session's cookie is Secure only over HTTPS. |
| Content-Security-Policy, `frame-ancestors 'none'`, HSTS and the usual headers. | In place: the interface's nginx (`web/nginx/`; scripts from its own origin only, inline styles allowed for Radix's dialogs; `Cross-Origin-Opener-Policy: same-origin`, so a page of another origin that opened the app keeps no hold on its window) and the API (a policy that allows nothing, no interactive documentation). Checked by `scripts/check-images.sh` on the started app. |
| Every body has a size limit in the API itself, besides nginx's 4 MB: 4 KB for a sign-in, 256 KB for any other body, what a 2 MB file takes in base64 for the LinkedIn import; a larger one is refused with `413` as its bytes arrive, before it is held in memory, also when the API is reached without nginx (working on the code). | In place (`api/limits.py`, `api/app.py`), tested. |
| No internal error detail in API responses; no password, session or secret in the logs. | In place: an internal error is a bare `500`, and a run that stops on an unexpected error shows a fixed text (the API's logs keep its detail), and one whose output fails a fixed text naming the output, its cause in the logs only; a failed LLM step (keyword generation, the LinkedIn import) answers a fixed text with its cost, and, when OpenRouter refused the app's key or credit, which of the two, never OpenRouter's words, the model's error logged with each attempt; the access log holds paths, never headers or cookies, and no route takes the password or the session in its path or query. A source's failure reaches the logs, the run's page and its LangSmith trace with the source's own message alone, never the library error under it, which may name the proxy's address, nor under a stop met while the source waited to retry (`without_library_errors` in `graph/nodes.py`). |

## The local install

What runs on a developer's or a visitor's machine: the compose file ([deployment](deployment.md)), or the API and the interface from the checkout to work on the code ([working on the code](api.md#working-on-the-code)).

| Measure | Status |
|---|---|
| The compose file publishes only the interface, on `127.0.0.1:8080` unless `INDIJOBHUNTER_ADDRESS` says otherwise, so no other machine of the network reaches the app; the database and the API publish no port. | In place, tested (`tests/test_compose.py`). |
| From the checkout, the API (`127.0.0.1:8000`) and the interface's dev server (`localhost:5173`) listen on this machine only; the dev server sends `/api/` to the API, so the browser reaches both at one address. | In place. |
| The database container for working on the code is published on `127.0.0.1` only (`-p 127.0.0.1:5432:5432` in the documented command). | In place in the documented steps; a container started without the address would publish it on every interface. |
| The interface asks for the app's password, as on a server: Compose refuses to start without it, and the API without one of 15 characters at least. Locally too, as the interface's nginx answers any host name: without it, a page of any site the user opens could reach the app through a domain that resolves to `127.0.0.1` (DNS rebinding) and spend their model credit. | In place. |
| The visitor's own OpenRouter key, the app's password and the database's password live in `.env` (ignored by git) and are never printed. `./start.sh` generates the two passwords from the system's random source (32 letters and digits), never replacing a value already set and never putting one on a command line another user could read; a `.env` it writes is readable by its owner only, written aside then moved into place. Until a profile exists, at a terminal on a desktop and never over SSH, it opens `.env` in the desktop's text editor for the app's password rather than print it: the editor shows the whole file, the OpenRouter key and the database's password with it, to whoever sees the screen. It checks the OpenRouter key with OpenRouter itself, over HTTPS only and never through a proxy, the key given to curl on its input, never on its command line, and curl reading none of the user's own configuration, which could trace the call to a file. | In place, tested (`tests/test_start_script.py`). |

## Supply chain

| Measure | Status |
|---|---|
| Lockfiles committed (`uv.lock`, `web/package-lock.json`), installs from them (`uv sync --locked`, CI and the commit's checks verifying `uv.lock` against `pyproject.toml` with `uv lock --check`, and `npm ci`). | In place. |
| Automated dependency update pull requests. | In place: Dependabot, monthly, for Python, npm, the Docker images, those of both Dockerfiles and the database's in the compose file, and the workflows' actions (`.github/dependabot.yml`), minor and patch updates grouped per ecosystem; a release is proposed only once it is a week old (`cooldown`, version updates only), by when a hijacked one is usually caught. Every image is pinned by its digest beside its tag, so a rebuild takes only the image a pull request chose, and a tag rebuilt for its security fixes comes as a new digest; a new major of Postgres, which needs a dump and a restore, is taken by hand ([redeploying](deployment.md#redeploying)). A merge into `main` reaches a deployment that follows it at its next deployment ([decision](decisions.md#dependency-updates)). |
| Dependabot's security alerts and security updates, secret scanning with push protection. | In place: the repository's own settings on GitHub, free on a public repository. |
| The checks of every pull request in CI (`.github/workflows/ci.yml`), with a read-only token, the actions pinned by commit, uv at the API image's version rather than its latest release (`tests/test_compose.py` keeps them equal), and no credential kept by the checkout. | In place. |
| The site's workflow (`.github/workflows/pages.yml`) runs only at a push to `main` or by hand, never for a pull request: its build reads the repository with the same read-only token and actions pinned by commit, and only its deploy job may publish to Pages. | In place. |
| A pull request from a fork runs CI on the `pull_request` event, with the read-only token above and no secret, and a first-time contributor's run waits for the maintainer's approval. | In place: `.github/workflows/ci.yml`, and the repository's Actions settings (`first_time_contributors`). |
| An outside contribution (an issue, a pull request from a fork, their comments) is untrusted text an agent never follows ([agents](agents.md#a-pull-request-reviewed-in-a-fresh-context)). | In place: the agents' rules. |

## Data

| Measure | Status |
|---|---|
| The repository holds only synthetic data: no real offer, company or person. | In place. |
| Schema changes only through numbered migrations, each applied by the API at its start in one transaction, so a failed one leaves the database as it was, and tested on a throwaway Postgres (`pytest -m database`). | In place ([database](database.md#the-migrations)). |
| Deleting offers (`DELETE /stored-offers`) deletes the offers of the tabs the user ticks with what memory knows of them, in one transaction, behind the session and the same-origin check of every write, after a confirmation in the interface; refused while a run goes, in any process of the API (the runs' advisory lock). | In place, tested (`tests/test_offer_deletion_database.py`). |
| Starting again from zero (`DELETE /data`) deletes every datum of the user's the database holds but the interface's language and the time zone, in one transaction (LangSmith's traces and a server's dumps keep theirs until they expire), behind the session and the same-origin check of every write, after a confirmation in the interface; refused while a run goes. Nothing secret is in the database, so the app's password and keys stay in the environment. `./start.sh` deletes the local volume only after `reset` typed in full at a terminal. | In place, tested (`tests/test_api.py`, `tests/test_data_reset_database.py`, `tests/test_start_script.py`). |
| Offers are deleted 30 days after their publication unless the user applied to them (`api/offer_retention.py`). A run's checkpoints, which hold its offer texts and the summary of its user's triage, go when it ends, and the API deletes at start those of any run it does not take up. | In place. |
| Backups. | None in the app: a lost database means new runs, and the profile and the triage lost. A server's crontab runs `scripts/backup-database.sh` as root: a daily dump kept two weeks, its folder and files readable by root only, a dump cut short never kept ([backups](deployment.md#backups), [decision](decisions.md#postgres-alone-its-schema-applied-by-the-api)). The dumps stay on the server's disk, lost with it. |

## Accepted limits

- **A session lasts its 30 days.** A session is valid 30 days from its sign-in, whatever the activity, with no idle timeout, and signing out removes the browser's cookie but not a copy of it: a stolen cookie stays valid until its end. Changing the app's password is how every session ends at once. Kept as is: nothing about sessions is stored ([above](#authentication-and-access)), which one user makes enough. `Clear-Site-Data` at sign-out is left out too: its `cookies` directive clears the whole registered domain, so behind a domain shared with other apps it would sign the user out of them as well.
- **The proxies trusted for the browser's address.** The interface's nginx takes the browser's address from `X-Forwarded-For` only when the peer is on a private network: the server's reverse proxy, or Docker's own bridge. Behind a Docker port that rewrites the source address (Docker Desktop, rootless Docker, Docker's userland proxy) with no proxy in front, every client arrives from a private address, so a client could name any address in that header and get past the limits of one address: a client on the network where the port is published, and on a laptop a page of any site the user opens, which reaches the app through DNS rebinding ([the local install](#the-local-install)) and may set that header; the API started from the checkout trusts it from `127.0.0.1` the same way (uvicorn's default). Kept as is: the sign-ins of every address together stay at 20 a minute, and the app's password, 15 characters at least and random as the docs ask, keeps guessing out of reach at that pace; an app published that way without a proxy also lacks HTTPS ([on a server](deployment.md#on-a-server)). The price of that bound, on a server too: whoever holds four IPv4 addresses, or one IPv6 /48 (each /64 counted apart), can keep every new sign-in refused for as long as they keep guessing, the user's own included; the sessions already open go on, and an attempt refused counts for no address, so the user signs in as soon as the guessing stops.

## Reporting a problem

Report a vulnerability through GitHub's private vulnerability reporting rather than a public issue ([SECURITY.md](../SECURITY.md)).
