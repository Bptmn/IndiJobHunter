---
name: daily-search
description: Run IndiJobHunter's search of the day's freelance missions and job offers, set up the user's profile first if needed, and show its report. Use when the user asks for today's offers, missions or job search, or to set up IndiJobHunter.
---
# The day's search

1. **Setup.** Call `indijobhunter_get_setup`. While `ready` is false, ask the user each question
   of `questions_left`, in its order, one or two at a time, and save the answers with
   `indijobhunter_save_profile`, naming in `answered` the questions the user answered, and
   `indijobhunter_save_search`. Fill only what the user said;
   ask again rather than guess. Skip this step when `ready` is true, unless the user asks to
   change their profile. In a scheduled run with nobody to answer, stop here and say the setup
   must be finished in a conversation.
2. **Start.** Call `indijobhunter_start_search`.
3. **Judge in parallel.** In one message, start 3 `relevance-judge` agents and 2 `offer-analyst`
   agents. When they have all ended, call `indijobhunter_get_search_status`: while its state is
   `collecting` or `judging`, start again as many agents as the judgements waiting call for
   (relevance ones for `relevance`, analysts for the others; at least one of each while the
   search goes), and repeat. Never answer judgements yourself: the plugin refuses the judgement
   tools in this conversation, whose context would hold every offer.
4. **Report.** Once the state is `finished`, call `indijobhunter_get_report` and show it to the
   user exactly as it is, in full: no rewording, summary, reordering or table of your own. If it
   says more offers follow, show the next pages the same way when the user asks.

If the search failed or was stopped, say so with the message the status gives.
