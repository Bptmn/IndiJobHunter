-- Memory now keeps, with each offer a run excluded, the fingerprint of the profile that excluded
-- it (`excluded_under`, null for a qualified offer), and what each source read its whole window
-- with (`collected_with`: the profile and the keywords), so a changed profile judges again what
-- the former one excluded (docs/memory.md). The records written before carry no verdict:
-- - an offer the inbox holds was qualified: null;
-- - any other is marked with a value no profile's fingerprint equals, so the next run judges it
--   again once a source brings it back (a qualified offer the inbox no longer holds, more than
--   30 days after its publication, is among them: it comes back only if its site dates it anew);
-- - `collected_keywords` goes, so every source reads its window again once.
-- LangGraph creates its store at the API's first connection, after the migrations: a new database
-- has none yet, and nothing to rewrite. The API's memory sits under the profile's key, `profile`.
do $$
begin
  if to_regclass('langgraph.store') is not null then
    update langgraph.store as seen
    set value = seen.value || jsonb_build_object(
      'excluded_under',
      case
        when exists (select 1 from app.offers where offer_id = seen.value ->> 'offer_id') then null
        else 'judged before the profile''s fingerprint was kept'
      end
    )
    where seen.prefix = 'profile.seen_offers' and not seen.value ? 'excluded_under';

    delete from langgraph.store where prefix = 'profile.collected_keywords';
  end if;
end
$$;
