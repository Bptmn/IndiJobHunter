# Deployment

How to run the whole app, the web interface, the API and its Postgres database, on a laptop or on a server of your own: one Docker Compose file, [`docker-compose.yml`](../docker-compose.yml) at the repository's root, built from the code. The file and the commands are the same everywhere; on a server, a reverse proxy with HTTPS sends the domain to it. This page is written so that someone can set up theirs, in the order they would do it. The API starts the daily run and sends the morning report itself ([API](api.md#background-tasks)); only a server's daily backup runs from its crontab ([backups](#backups)). Security measures are in [security](security.md). To work on the code, the API and the interface run from the checkout instead ([working on the code](api.md#working-on-the-code)).

## What you need

- **Docker with Compose 2.24 or later**: Docker Desktop or Colima on a laptop, Docker Engine on a Linux server.
- **Git and a clone of this repository**, or of a fork when you change the code ([below](#making-it-yours)).
- **An [OpenRouter](https://openrouter.ai) key**, which pays for the models.
- **On a server**: a domain pointing at it, and a reverse proxy that serves it with HTTPS ([Dokploy](https://dokploy.com)'s, Caddy, nginx...). A residential proxy is advised there too, as some sites refuse a data centre's address ([`HTTP_PROXY`](#the-variables)); on a laptop, whose home address the sites serve, none is needed.
- Optional: [Resend](https://resend.com) (the morning report), [LangSmith](https://smith.langchain.com) (traces) and a session of your LinkedIn account (the signed-in search).

## What it runs

```text
browser ──▶ web   (web/Dockerfile: nginx, the built interface, security headers; the one published port)
             │
             └── /api/ ──▶ api   (Dockerfile: indijobhunter api, on the compose network only)
                   applies the schema's migrations at start, checks the session's cookie,
                   validates with Pydantic, starts and takes up runs, the daily run, morning report
                     ├──────▶ db   (postgres:17-alpine, the volume `database`, no published port):
                     │         parameters, settings, offers, tracking statuses, runs, LangGraph memory
                     └──HTTPS──▶ the sources, OpenRouter, LangSmith, Resend
```

| Service | What it is | Starts |
|---|---|---|
| `db` | The image `postgres:17-alpine`, its data in the volume `database`. It publishes no port: only the API reaches it, on the compose network. Its health check asks `pg_isready` over TCP, as the image's first, temporary server answers on its socket only. | First. |
| `api` | Built from [`Dockerfile`](../Dockerfile): `indijobhunter api` on port 8000, as an unprivileged user (uid 10001), with no settings file: its settings are in the database, set in the interface ([below](#making-it-yours)). It answers on the compose network to the alias `indijobhunter-api`, the name the interface's nginx sends `/api/` to ([below](#the-interfaces-nginx)), and publishes no port. Healthy once it answers a request, a refusal included: it listens only after its migrations. The check calls it directly, never through `HTTP_PROXY`, whose refusal would pass for the API's answer. Docker leaves it 120 seconds to stop (`stop_grace_period`), so a run going pauses first ([redeploying](#redeploying)). | Once `db` is healthy. |
| `web` | Built from [`web/`](../web/Dockerfile): nginx serving the built interface and the API behind it, under `/api/`. Its port 8080 is the only one published, at `INDIJOBHUNTER_ADDRESS`, `127.0.0.1:8080` by default: this machine only. | Once `api` is healthy. |

Each service restarts with Docker, after a crash or a reboot of the machine, unless stopped by hand (`restart: unless-stopped`), as `./stop.sh` does. The compose project is named `indijobhunter`.

## The variables

`.env` at the repository's root, which `./start.sh` creates from [`.env.example`](../.env.example) ([first start](#first-start)), holds the values: Compose reads it for the `${...}` of the compose file (the two passwords and the address) and passes it whole to the API (`env_file`) for the optional keys. The secrets live there only (on a server, in the deployment tool's environment), never in the repository or an image.

| Variable | Value |
|---|---|
| `INDIJOBHUNTER_DATABASE_PASSWORD` | Required: Compose refuses to start without it; `./start.sh` generates one when it is empty. The password of the app's own database login, set when the volume is first created ([first start](#first-start)). Random, any characters (`openssl rand -base64 24` when set by hand): the API reads it apart from its database URL (`PGPASSWORD`). Changing it later: [below](#stopping-and-changing-a-password). |
| `INDIJOBHUNTER_APP_PASSWORD` | Required: Compose refuses to start without it; `./start.sh` generates one when it is empty. The app's password, 15 characters at least and random (`openssl rand -base64 18` when set by hand): the only way into the interface, which the browser can remember. Changing it signs every browser out ([security](security.md#authentication-and-access)). |
| `INDIJOBHUNTER_ADDRESS` | Optional: where the interface listens, `127.0.0.1:8080` when unset. Keep `127.0.0.1` on a server, behind the reverse proxy; change the port when 8080 is taken. |
| `COMPOSE_PROJECT_NAME` | Optional: the Compose project's name, `indijobhunter` when unset, which names the database's volume. Set it, before the first start, for a second copy of the app on the same machine ([where the data lives](#where-the-data-lives)). |
| `OPENROUTER_API_KEY` | The models' key. Left empty, the API makes no paid call: a run, a keyword generation, a LinkedIn import, an application draft or a CV is refused, naming the missing key. |
| `RESEND_API_KEY`, `INDIJOBHUNTER_REPORT_SENDER`, `INDIJOBHUNTER_REPORT_RECIPIENT` | Optional, all three or none: the key of [Resend](https://resend.com), which sends the morning report ([API](api.md#the-morning-report)), its sender (`IndiJobHunter <health@example.com>`, at a domain verified in Resend) and its recipient (your address). |
| `INDIJOBHUNTER_LANGSMITH_PROJECT_URL` | Optional, the address of the LangSmith project the traces go to, `https://eu.smith.langchain.com/o/<organization id>/projects/p/<project id>` (the browser's address on the project's Tracing page; the `/a/<name>` part may stay): each offer then links to its LLM calls from its detail. |
| `LINKEDIN_LI_AT`, `LINKEDIN_JSESSIONID` | Optional, both or none: a LinkedIn session for the signed-in search of the API's runs ([giving LinkedIn a session](sources.md#giving-linkedin-a-session)). |
| `HTTP_PROXY` | Optional: a proxy of yours, `socks5://user:pass@host:port` or `http://user:pass@host:port`, through which a request a site blocks is retried at once, and one it refuses for now (HTTP 429, a site's own status, a sign-in wall) at its third refusal in a row, on a new proxy session when the site refuses the proxy's address too ([the rule](sources.md#the-contract)). On a server, LinkedIn rate-limits its guest pages, which then go through it, and a site behind Cloudflare may check the data centre's address, as Upwork does for its pages, and at times for its search and its visitor token's address too ([measured](sources.md#the-visitor-token-measured)): a residential proxy that rotates its address (no sticky session), as [Upwork](sources.md#upwork) explains. Set it alone, never `HTTPS_PROXY` nor `ALL_PROXY`: LangSmith's client takes the environment's proxy for HTTPS, so every trace would go through yours too (the model calls ignore it). |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` (or `LANGSMITH_AGENT_ID` and `LANGSMITH_AGENT_ENVIRONMENT`), `LANGSMITH_ENDPOINT` | Optional, the traces: a LangSmith project or agent, set as [models and costs](models-and-costs.md#observability) explains. |
| `INDIJOBHUNTER_DEMO` | Optional, `true` or `false` (the default): a demo of the app, open to anyone without signing in, on synthetic data written again every hour ([a demo instance](#a-demo-instance)). The API then refuses to start while a key or session of this table is set. |

Compose gives the API its database URL itself, `postgresql://indijobhunter@db:5432/indijobhunter`, with the password apart (`PGPASSWORD`, [database](database.md#access)), over any `INDIJOBHUNTER_DATABASE_URL` of `.env`, which serves only an API started by hand ([working on the code](api.md#working-on-the-code)).

## First start

1. Clone the repository (or your fork), go into it and check out the latest release ([redeploying](#redeploying)):

   ```bash
   git clone https://github.com/Bptmn/IndiJobHunter.git && cd IndiJobHunter
   git checkout "$(git describe --tags --abbrev=0 --match 'v*')"
   ```

2. Start everything:

   ```bash
   ./start.sh
   ```

   [`start.sh`](../start.sh) checks that Docker runs, with Compose 2.24 or later. It creates `.env` from `.env.example` and generates the two passwords when they are empty (32 random letters and digits), never replacing a value already set, in `.env` or the shell, nor printing one; a `.env` it writes is readable by its owner only. While `OPENROUTER_API_KEY` is not set, it asks for it at a terminal, in bold behind a 👉, typed with the terminal's echo off, and writes it to `.env`; with no terminal, it says to set it there ([the variables](#the-variables)). Without a key the app starts and refuses runs. It then asks OpenRouter whether it takes the key (`GET https://openrouter.ai/api/v1/key`, the key's own details, which cost no credit; the key on curl's input, never on its command line, never through a proxy, and curl reading none of the user's own configuration): a key it refuses (`401`, revoked or mistyped, as the app's own client reads it) is asked for again at a terminal until it takes one or the user keeps it with Enter, and with no terminal, or kept, the app starts with a warning that runs, keyword generation and the LinkedIn import fail at their first AI step; when the key cannot be checked (no curl, no network, a `403` from a firewall on the way), it says so and asks nothing. When the database already holds a profile, it asks, at a terminal only, whether to continue with it (Enter) or start again from zero (`reset` typed in full), which deletes the volume before the start and keeps `.env` ([starting again from zero](database.md#starting-again-from-zero)); with no terminal it continues. It then runs `docker compose up -d --build --wait` ([redeploying](#redeploying)): Compose builds the two images, creates the volume, starts `db`, then `api` once the database answers, then `web` once the API answers, and returns when all three are up; its output, a page of build steps, goes to a temporary log, which the script shows the end of, with its path, only when the start fails, the seconds going by meanwhile at a terminal. Last, it opens the interface's address in the browser, or prints it on a machine with no desktop or over SSH, and ends on where the app's password is, in bold behind a 👉: `INDIJOBHUNTER_APP_PASSWORD` in `.env`, never printed; until the onboarding saved a profile (a first start, or its retry after a failed one), read at a terminal on a desktop, not over SSH, it opens `.env` in the desktop's text editor 5 seconds later (`open -t` on macOS, `xdg-open` on Linux). It stops with what to do when Docker is missing, does not answer (with Docker's own error) or is too old, when Docker's settings still name the credential helper of a Docker Desktop since removed (`"credsStore": "desktop"` in `~/.docker/config.json`, which makes every image download fail), when the app's password is shorter than 15 characters, when the start fails (a port already taken: `INDIJOBHUNTER_ADDRESS`), and when the database's password is empty while the volume already exists, as a new one would not open it ([where the data lives](#where-the-data-lives)): saying that another copy of the app, or an earlier install whose `.env` was deleted, most likely left it, at a terminal it asks first whether to delete that database and start from zero (`reset` typed in full; Enter stops with nothing changed, naming the three ways to keep its data: its password put back in `.env`, a new one set through its container, or `COMPOSE_PROJECT_NAME` for a database of this copy's own), and with no terminal it stops with those ways and the command that deletes it, which names a value for each password, as Compose reads its file, so needs them, even to delete (`INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose down -v`).
3. Sign in with the app's password, `INDIJOBHUNTER_APP_PASSWORD` in `.env`, then build your profile from LinkedIn's PDF, or fill in the same fields by hand; the onboarding's last screen offers the first run.

By hand, as on a server whose deployment tool holds the variables: `(umask 077 && cp .env.example .env)`, a `.env` only its owner reads, set the two passwords and the key, run `BUILDX_NO_DEFAULT_ATTESTATIONS=1 docker compose up -d --build --wait`, then open `http://localhost:8080` (on a server, its domain).

When the volume is first created, the Postgres image runs the compose file's script `create-app-login` (written in the file itself, so no folder of the host has to be shared with Docker), from `/docker-entrypoint-initdb.d`: it creates the login `indijobhunter`, owner of the database `indijobhunter` and not a superuser, with `INDIJOBHUNTER_DATABASE_PASSWORD`, and removes the password of the superuser `postgres`, who then signs in only through the container's own socket ([database](database.md#access)). The API applies the schema at its first start, before it listens ([database](database.md#the-migrations)). The daily run starts off, so nothing paid starts without a click.

That script runs once, on an empty volume. Should the first start fail before it ends (the database's container stopped halfway), the next one finds the volume set up and skips it: the API then keeps failing to sign in to the database. Start again from nothing with `docker compose down -v`, then `./start.sh`.

## Where the data lives

The folder of the clone holds the code and `.env`; the database lives in the volume `<project>_database`, in Docker's own storage (on a Mac or Windows, inside the virtual machine Docker Desktop or Colima runs). The project being the compose file's ([what it runs](#what-it-runs)), every copy of the app on a machine shares `indijobhunter_database`, whichever folder it starts from ([why](decisions.md#two-images-and-postgres-in-one-compose-file)).

- **Deleting the folder, or cloning it again, keeps the data**: the next start, from any folder, finds the same database, with the password of its first start. Keep `.env` with it. `./start.sh` stops when the database exists while `.env` has no password for it ([first start](#first-start)); with another password, the API cannot sign in and the start fails.
- **A lost `.env` loses no data**: the database's superuser signs in through the container's own socket without a password ([database](database.md#access)), so the app's login can be given a new one. With no run going, start the database alone and set it, each password Compose reads given a placeholder (`-`):

  ```bash
  INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose up -d --wait db
  INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose exec db psql -U postgres -c '\password indijobhunter'
  ```

  then put it in `.env` as `INDIJOBHUNTER_DATABASE_PASSWORD` (a `.env` copied from `.env.example` where there is none) and run `./start.sh`.
- **A second copy on the same machine**, a test beside an install, needs a project of its own: `COMPOSE_PROJECT_NAME=<a name>` in its `.env` before its first start ([the variables](#the-variables)) gives it its own volume, containers and network, and another port in `INDIJOBHUNTER_ADDRESS` if both run at once. Deleting a copy's data is never deleting its folder ([stopping](#stopping-and-changing-a-password)).
- **Every Compose command reads the whole file**, `down` included, and the file requires the database's password: from a folder whose `.env` lacks it, give each password a placeholder, as above (`INDIJOBHUNTER_DATABASE_PASSWORD=- INDIJOBHUNTER_APP_PASSWORD=- docker compose down -v`).

## Redeploying

An update is a redeployment, the same on a laptop and on a server. Take a backup of the database first ([backups](#backups)): the migrations a new version brings are not undone, an older version that lacks one of them refuses the database, and going back to an older version is not supported in any case.

```bash
git fetch --tags
git checkout "$(git describe --tags --abbrev=0 --match 'v*' origin/main)"
./start.sh
```

The releases are the tags `v<major>.<minor>.<patch>` of `main`, each with notes on GitHub that say what it changes, in an install's data first: a migration, memory emptied, a step to take ([decision](decisions.md#what-an-update-does-to-an-installs-data)). The commands above check out the latest one; an update goes from release to release, while `main` is where the next one is built.

`./start.sh` runs `BUILDX_NO_DEFAULT_ATTESTATIONS=1 docker compose up -d --build --wait`, the command to run by hand where the script is not used. Compose rebuilds the images and recreates the containers whose image or settings changed. The API's image is built from its `Dockerfile` and what [`.dockerignore`](../.dockerignore) lets through (`src/`, `pyproject.toml`, `uv.lock`, `LICENSE`; not the README, which the package does not carry, so a change to it never recreates the API): a push that changes none of them, nor the API's service in the compose file, leaves the API running, as long as the rebuilt image keeps its id. `BUILDX_NO_DEFAULT_ATTESTATIONS=1` sees to that: without it, Docker 29 with the containerd image store adds a new attestation to each build, every image counts as changed and the API is recreated at every rebuild, which only pauses a run going (below; seen on a Mac, 2026-11-24). Set in the shell, not in `.env`: Compose reads it from its own environment. Dokploy starts Compose in an emptied environment, where it cannot be set; on a Dokploy server, a redeployment at an unchanged commit still kept every container (2026-11-24), and a redeployment after a push that changed only the interface recreated only the interface's container, the API and the database running on (2026-11-25). The volume stays, and the API applies the migrations a new version brings at its start, before it listens ([database](database.md#the-migrations)).

Every image is pinned by its digest beside its tag: the base images of both Dockerfiles and the database's in the compose file. A rebuild then takes exactly those images, never whatever a machine happens to hold or pull (Compose pulls an image only when it lacks it, so a tag alone kept the first copy pulled for good), and they change only through Dependabot's monthly pull requests, which propose a tag's new digest when it is rebuilt (a base image's security fixes, a Python, Node, nginx or Postgres patch release; [security](security.md#supply-chain)). Merging one rebuilds the image it touches, or recreates the database, which a run going needs for its whole length: such an update is taken with no run going. A new major of Postgres is taken by hand ([backups](#backups)).

A redeployment of the API pauses a run in progress at its next step or branch, a source reading its site at its next request or wait, keeping its checkpoints, and the new API takes it up where it was ([restarts](api.md#restarts)): Docker sends the API SIGTERM, the API waits up to a minute for its runs to pause, and the stop grace period of 120 seconds leaves it that minute. Compose stops the old container before it starts the new one, so two APIs never run at once: each would take up the runs and start the daily run. An API killed before its runs paused loses nothing either: the run is taken up from the last step it finished.

The settings are in the database, so changing them needs no redeployment: a change saved in the interface applies from the next run. A redeployment brings the defaults of the new code, which reach every setting the user did not change ([parameters](parameters.md#defaults-and-overrides)).

## Stopping, and changing a password

- **Stopping**: [`stop.sh`](../stop.sh) stops the three services and keeps everything, the volume included, then says that the app stays stopped, even after the machine restarts, and no daily run takes place, until `./start.sh`. A run going pauses at the stop and the next start takes it up ([restarts](api.md#restarts)): the script says so, and that stopping can take up to the stop grace period, two minutes. It deletes nothing, and stops nothing when the app is not running or Docker is not installed. When Docker does not answer, it stops with Docker's error and says the app is not stopped: a stopped Docker starts it again when it starts, and a refused one (a user outside the `docker` group) may be running it. It gives Compose a placeholder for each password, which every Compose command needs to read the file. By hand: `docker compose stop`; `docker compose start`, or `./start.sh`, starts them again. `docker compose down` also removes the containers and their network, and keeps the volume.
- **Deleting the data**: the Settings page's "Delete offers" deletes the offers of the tabs chosen with what the runs remembered of them, the profile, settings and history kept ([database](database.md#deleting-offers)); its "Start again from zero" deletes everything of the user's, on a laptop or a server, `.env` and the database's logins kept ([database](database.md#starting-again-from-zero)); locally, `reset` at `./start.sh`'s question, or `docker compose down -v`, deletes the volume, so the profile, the settings, the offers with their decisions, the runs and memory: the next start begins from nothing, the database's logins created again, and the onboarding asks again how far back the first run reads.
- **The app's password**: change it in `.env`, then run `docker compose up -d --wait`: the API is recreated with it, and every browser is signed out.
- **The database's password**: the script `create-app-login` runs only when the volume is created, so a new `INDIJOBHUNTER_DATABASE_PASSWORD` must be given to the database too. With no run going, run `docker compose exec db psql -U postgres -c '\password indijobhunter'`, which asks for the new password, then put it in `.env` and run `docker compose up -d --wait`, which recreates the database and the API with it.

## Backups

None is built in: the data lives in the volume `database`, and a lost volume means new runs, with the profile and the triage lost ([decision](decisions.md#postgres-alone-its-schema-applied-by-the-api)). A backup is a dump of the database by the app's own login, taken while the app runs (Postgres dumps a consistent snapshot):

```bash
docker compose exec -T db pg_dump -U indijobhunter indijobhunter > backup.sql
```

`-T` gives the command no terminal, so the dump reaches the file unchanged. It holds everything the app keeps: the profile and its keywords, the settings, the offers with their decisions, the runs, memory, and the checkpoints of a run going.

On a server, [`scripts/backup-database.sh`](../scripts/backup-database.sh) takes one every day from root's crontab: a compressed dump named after the project, the date and the time, in `/var/backups/<project>` (another folder as its second argument), the folder and its dumps readable by root only, those of more than two weeks deleted. It finds the database's container by its Compose labels, so it runs from anywhere on the machine. Install a copy out of the repository's folder, which a redeployment may replace (Dokploy's does), and again whenever the script changes:

```bash
sudo install -m 755 scripts/backup-database.sh /usr/local/bin/indijobhunter-backup
sudo crontab -e
```

The script is in the repository's folder (with Dokploy, `/etc/dokploy/compose/<App Name>/code`). In the crontab, this line takes one every day at 03:30, its output in a log:

```
30 3 * * * /usr/local/bin/indijobhunter-backup indijobhunter >>/var/log/indijobhunter-backup.log 2>&1
```

Its argument is the Compose project's name: `indijobhunter` with the compose file's own, the application's App Name with Dokploy (`docker ps` shows the database's container as `<name>-db-1`); an application created anew gets a new one, and its line must follow. The dumps stay on the server's disk and go with it: copy one elsewhere now and then (`scp`), or send them to an object store.

To restore one, into a database created anew for it (this deletes the data in place):

```bash
docker compose down -v
docker compose up -d --wait db
docker compose exec -T db psql -X -U indijobhunter -d indijobhunter -v ON_ERROR_STOP=1 --single-transaction < backup.sql
docker compose up -d --wait
```

A dump of the script is compressed: `gunzip -c <dump>.sql.gz |` in front of the third command, in place of `< backup.sql`. Run them from the folder of the compose file and its `.env`; under a project name of its own, give it to each command, `docker compose -p <name> ...` (with Dokploy, its App Name, from `/etc/dokploy/compose/<App Name>/code`), or they act on another project, an empty one.

The new volume gets the app's login with the password of `.env`; the dump brings back the schema with the record of its migrations, so the API applies at its start only the migrations that came after it.

A new major version of Postgres (a tag from 17 to 18) cannot open the data of the last one, so Dependabot never proposes it: with no run going, take a dump, change the image's tag and digest in `docker-compose.yml` (from 18, the image keeps its data under `/var/lib/postgresql/<major>/docker` and the volume mounts on `/var/lib/postgresql`, not on `.../data`), then restore the dump as above: `docker compose down -v` deletes the old volume, and the next start creates one in the new layout. Keep a copy of the dump elsewhere first: it is the only way back.

## Logs

`docker compose logs -f api` follows the API, `docker compose logs web` shows the interface's access log, and `docker compose ps` shows each service's state and health. On a server run through a deployment tool, its logs tab shows the same. The database's shell is in [database](database.md#access).

With the three Resend variables set, the API also emails you once a day that it is up and the database answers, so no email means the API is down ([API](api.md#the-morning-report)).

### Following a run in the logs

The API's logs follow a run while it goes, one line per event, each starting with `run <run id>:` (the step names are the graph's nodes, [run graph](run-graph.md)):

```text
run 0190c3d4-…: started
run 0190c3d4-…: collect_offers started
run 0190c3d4-…: codeur collected 23 items
run 0190c3d4-…: collect_offers 1/5 done
run 0190c3d4-…: collect_offers finished in 5 min 40 s: raw_items 1154
run 0190c3d4-…: analyse_offer started
run 0190c3d4-…: analyse_offer 45/450 done
run 0190c3d4-…: analyse_offer finished in 9 min 12 s: relevant 120, to_qualify 120, results 450
run 0190c3d4-…: completed in 30 min 28 s: 1154 items (linkedin 407, …), 980 already seen, 72 merged, 12 qualified, 90 excluded, $0.23
```

A step that fans out (one branch per source or per offer) writes its first branch, then each tenth; the steps of each offer's way show as `analyse_offer`, which ends with what they passed on; a source that fails writes a warning with the reason. A redeployment during a run writes `paused for a restart after 12 min 3 s, $0.08 spent here; the next start of the API takes it up` in the old container's logs, then `taken up after a restart` and `taken up from its checkpoints` in the new one's. The figures here are an example.

## On a server

The same compose file and commands. Only the interface is published, on the server's own `127.0.0.1` by default, and a reverse proxy serves the domain with HTTPS and sends it to the interface; the database and the API publish no port, so nothing else of the app is reachable from the Internet.

- **With Dokploy**: a Compose application from the repository (or your fork), with the compose path `docker-compose.yml`, on a branch: `main` runs every merge before its release and its notes, so to update from release to release, deploy a branch of your fork that you move to each release (`git push origin "$(git describe --tags --abbrev=0 --match 'v*' origin/main)^{commit}:refs/heads/release"`); the variables of `.env` in its environment; a domain routed to the service `web`, port `8080`, with HTTPS. Dokploy's proxy reaches the interface on Docker's network, not through the port the compose file publishes on the server's `127.0.0.1`: when another application already holds 8080 there, `INDIJOBHUNTER_ADDRESS=127.0.0.1:` lets Docker pick a free one. Dokploy rewrites the compose file before it starts it: it adds the domain's labels to `web` and attaches it to its own network, `dokploy-network`, which other applications share, besides the compose network (unless its Isolated Deployment is on); `db` and `api` stay off it. It reads and writes the file as YAML 1.2, so an octal value, such as the login script's mode, is written `0o555`: `0555` would become the decimal 555. Autodeploy rebuilds when that branch moves, as the update above does, without its variable ([redeploying](#redeploying)), after the backup it asks for.
- **With any reverse proxy** on a machine with Docker: clone and run `./start.sh` as on a laptop (with no desktop, it says to edit `.env` and prints the address), then have the proxy serve the domain and send every request to `127.0.0.1:8080`, with the headers `X-Forwarded-For` and `X-Forwarded-Proto` (Caddy sets both and gets the certificate itself: `app.example.com { reverse_proxy 127.0.0.1:8080 }`). An update is the one above ([redeploying](#redeploying)), run on the server.

**HTTPS** is the proxy's: the interface and the API share one address, so one certificate serves both. The proxy says the browser came over HTTPS with `X-Forwarded-Proto: https`, which nginx passes on to the API, and the session's cookie is then marked Secure; over plain HTTP, on a laptop's `localhost`, it is not, so signing in works there. Never publish port 8080 to the Internet without HTTPS in front: the password would cross in clear. The interface's nginx takes the browser's address from `X-Forwarded-For` only when the proxy is on a private network, as a proxy on the same machine or in a Docker network is ([the limit of that rule](security.md#accepted-limits)).

**The server itself**: SSH with a key only (`PasswordAuthentication no`, root `prohibit-password`), and a firewall that lets in only SSH, 80 and 443 (`ufw` on Ubuntu, 443 in UDP too for HTTP/3). A port Docker publishes on every address is not closed by `ufw`: over IPv4 it reaches its container through the `FORWARD` chain, before `ufw`'s rules, which is one reason the compose file publishes the interface on `127.0.0.1`; another application's port published that way is closed in Docker's `DOCKER-USER` chain, which Docker never rewrites, by the port asked for before Docker's translation (`-m conntrack --ctorigdstport`), from the Internet's interface only ([Docker and firewalls](https://docs.docker.com/engine/network/packet-filtering-firewalls/)). Over IPv6, without IPv6 on Docker's networks, a published port goes through `docker-proxy`, a process of the host, so `ufw`'s rules apply. A single-node Docker Swarm (Dokploy's) needs none of its own ports open (2377, 7946, 4789). Security updates install themselves with Ubuntu's `unattended-upgrades`, and a new kernel or C library takes a reboot, which it can make itself at a quiet hour (`Unattended-Upgrade::Automatic-Reboot "true"` and `Unattended-Upgrade::Automatic-Reboot-Time`, in a file of `/etc/apt/apt.conf.d/`): after the nightly backup and before the daily run, as the containers come back with Docker and a run going is paused and taken up ([restarts](api.md#restarts)).

## A demo instance

A copy of the app anyone can open, to see it at work before installing it: `INDIJOBHUNTER_DEMO=true` in the API's environment ([`api/demo.py`](../src/indijobhunter/api/demo.py), [decision](decisions.md#a-demo-instance-on-synthetic-data-following-main)).

- **Open to anyone.** Every route answers without a session ([API](api.md#session)), so a visitor lands on the inbox. The interface shows a banner above every page, saying the data is invented and linking to the repository, and no "Sign out"; a button the demo does not offer (a run, keyword generation, the LinkedIn import, an application draft or a CV, deleting offers, starting again, the daily run) and an offer's links open a window that says why instead ([interface](interface.md#screens)), and the API refuses them too where a direct call would do harm (`403`): deleting offers and starting again, which would empty the demo for every visitor until its reset, keeping an onboarding step (`PUT /onboarding`), which would hold every visitor on its steps, and switching the daily run on, which a demo has no model key to run. The app's password is still required to start, and unused; `/api/profile` answers `200` there, not the `401` of an instance with a password.
- **Synthetic data, written again every hour.** At its start, then every hour, the API replaces whatever its database holds with the demo's data ([the demo's reset](api.md#the-demos-reset)). The data, in [`api/demo_data.py`](../src/indijobhunter/api/demo_data.py): the example profile and keywords, three completed runs over the last three days, each of its own length, cost and time of day, and the offers they qualified, with invented companies, links to `example.com` and some already triaged, the one applied to with the draft of its application and its tailored CV, and a Free-Work offer marked interested with a draft answering its site's questions; among those left to review, offers in English come first, for a visitor from anywhere, and others in French show that the app reads offers in several languages. Its dates count back from the moment it is written, so the inbox always looks like a morning's.
- **No key.** The API refuses to start while `OPENROUTER_API_KEY`, `LINKEDIN_LI_AT`, `LINKEDIN_JSESSIONID`, `HTTP_PROXY`, `RESEND_API_KEY` or `LANGSMITH_API_KEY` is set (`SECRETS_A_DEMO_REFUSES`): whatever they give would serve every visitor. Runs, keyword generation, the LinkedIn import, application drafts and CVs are refused, as without the models' key, so nothing a visitor does costs anything or leaves the server.
- **A database of its own.** A demo refuses to start on a database that holds a profile, runs or offers it did not write (each reset first writes its mark), so an install switched to a demo by mistake keeps its data.
- **Shared.** Visitors see one another's changes (an offer dismissed, a profile rewritten) until the next reset: a demo holds nothing of anyone's, and it is whole again within the hour.
- **Deploying one.** A second copy of the compose file with a project of its own, so its database is apart ([where the data lives](#where-the-data-lives)): the two passwords (any random values), `INDIJOBHUNTER_DEMO=true`, and none of the keys. It may follow `main` rather than a release, as no one's data lives in it. With Dokploy: a second Compose application on the branch `main` with autodeploy, a domain of its own routed to `web` on port `8080`, and `INDIJOBHUNTER_ADDRESS=127.0.0.1:` when another application holds 8080 ([on a server](#on-a-server)). Each merge then reaches the demo within minutes, and one that changes the API writes its data again at the new API's start. Nothing to back up.

## The interface's nginx

The interface's image takes no build argument: the build names no address, and its Content-Security-Policy lets the page connect to its own origin only. Its nginx ([`web/nginx/default.conf`](../web/nginx/default.conf)) serves the built files with the security headers of [`web/nginx/security-headers.inc`](../web/nginx/security-headers.inc) (Content-Security-Policy, HSTS, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`, [security](security.md#web-and-transport)) and sends `/api/` to the API, with the path and query as the browser encoded them, without `/api`. It sets `X-Forwarded-For` to the browser's address and `X-Forwarded-Proto` to the browser's scheme, waits up to 300 seconds for an answer (a run's start and the LinkedIn import wait for a model) and takes bodies of 4 MB at most.

It reaches the API at `http://indijobhunter-api:8000`, looking the name up at each request through Docker's name server, so it starts without the API and follows it when it is recreated with another address. The name is an alias of the app's own, set on the API in the compose file: on a network other applications share, a plain `api` could be one of theirs and receive the passwords and cookies. The API's image trusts the forwarded address and scheme (`FORWARDED_ALLOW_IPS`), which the limits per address and the cookie's Secure flag need: it is reached only through this nginx, on the compose network.

## What to check

After a first start or an update:

- `docker compose ps` shows the three services running, `db` and `api` healthy.
- `curl -i http://localhost:8080/api/profile` (on a server, `https://<domain>/api/profile`) answers `401`: the API's healthy answer without a session.
- After a sign-in on a server, the browser's developer tools show the `indijobhunter_session` cookie marked Secure.
- On a server, `http://<its public address>:8080` answers nothing: the app is reached only through the proxy.
- With Dokploy, at the first deployments: that `/api/profile` answers `401` through the domain (the interface reaches the API across the networks Dokploy gives it, [above](#on-a-server)), that a push changing only the interface does not restart the API, which would pause a run for nothing ([seen](#redeploying)), and that the daily backup runs (`sudo ls -lt /var/backups/<App Name>` shows the day's dump first; the log says why one is missing).

On every pull request, CI's `images` job runs `scripts/check-images.sh`, which makes these checks on a throwaway copy of the whole app ([in CI](codebase.md#in-ci)); run it locally before pushing a change to the images or the compose file.

## Making it yours

- **The settings**, on the interface's Sources and Settings pages (the lowest score shown in the inbox itself), kept in the database: nothing to edit in the repository and no rebuild. An instance starts on the defaults of the code ([parameters](parameters.md#the-settings)): every source on, the daily run off. On a server, a source whose site refuses the data centre's address fails ([the proxy fallback](sources.md#the-contract)): set `HTTP_PROXY` in `.env` and run `docker compose up -d --wait` so the API reads it, or switch that source off on the Sources page. That page sets the sources and their options; the Settings page, the daily run and the lowest relevance kept, when offers move to the archive, each step's model and its fallback, picked from OpenRouter's list ([models and costs](models-and-costs.md#openrouters-list)), and the time zone. Where the runs' memory and results go is the API's: its database, whatever the settings say.
- **Who gets in.** Whoever knows the app's password, with every right ([limits](api.md#limits)); a new password in `.env` signs every browser out at the API's next start.
