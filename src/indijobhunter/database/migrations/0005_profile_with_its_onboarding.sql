-- The profile's row keeps where its onboarding stands and the AI's last keyword proposal, so a
-- reload or another page brings the user back to their step, and the keywords step shows the same
-- suggestions without asking the AI again (docs/interface.md, the Onboarding page):
-- - `onboarding_step`: the step the user is on, from the profile's own page (step 1, once the
--   profile is saved) to the first run (step 5); null once the onboarding ended;
-- - `keywords_proposal`: the keywords and title words last proposed during the onboarding, with
--   what the profile looked for and avoided when they were asked; null until asked, and again
--   once the onboarding ended.
-- Both start null: a profile saved before this migration finished its onboarding.
alter table app.profile
  add column onboarding_step text
    check (onboarding_step in ('profile', 'criteria', 'keywords', 'sources', 'first_run')),
  add column keywords_proposal jsonb
    check (keywords_proposal is null or jsonb_typeof(keywords_proposal) = 'object');
