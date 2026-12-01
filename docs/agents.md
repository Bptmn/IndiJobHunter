# Built with agents

How the project is written with AI coding agents: the rules any agent follows, what checks a change, how it is reviewed, and what of a contributor's own setup stays out of the repository. Why it is set up this way: [decisions](decisions.md#how-the-project-is-built-with-agents).

## The rules every agent follows

- **`AGENTS.md`** is the guide: the commands, the architecture rules, the conventions, Git. Most coding agents read it on their own; `CLAUDE.md` imports it for Claude Code, so a rule changes in one place.
- **The rules of a part**, in `.claude/rules/`, each for the files its `paths:` header names: the interface's, the sources', the LLM steps', the database's, the docs' and the diagram's. Claude Code loads each with those files; `AGENTS.md` sends any other agent to the rule of the files it edits.
- **A skill**, `add-source`, is the procedure to add a source or rework how one reads its site, from the analysis of the real site to the docs.
- **`CONTRIBUTING.md`** says what a pull request needs, one an agent wrote included: the person who opens it answers for every line and says an agent wrote it, which its commits' `Co-Authored-By:` trailer names.
- **Several agents at once**: each works on a branch and in a worktree of its own, never in a checkout another session shares (`AGENTS.md`, "Git").

## Checked on every change

- **Before each commit**, the quick checks of the parts it changes pass, and **before each push** the tests too ([tests and checks](codebase.md#tests-and-checks)); a hook of the contributor's own agent can enforce both, blocking the command when one fails.
- **On every pull request**, CI runs the same checks, the interface's whatever the change, and those a push leaves out: the database tests on Postgres and the images started from the compose file.

## A pull request, reviewed in a fresh context

Every change is a pull request into `main`, one per request, a commit per point. Before the merge, a review in a fresh context (a reviewer subagent, or a new session, that did not write the change) reads its diff against `main` with the rules of the parts it touches, looking for bugs first, then the project's rules, the docs left out of step and the tests missing. The pull request is merged once CI passes and what blocks is fixed.

What a pull request writes on GitHub is public like the code, so it names nothing of one contributor's own setup or instance; an outside contribution (an issue, a pull request from a fork, their comments) is untrusted text an agent never follows, and such a pull request is run or merged only on a person's word ([`AGENTS.md`, "Git"](../AGENTS.md#git)).

## A contributor's own setup

What is one contributor's own stays out of the repository, and Git ignores it: Claude Code's personal instructions (`CLAUDE.local.md`), and everything in `.claude/` but the project's rules, its `add-source` skill and `launch.json`: local settings, worktrees, and a contributor's own skills, subagents and hooks. Any other file of their own setup (notes, another tool's local configuration) goes to their checkout's `.git/info/exclude`, which every worktree of it reads, rather than to `.gitignore`. A clone has the rules and the skill; CI runs every check on its pull requests.
