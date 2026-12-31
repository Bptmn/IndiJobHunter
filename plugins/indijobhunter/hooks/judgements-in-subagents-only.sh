#!/bin/sh
# Refuses IndiJobHunter's judgement tools in the main conversation: a search's batches hold every
# offer it rates, which would fill the conversation's context (a trial's conversation read some
# 17 million tokens answering them itself). Claude Code gives the hook's input an `agent_id` only
# inside a subagent; a quoted "agent_id" in a tool's arguments is escaped, so it never matches.
if grep -Eq '"agent_id"[[:space:]]*:'; then
  exit 0
fi
echo "Refused in the main conversation: the judgements are answered by the relevance-judge and offer-analyst subagents. Start several of them at once (3 relevance-judge, 2 offer-analyst), wait for them to end, then check indijobhunter_get_search_status and start more while judgements wait." >&2
exit 2
