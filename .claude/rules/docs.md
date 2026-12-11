---
paths:
  - "docs/**"
  - "README.md"
  - "SECURITY.md"
  - "CONTRIBUTING.md"
  - "CLAUDE.md"
  - "AGENTS.md"
  - ".claude/rules/**"
  - ".claude/skills/**"
  - "site/**"
---

# The documentation

- Three levels with the same names: the diagram (`docs/architecture.excalidraw`), the guide
  (`docs/README.md`) and one page per part in `docs/`. One zone of the diagram = one section of
  the guide = one file of `docs/`. Topics with no place on the diagram (index,
  codebase, security, privacy, decisions, agents) have their file and their section of the guide.
  `tests/test_docs.py` checks the correspondence and every internal link.
- The guide is read a section at a time: from a section alone, a reader understands its part. It
  opens on its note on the other pages, then its contents, which link every section and the
  opening part's subsections by GitHub's anchors (`tests/test_docs.py` checks every section is
  listed); then the whole (what it does and a run in numbers, a user's journey, how the parts talk
  during a run, an offer step by step, where to start reading the code); then each zone's section
  in one template: **What it is for** in a sentence, **How it works** as a list, an optional
  **An example**, **Key choices** as a list (a choice and its decision's link a bullet), and **Go
  deeper**, its page and what that page holds; the sections of the pages with no zone keep the
  parts that apply. How it works follows the part's flow in order where it has one, not a list of
  features, and explains the mechanism step by step with the names the reader will meet in the
  code (modules, functions, tables, routes), in 12 bullets at most. A fact is told in full once
  and named in a few words, with a link, elsewhere. The whole stays under 12,500 words
  (`tests/test_docs.py`).
- Write the guide for a person reading it on GitHub: short paragraphs with a blank line between
  blocks, How it works bullets that open on a bold name and run two or three lines at most, a
  sub-list where a bullet would hold several facts, and no wall of text.
- The guide names roles, flows and choices. A value that changes often (a run's cost,
  duration or volume, a count) appears only as an order of magnitude, dated and linked to the page
  that keeps its measurement, in the one block "A run in numbers" of its opening part, so a new
  measurement changes one line there; a constant of the code may appear where it acts; a model's
  name never.
- A new page of `docs/` is linked from the guide and listed in `docs/index.md`; a folder
  added, moved or removed changes the layout in `docs/index.md`.
- A change updates the one page that describes it; the guide's section and the README only when
  their summary changes; the diagram when a zone or a flow changes; `docs/decisions.md` for a
  lasting choice and its reason (not a report of the change).
- Docs describe the current state; the history is in Git. Each fact lives on one page, linked
  from the others. No quality figure from a dataset that does not represent what runs collect.
- The guide is the page a person reads, linked first by the README and shown by GitHub when the
  folder is opened. Near its top it says that the other pages of `docs/` are exhaustive on purpose,
  written for the agents' sessions, which do better with every detail, and that a person reaches
  them through its links. `docs/index.md` is the agents' map, which `AGENTS.md` sends them to first.
- Write the README as any open-source project's, never as a CV: what the project is for, why use
  it, how it works, its architecture and stack, how to run it, its security, then links to `docs/`,
  and close on a short Author section: who made it, how the project is built with coding agents
  (each fact one the repository holds, linking `docs/agents.md`), and only the contacts they chose.
- Keep the README short, as well-known projects' are: bullets of a line or two, no wall of text,
  the detail left to `docs/` (`tests/test_docs.py` caps it at 1,100 words, the sources' table
  aside).
- Open the README on a centered header: the logo, the name, a one-line tagline, one sentence and
  a row of links to its sections.
- Give a README heading's emoji no variation selector nor joiner, so GitHub's anchor is
  `#-<name>` (`tests/test_docs.py` checks it), and present the features as a list, a bold name a
  line.
- List the documentation in the README as a table, one row per page with what it holds.
- Name no count that grows with the project in the README ("many sources", never their number;
  the tests' floor of its author's section, "over 2,000", true as they grow, is the exception),
  and list the sources only in its "Current sources" table, each with its logo (`tests/test_docs.py`
  checks the table against the registry).
- Show in the README how code and the models share the work, each completing the other (code
  collects, deduplicates and applies the rules; the models rate relevance, read the facts of the
  text and rate the criteria), never only what a model is kept from.
- Give the README's cost under "A few cents a day" as one example (its keywords, its locations,
  its work mode and its average a day, measured on `docs/models-and-costs.md`), never as a range
  of exact costs.
- Give the README a Security section: the protections a user meets, in a few bullets, for someone
  deciding whether to install or self-host it, with the details left to `docs/security.md`,
  `docs/privacy.md` and `SECURITY.md`.
- Show the interface in the README on a laptop only, with its animation: no phone view, no
  screenshots in both themes.
- Tell a run's flow in the README as a short list naming the graph's nodes in order
  (`tests/test_docs.py` checks them against the code), never as an image or a diagram, which
  GitHub shows too small to read; link the architecture diagram (`.claude/rules/diagram.md`).
- Show a result before asking for a key, and back each claim of the README with its measurement
  on a page of `docs/`: no figure without it.
- Write the project's site (`site/`) by the README's rules: the same run's steps, sources and
  example of a cost, each figure linked to its measurement in `docs/`, no count that grows, the
  project rather than its author but for one card about them after the closing call to action
  (its buttons outlined and smaller than the calls to action's, only the contacts they chose),
  synthetic offers only, and under the stack one block on how the project is built with agents,
  each card a fact the repository holds, its tests a floor ("Over 2,000") rather than
  their count (`tests/test_docs.py` checks the steps,
  the sources, the author's card, the built files and the links). Keep it one static page without a script, its
  images copied by the build from where the README takes them (`docs/codebase.md`, "The
  project's site"), each card's text within three lines at every window width from 320px,
  checked in the browser, and beside each button to the repository one to the demo, outlined
  where the repository's is filled (the hero and the closing), every link to GitHub or the demo
  opening in a new tab.
- Write `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, the rules and skills of `.claude/` and
  `docs/agents.md` for any contributor and any agent: never one contributor's own agents, setup, server or instance, which
  stay in their own ignored files.
- Everything in English. A decision gives its reason, not who made it. The user and a visitor are
  "they", never "he".
