-- An offer keeps the draft of the user's application to it, written by the AI on the user's
-- request and changed by them (docs/api.md, the inbox routes):
-- - `application_draft`: the draft's text, as written or as the user last saved it (5,000
--   characters at most, `MAX_DRAFT_CHARS` in analysis/application_draft.py);
-- - `application_draft_gaps`: what the offer asks that the profile did not state, as the AI listed
--   it when it wrote the draft, a JSON list of texts;
-- - `application_draft_updated_at`: when the draft was last written or saved.
-- All three are set together or not at all. A run's upsert never names them, so a later run never
-- changes a draft; it goes with its offer. They start null: no offer had a draft before.
alter table app.offers
  add column application_draft text
    check (char_length(application_draft) between 1 and 5000),
  add column application_draft_gaps jsonb
    check (jsonb_typeof(application_draft_gaps) = 'array'),
  add column application_draft_updated_at timestamptz,
  add constraint offers_application_draft_whole_check check (
    (application_draft is null) = (application_draft_gaps is null)
    and (application_draft is null) = (application_draft_updated_at is null)
  );
