# Database

The API keeps the parameters, the results with the user's decisions, LangGraph's memory and the runs' checkpoints in one Postgres database, which it owns and brings up to date at its start. Only the API reaches it: it is never published to a browser or outside the server ([security](security.md)). The CLI's runs work on files, their memory in RAM.

The API (`indijobhunter api`) reads and writes the profile, its keywords and the settings through `PostgresParameterStore`, and the runs it starts write their results through the `postgres_results` output and keep their memory and checkpoints in the `langgraph` schema, always ([memory](memory.md#storage)). The inbox, the tracking statuses and the history of the runs are read and written through `PostgresInbox`; a run reads the decisions of the last two weeks through `PostgresParameterStore.load_recent_triage` ([the summary of the triage](run-graph.md#the-summary-of-the-triage)). No backup is built in: a dump is one command ([backups](deployment.md#backups)).

The schema lives in [`src/indijobhunter/database/`](../src/indijobhunter/database/): `migrations/` holds its SQL files, `__init__.py` applies them ([below](#the-migrations)).

## Schemas and tables

Nothing of the app is in `public`, which holds only the record of the migrations applied (`schema_migrations`). Two schemas:

| Schema | Table | Holds |
|---|---|---|
| `app` | `profile` | One row (`only_row`, a boolean primary key that can only be true): the `Profile` model as JSON and its search keywords (null until the user saves a list); where its onboarding stands (`onboarding_step`, the step the user is on, null once it ended; a check keeps it to the steps' names) and the AI's last keyword proposal (`keywords_proposal`, the keywords, the title words and what the profile looked for and avoided when they were asked, as JSON; written only while the onboarding goes: null until asked, and again once the onboarding ended), both written by `PostgresParameterStore` ([interface](interface.md#screens)). The app has one user, so no column names one; its memory sits under the constant key `profile` (`PROFILE_KEY` in `config/postgres_parameter_store.py`). |
| | `settings` | One row too (`only_row`): `overrides`, what of the settings differs from the defaults of the code, as JSON (`{}` until the user changes one), read laid over the defaults and written by `PostgresParameterStore` with only what differs ([parameters](parameters.md#the-apis-settings)). |
| | `runs` | One row per run of the API, keyed by its id (the core's UUIDv7), written once its graph starts (`running`) and completed with how it ended: `completed`, `failed` once started or taken up after a restart (a run taken up is recorded even when it fails before its graph starts), `stopped` by the user, or `interrupted` by restarts the API gave up taking it up after; and one per daily run skipped because another run was in progress or its parameters or settings were refused. With its trigger (`scheduled`, `manual`), times, summary (with each step's duration, added by the API once the run completed) or error, for a stopped run what it cost until then (`cost_usd`, which a check allows on a stopped run only; a completed run's cost is in its summary), and how many times a restart took it up (`resumes`). A run of a completed run's failed sources again writes nothing of its own: it rewrites that run's summary with its totals added and its entry in `reruns` ([API](api.md#behaviour)), the row staying `completed` with its start and end. The rows still `running` when the API starts are the runs it takes up ([restarts](api.md#restarts)); a recorded daily run, whatever its state, is what tells the API, after a restart, that the day's run was done. |
| | `offers` | One row per qualified offer, keyed by its `offer_id` (the offers a filter excluded, or whose LLM step failed, are only counted in the run's summary): the latest `QualifiedOffer` as JSON, plus the columns the inbox sorts on (`score`, `published_at`, both required), the first and last run that wrote it (`first_run_id`, `last_run_id`, each referencing `app.runs`), and the user's decision: `tracking_status` (`to_review` until the user decides, `interested`, `applied`, `dismissed`), `tracking_reason` (why a dismissed offer was dismissed, one of a fixed list, or none; a check allows one on a dismissed offer only), `tracking_note` (2,000 characters at most) and when it was last set; `opened_at`, when the user first opened it (null until then: the inbox marks new an offer a run found today that is not opened); and `archived_at`, when the user archived an offer they applied to (a check allows it on an application only; a new status clears it; every other offer is archived some days after its first run, read by the inbox, nothing stored); and the draft of an application to it, which the AI writes on the user's request and the user changes (`application_draft`, 1 to 5,000 characters; `application_draft_gaps`, what the offer asked that the profile did not state, a JSON list; `application_draft_answers`, the draft's answers to the questions of the site's form, a JSON list of `{question, choices, answer}`, empty for an offer whose site asks none and for the drafts kept before migration `0011`; `application_draft_updated_at`), the four set together or not at all (checks), null until asked; and the CV tailored to it, written the same way (`tailored_cv`, its content as JSON, `CvContent`, never its contact nor a PDF; `tailored_cv_updated_at`), the two set together or not at all (a check). A run's upsert never names the `tracking_*` columns, `opened_at`, `archived_at`, the draft's nor the CV's, so a later run never changes a decision, a draft or a CV. The API deletes every day the offers published more than 30 days ago, except those the user applied to. |
| `langgraph` | (created by LangGraph) | The store (memory) and the runs' checkpoints (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`), each created and migrated by LangGraph itself (`PostgresStore.setup()` and `PostgresSaver.setup()`, at each connection) in the schema the migration creates; the API's connections to it set `search_path to langgraph` (`connect_to_langgraph_schema` in `memory_backends.py`). Memory sits under the profile's key, `profile`. While a run goes, it holds an advisory lock on that key, so two processes of the API never run the profile at once; a run taken up after a restart waits for the lock of the process it comes from. An API run's checkpoints are keyed by its id (`thread_id`), hold its state while it goes (offer texts and the summary of the user's triage) and go when it ends ([pausing and resuming](run-graph.md#pausing-and-resuming)). |

The indexes serve the history (newest run first) and each foreign key, and none serves the inbox: its query orders the offers by best score, then newest, but reads every offer kept, its filters applied in code, which keeps the query's order; reading the whole table, the planner scans it and sorts it in memory, which on 500 to 5,000 offers takes a few milliseconds and beats an index on those columns forced on it (`EXPLAIN ANALYZE`, synthetic offers). So the offers have no index on those columns, which each write of an offer would keep up for nothing. JSON columns are validated by their Pydantic model before every write, which stays the single definition of their shape; the schema only checks that each is an object (or a list, for the keywords).

## Access

The API connects with the URL of `INDIJOBHUNTER_DATABASE_URL`, a Postgres URL whose user owns the database: `postgresql://<user>:<password>@<host>:5432/<database>`. As the owner, it creates the schemas, applies the migrations and lets LangGraph create its own tables. That user is a login of the app's own, not a superuser (such as the image's `postgres`): a superuser can run programs on the database's server, which would turn a single injected query into a shell there.

In the compose file ([deployment](deployment.md)), the database is the service `db`, with no published port, and the API gets its URL from Compose, `postgresql://indijobhunter@db:5432/indijobhunter`, and its password apart (`PGPASSWORD`, so it holds any character). When the volume is first created, the compose file's script `create-app-login` creates that login, `indijobhunter`, owner of the database `indijobhunter`, with the password of `.env`, and removes the password of the superuser `postgres`, which then signs in only through the container's own socket, never over the network. A shell on the database, from the repository's folder:

```bash
docker compose exec db psql -U indijobhunter -d indijobhunter   # as the app's login, the owner
docker compose exec db psql -U postgres                         # as the superuser, for what the owner cannot do
```

The compose file's server ends a transaction left idle for 5 minutes (`idle_in_transaction_session_timeout`), so a `psql` session left in one never holds its locks for good, blocking a run's writes, the retention or a migration. The app's own transactions take milliseconds and wait on nothing outside them, and its long connections (a run's memory, checkpoints and lock) are autocommit, so it never cuts them; `idle_session_timeout` stays off, as the run's lock is held by a connection idle for the run's length.

To work on the code, a Postgres container of its own gets the same kind of login by hand ([working on the code](api.md#working-on-the-code)).

There are no roles, grants nor row-level security: the database is never published to a browser or outside the server, and the app has one user, so there is no other client to keep out and no row to keep apart ([decision](decisions.md#postgres-alone-its-schema-applied-by-the-api)). What keeps a stranger out is that nothing outside the server can reach the database's port, and that its password is a secret of the environment like the others. `PostgresParameterStore` and `PostgresInbox` open a connection per call, which is enough for one user and a few calls a minute; a run holds three for its length (memory, its checkpoints, its lock).

## The migrations

The schema is the SQL files of `src/indijobhunter/database/migrations/`, named after their number: `0001_schema.sql` is the whole schema, and each later one changes it or rewrites the data it holds. The series skips `0002`, a migration that only rewrote stored data, removed before the repository was published (`REMOVED_MIGRATIONS` in `database/__init__.py`); no other is ever removed, as an install updates from any older version ([decision](decisions.md#what-an-update-does-to-an-installs-data)).

`apply_migrations` (`database/__init__.py`) runs at the API's start, in `indijobhunter api`, before it listens: it creates `public.schema_migrations` when absent, then applies, in the order of their names, every file not recorded there, each in one transaction with its record, so a migration that fails leaves the database as it was. An advisory lock keeps two processes from applying one at once. The API prints `Applied the migration <name>` for each; when the database cannot be reached or a migration fails, it exits with the error, without listening. A database that records a migration the code does not have (but `0002`) was updated by a newer version: before applying anything, `apply_migrations` raises `DatabaseNewerThanCodeError`, and the API exits, saying to start that version again or to restore the backup taken before the update, as going back to an older version is not supported. A first start creates the schema; a later version's start applies only what it brings.

To change the schema:

1. Add a file named after the next number (`<next number>_<what it does>.sql`): `tests/test_migrations.py` checks, without a database, that the numbers follow one another, so two branches that each add the same one cannot both merge unseen. A migration is never edited once it is on a branch someone deploys: its name is recorded, so an edit would never run there. Nor is a merged one reverted: a deployment that applied it would refuse the code without its file; a new migration fixes it. A statement that cannot run inside a transaction (`create index concurrently`) has no place in one.
2. Give every new foreign key its index, as the schema's test checks, and its checks to every column with a fixed set of values.
3. A migration that rewrites stored data (a renamed setting, memory's records) is tested on rows of the old shape, as the code that wrote them left them, as `0003`'s test does in `tests/test_database_schema.py`.
4. Run `pytest -m database -rs` on a test database ([below](#the-test-database)), with none skipped, and commit the migration with its tests.

## The test database

The tests of the database and of the code that uses it (`pytest -m database`) need one variable, `INDIJOBHUNTER_TEST_DATABASE_URL`: a throwaway Postgres whose user owns the database and whose database name ends with `_test`. They apply the migrations once and empty the tables before each test, so they refuse any other name; without the variable, they are skipped. The user is a login that owns the database without being a superuser, as the app's is ([access](#access)), so a migration that needs more than ownership fails here rather than at a deployment's start. A container is enough, on a port no one else uses:

```bash
docker run -d --name indijobhunter-test-db -e POSTGRES_PASSWORD=test -e POSTGRES_DB=indijobhunter_test \
  -p 127.0.0.1:55440:5432 postgres:17-alpine
docker exec indijobhunter-test-db psql -U postgres \
  -c "create role app_test login password 'test'" \
  -c "alter database indijobhunter_test owner to app_test"
INDIJOBHUNTER_TEST_DATABASE_URL=postgresql://app_test:test@127.0.0.1:55440/indijobhunter_test \
  uv run pytest -m database -rs
docker rm -f -v indijobhunter-test-db   # once done: the container and its volume
```

(The `docker exec` may need a few seconds after the start, while Postgres initialises.)

`tests/test_database_schema.py` checks the schema itself: its constraints, that every foreign key has its index, that a migration applies once, and that a database a newer version updated is refused before anything applies. The others run the parameter store, the results output, the inbox, the runs taken up after a restart, deleting offers, starting again from zero and the API signed in against it ([tests and checks](codebase.md#database-tests)). Several sessions may share the container: each run empties its tables, so two runs at once need two databases.

To run the app on a database of its own: the compose file ([deployment](deployment.md)); to work on the code: [working on the code](api.md#working-on-the-code).

## Starting again from zero

The Settings page's last section deletes everything the app holds about its user, through `DELETE /data` ([API](api.md#user)), and the interface then opens the onboarding. `delete_all_data` (`api/data_reset.py`) empties, in one transaction, `app.profile`, `app.runs`, `app.offers` and every table of the `langgraph` schema but LangGraph's own `*_migrations` records (memory and checkpoints), and keeps of the settings the time zone only. `public.schema_migrations` stays, as the schema does. Nothing the app reads from its environment is in the database, so its password and keys stay. A demo instance refuses it ([deployment](deployment.md#a-demo-instance)). Refused while a run goes, as deleting under a run would leave it writing to rows just deleted; a run asked for in the same instant, its parameters read just before the deletion, may still start right after it, accepted as it takes two clicks within a moment. And when another session holds one of the tables (a `psql` left in a transaction, the night's dump) for more than `LOCK_WAIT`, 5 seconds, nothing is deleted and the user is told to try again, rather than the deletion committing long after the interface gave up.

Locally, `./start.sh` asks the same when the database holds a profile, and `reset` typed at its question deletes the whole volume instead (`docker compose down -v`), which the next start creates again with the same password of `.env` ([first start](deployment.md#first-start)).

## Deleting offers

The Settings page's "Delete offers" deletes the offers of the inbox's tabs the user ticks, through `DELETE /stored-offers` ([API](api.md#inbox-and-history)), and keeps the profile, its keywords, the settings and the history of the runs: the user starts again from a clean inbox, every site reading back the days they then choose ([interface](interface.md#screens)). `delete_offers` (`api/offer_deletion.py`), in one transaction:

- deletes from `app.offers` the offers of those tabs, each offer's tab read as the inbox reads it (`read_offer_tabs` in `reporting/inbox.py`), the lowest score shown hiding none;
- deletes from `langgraph.store` the record of each (prefix `profile.seen_offers`, keyed by its id) and the keys that point to it (`profile.seen_keys`, whose value names it), so a run that reads one again judges it as new rather than as already seen;
- deletes every source's cursor (`profile.source_cursors`): the next run reads back the days it is started with (`lookback_days` of `POST /runs`), every source from scratch, and the offers left stay known, so reading them again costs nothing;
- and, once no offer is left, every item of the profile's memory (prefix `profile.%`): the offers a run excluded, what each source read its window with and the summary of the triage too, as on the first day.

The summary of the triage needs nothing more after a partial deletion: drawn from the decisions of the last two weeks, it is drawn again at the next run when deleted decisions were among them ([the summary](run-graph.md#the-summary-of-the-triage)). `app.runs` stays: the history keeps its costs, and the day's run, still recorded, keeps a restart of the API from starting the daily run again ([the daily run](api.md#the-daily-run)). `GET /stored-offers` counts every offer stored by tab, for the dialog, and says whether any source holds a cursor (`first_run` when none does), which the inbox reads to offer a fresh start.

No run may go meanwhile, as it would write memory and offers just deleted. The route runs the deletion under the run manager's lock (`RunManager.delete_while_idle`), so no run of the process starts, and the transaction first takes the runs' advisory lock (`pg_try_advisory_xact_lock` on `run_lock_name`, `memory_backends.py`), which a run of another process (one taken up after a restart) holds while it goes: held, nothing is deleted and the API answers `409`. A table another session holds for more than `LOCK_WAIT` leaves everything as it was, as when starting again from zero. To see by hand whether a run holds its lock, as the database's owner ([above](#access)):

```sql
select count(*) from pg_locks
where locktype = 'advisory' and database = (select oid from pg_database where datname = current_database());   -- 0: no run goes
```

A run's checkpoints need no statement: they go when it ends, and the API deletes at start those of any run it does not take up.
