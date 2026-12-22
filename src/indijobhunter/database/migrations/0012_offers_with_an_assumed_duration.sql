-- A mission that states no duration, neither on its site nor in its text, is taken as long (6 months
-- or more), unless it is a fixed-price project: what the extraction now sets on each offer it reads
-- (`_with_duration_assumed`, analysis/extract.py; docs/decisions.md, "A mission that states no
-- duration"). The offers stored before get the same: an offer read by the extraction with no
-- duration and no fixed price becomes long, marked as assumed, so the inbox's duration filter
-- sorts it with the long missions and the interface says it is assumed. Its "to check" mark, kept
-- with the offer, stays as it was. An offer the extraction never read (`extracted` null) and the
-- other keys of the offer are left alone; the workload, a new field, stays unknown on them.
update app.offers
set offer = jsonb_set(
  jsonb_set(offer, '{extracted,duration}', '"long"'),
  '{extracted,duration_assumed}',
  'true'
)
where jsonb_typeof(offer -> 'extracted') = 'object'
  and offer #>> '{extracted,duration}' is null
  and offer #>> '{extracted,budget_min}' is null
  and offer #>> '{extracted,budget_max}' is null;
