-- The app's schema on plain Postgres (docs/database.md). The app has one user, so no table holds
-- an account: the profile and the settings are one row each. The API connects as the
-- database's owner and applies this file at its start (src/indijobhunter/database/).

create schema app;
-- LangGraph's store (the runs' memory) and checkpoints: their own setup creates their tables at
-- the API's start (src/indijobhunter/memory_backends.py).
create schema langgraph;

-- Parameters ------------------------------------------------------------------------------------

-- The profile, validated by its Pydantic model before every write, and its search keywords (null
-- until the user saves a list).
create table app.profile (
  only_row boolean primary key default true check (only_row),
  profile jsonb not null check (jsonb_typeof(profile) = 'object'),
  search_keywords jsonb check (search_keywords is null or jsonb_typeof(search_keywords) = 'array')
);

-- The settings, only what the user changed over the defaults of the code (config/settings.py),
-- validated by their Pydantic model before every write.
create table app.settings (
  only_row boolean primary key default true check (only_row),
  overrides jsonb not null default '{}' check (jsonb_typeof(overrides) = 'object')
);

-- Results ---------------------------------------------------------------------------------------

-- A run, recorded from the moment the API takes it, so a restart finds the runs still going
-- (`running`) and takes them up (docs/api.md, "Restarts"); `interrupted` is one a restart cut short
-- that was given up. `resumes` counts the times a restart took it up. Only a stopped run keeps a
-- cost of its own: the others carry theirs in their summary.
create table app.runs (
  run_id uuid primary key, -- the core's UUIDv7
  trigger text not null check (trigger in ('scheduled', 'manual')),
  state text not null
    check (state in ('running', 'completed', 'failed', 'skipped', 'stopped', 'interrupted')),
  started_at timestamptz not null,
  finished_at timestamptz,
  summary jsonb, -- the RunSummary once the run ended
  error text,
  cost_usd numeric(10, 4) check (cost_usd >= 0),
  resumes smallint not null default 0 check (resumes >= 0),
  constraint runs_cost_of_stopped_runs_check check (cost_usd is null or state = 'stopped')
);

create index runs_started_idx on app.runs (started_at desc);

-- One row per canonical qualified offer: an offer is qualified once, later runs merge into it.
-- The user's decision (the tracking columns, `opened_at`, `archived_at`) is written only through
-- the API: a run's upsert never names these columns, so a later run never changes it.
create table app.offers (
  offer_id text primary key,
  offer jsonb not null check (jsonb_typeof(offer) = 'object'), -- the latest QualifiedOffer
  score smallint not null check (score between 0 and 100),
  published_at timestamptz not null,
  first_run_id uuid not null references app.runs (run_id),
  last_run_id uuid not null references app.runs (run_id),
  tracking_status text not null default 'to_review'
    check (tracking_status in ('to_review', 'interested', 'applied', 'dismissed')),
  tracking_reason text check (tracking_reason in
    ('rate', 'work_mode', 'contract', 'stack', 'seniority', 'trade', 'client', 'unavailable',
     'unclear', 'other')),
  tracking_note text check (char_length(tracking_note) <= 2000),
  tracking_updated_at timestamptz, -- null until the user decides
  opened_at timestamptz, -- null until the user first opens the offer
  archived_at timestamptz, -- an application the user put in the archive by hand
  constraint offers_reason_of_dismissed_offers_check
    check (tracking_reason is null or tracking_status = 'dismissed'),
  constraint offers_archived_applied_check
    check (archived_at is null or tracking_status = 'applied')
);

-- The inbox: best score first, then newest; each foreign key has its index.
create index offers_inbox_idx on app.offers (score desc, published_at desc);
create index offers_first_run_idx on app.offers (first_run_id);
create index offers_last_run_idx on app.offers (last_run_id);
