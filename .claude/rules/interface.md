---
paths:
  - "web/**"
  - "docs/interface.md"
---

# The web interface

- It talks only to the API (`src/indijobhunter/api/`), served behind its own address under
  `/api/`, never to files, the store or the database: it signs in with the app's password, and
  the browser sends the session's cookie by itself. Its types come from the API's OpenAPI schema
  (`npm run api:types`).
- Every visible text exists in English (the default, `web/src/i18n/en.ts`) and in French
  (`fr.ts`, typed against it), read with `useMessages()`; the language is one of the settings;
  the AI's explanations stay in English. In French, settings are "Paramètres", never "Réglages".
- Tell what a feature does for the user, never how: no text says what runs in code or with AI,
  nor an AI action's cost or model, except the Settings page's Models section, where the user
  picks each step's model from OpenRouter's list with its prices; an error the user must mend
  outside the app (OpenRouter's key refused, its credit too low), which names OpenRouter and what
  to do; the AI named where the user triggers it (keyword generation, the LinkedIn analysis and
  what it guessed); each run's cost in History; the link to an offer's trace when the
  deployment names its LangSmith project; and the FAQ, which tells how a run works, what it
  costs (orders of magnitude measured on `docs/models-and-costs.md`) and where the user's data
  goes (`docs/privacy.md`), with the notes where
  keywords and places are added, which say each one adds to a run's cost, and where a first
  run is given its days (the onboarding's, the inbox's fresh start), which says each day adds to
  that run's cost.
- What can be clicked has a fill or an outline; information is an icon and a text. A source's
  logo never has a fill or frame under it, even when it is a link. The look is settled (neutral
  work tool, flat and rounded, one green accent, light and dark): follow `docs/interface.md`.
  Forms and screens in that look are built directly in code.
- Check a change in a browser before its pull request, from the worktree that holds it: start the
  API (`docs/api.md`, "Working on the code", `--port <free port>`) and `npx vite --port <free
  port>` in `web/` from the worktree, in the background, with
  `INDIJOBHUNTER_API_URL=http://127.0.0.1:<the API's port>` for vite, then open vite's address. In
  Claude Code's browser pane, open it with `preview_start` and its `url`, never with a launch
  configuration's `name` from a worktree: that starts the main checkout's `.claude/launch.json`
  servers, with the main checkout's code and stale `node_modules`.
- `src/components/ui/` (and `src/hooks/use-mobile.ts`) are shadcn files adjusted to the design and
  the messages, each local edit marked `IndiJobHunter:`: update one by previewing it with
  `npx shadcn add <name> --dry-run --diff <file>` and carrying the marked edits over, never with
  `--overwrite` alone.
- Test a query's data before its error: TanStack Query keeps the data of a failed refetch, and a
  screen that tests the error first replaces a filled form with an error during a redeployment.
- A button with a visible text takes no `aria-label` that leaves that text out.
- Join a label to its value with `messages.ui.colon`, never a literal `": "`: French puts a space
  before the colon.
