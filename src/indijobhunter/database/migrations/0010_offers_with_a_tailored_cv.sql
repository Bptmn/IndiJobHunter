-- An offer keeps the CV tailored to it, written by the AI from the profile on the user's request
-- and changed by them, in English and on one page (docs/api.md, the inbox routes):
-- - `tailored_cv`: the CV's content as a JSON object (`CvContent`, analysis/cv_tailoring.py),
--   validated by its model before every write; the contact is not in it, but added from the
--   profile when the CV is drawn;
-- - `tailored_cv_updated_at`: when it was last written or saved.
-- Both are set together or not at all. A run's upsert never names them, so a later run never
-- changes a CV; it goes with its offer. They start null: no offer had a CV before.
alter table app.offers
  add column tailored_cv jsonb check (jsonb_typeof(tailored_cv) = 'object'),
  add column tailored_cv_updated_at timestamptz,
  add constraint offers_tailored_cv_whole_check check (
    (tailored_cv is null) = (tailored_cv_updated_at is null)
  );
