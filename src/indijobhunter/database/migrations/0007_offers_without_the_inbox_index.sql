-- No query reads the offers through `offers_inbox_idx` (best score, then newest): the inbox reads
-- every offer kept, its filters applied in code, and the planner scans the table and sorts it in
-- memory, faster on the offers a user keeps than through this index (docs/database.md). Dropped,
-- so writing an offer no longer updates it. The offers' rows are untouched.
drop index if exists app.offers_inbox_idx;
