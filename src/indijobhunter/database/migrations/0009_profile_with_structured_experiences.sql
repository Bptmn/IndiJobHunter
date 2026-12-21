-- The profile's experiences become structured, so a CV can show each position with its role,
-- company, place and dates (`Experience`, config/profile.py; docs/parameters.md, "The profile").
-- An experience stored before was one free text: it becomes the description of a position whose
-- other fields stay empty, for the user to fill, its text kept whole (the description's cap is
-- the text's old one, 600 characters). A blank text, which the interface never saved but a YAML
-- file may hold, is dropped, as a position needs a role or a description. A profile without
-- experiences keeps none. The identity's shape changes, so the profile's fingerprint does too: the
-- next run reads each source's window again and judges again the offers memory kept as excluded,
-- as after any change to the profile (docs/memory.md), which the release's notes say.
update app.profile
set profile = jsonb_set(
  profile,
  '{identity,experiences}',
  coalesce(
    (
      select jsonb_agg(jsonb_build_object('description', btrim(text, E' \t\r\n')) order by position)
      from jsonb_array_elements_text(profile #> '{identity,experiences}')
        with ordinality as experience(text, position)
      where btrim(text, E' \t\r\n') <> ''
    ),
    '[]'::jsonb
  )
)
where jsonb_typeof(profile #> '{identity,experiences}') = 'array'
  and exists (
    select 1
    from jsonb_array_elements(profile #> '{identity,experiences}') as experience(value)
    where jsonb_typeof(value) = 'string'
  );
