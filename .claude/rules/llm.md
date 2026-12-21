---
paths:
  - "src/indijobhunter/llm/**"
  - "src/indijobhunter/analysis/**"
  - "src/indijobhunter/evals/**"
  - "src/indijobhunter/graph/**"
  - "src/indijobhunter/runner.py"
  - "src/indijobhunter/cli/**"
  - "src/indijobhunter/api/**"
  - "docs/models-and-costs.md"
---

# LLM steps, traces and evaluation

- Every LLM call goes through `LLMClient.invoke_structured(step, schema, messages, metadata)`; no
  node builds a model. Prompts (`analysis/prompts/`) treat offer text as untrusted data.
- An output schema's field descriptions, its class docstring and that of every model nested in
  it are part of its prompt: write them for the model, keep the notes for the code in comments,
  and change them with the prompt's text, never one without the other.
- A prompt names no profile, trade or tool as what a user wants, in a rule or an example, but in
  a quote of how offers are written, which describes the market: what one user wants comes from
  the profile it reads.
- Eliminatory decisions are code (`AGENTS.md`, "Architecture rules"); the LLM extracts facts,
  counts a fixed price's days of work and rates criteria.
- LangSmith holds real runs only: no trace from the tests, the benchmark, keyword generation,
  the LinkedIn import, the application draft or the tailored CV.
  A new LLM entry point outside the run stays untraced.
- No quality figure is published while there is one user: that user's triage labels an internal test in
  LangSmith only (`docs/models-and-costs.md`, "The labelled test"); measured costs are fine.
- A call to a paid model, even one, waits for the user's go-ahead.
