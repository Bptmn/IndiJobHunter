-- How far back a source with nothing read yet reads is a setting no longer
-- (`first_run_lookback_days`): such a source reads the last day, as a daily run does, unless the
-- run was started to read further back, which the onboarding's first run is, with the days the
-- user chose there (docs/parameters.md). The settings stored lose it and keep every other value,
-- as the settings' model refuses a field it does not know.
update app.settings
set overrides = overrides - 'first_run_lookback_days'
where overrides ? 'first_run_lookback_days';
