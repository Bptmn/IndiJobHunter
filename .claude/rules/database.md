---
paths:
  - "src/indijobhunter/database/**"
  - "tests/test_database_schema.py"
  - "tests/test_migrations.py"
  - "tests/test_*_database.py"
  - "tests/test_postgres_*.py"
  - "docs/database.md"
  - "src/indijobhunter/**/postgres_*.py"
  - "src/indijobhunter/memory_backends.py"
  - "src/indijobhunter/reporting/**"
  - "src/indijobhunter/api/{data_reset,offer_retention,run_manager,run_recovery,health_report}.py"
  - "src/indijobhunter/runner.py"
---

# The database

- The schema changes only through a new migration in `src/indijobhunter/database/migrations/`,
  named after the next number (`<next number>_<what it does>.sql`); never edit nor remove one that
  is on a branch someone deploys, as the API records each by name and never runs it again, and an
  install updates from any older version, running the files it has not recorded
  (`docs/decisions.md`, "What an update does to an install's data"). A merged migration is fixed
  by a new one, never reverted: a deployment that applied it refuses a code without its file. Ask
  before merging a migration into `main`: every deployment's API applies it at its next start.
- A change to the shape of stored data comes with its migration (`AGENTS.md`, "Conventions"); a
  migration that rewrites stored data is tested on rows of the old shape, as the code that wrote
  them left them, as `0003`'s test does (`tests/test_database_schema.py`). Memory may be emptied
  instead when rewriting it costs too much, and the release's notes say so.
- Each migration runs in one transaction: nothing that cannot (`create index concurrently`).
  Every foreign key gets its index and every column with a fixed set of values its check.
- After a change: `uv run pytest -m database -rs` on a throwaway database
  (`INDIJOBHUNTER_TEST_DATABASE_URL`, `docs/database.md`), with none skipped; remove its container
  with `docker rm -f -v <name>`, never a global prune.
- The database is never exposed: only the API reaches it, as its owner, and no deployment
  publishes its port beyond the server (locally, `127.0.0.1` only). With one user and no other
  client, it has no roles, grants nor row-level security, and no table holds an account: the
  profile and the settings are one row each.
- Test data is synthetic.
