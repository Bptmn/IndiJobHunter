-- The draft of an application keeps the draft's answers to the questions of the site's
-- application form (docs/api.md, the inbox routes):
-- - `application_draft_answers`: a JSON list of `{question, choices, answer}`, one per question
--   the site's form asked when the draft was written (`DraftAnswer` in
--   analysis/application_draft.py), its answer empty where the user answers it themselves; an
--   empty list for an offer whose site asks none, and for a draft written by hand.
-- Set with the draft or not at all, like its gaps. A draft kept before had no answers: it gets an
-- empty list, as one written by hand.
alter table app.offers
  add column application_draft_answers jsonb
    check (jsonb_typeof(application_draft_answers) = 'array');

update app.offers
set application_draft_answers = '[]'::jsonb
where application_draft is not null;

alter table app.offers
  add constraint offers_application_draft_answers_whole_check check (
    (application_draft is null) = (application_draft_answers is null)
  );
