# tinyfactory

> ⚠️ **Work in progress.** This is an early, experimental project. It has only been tested against mocked Jira
> responses (not a live Jira instance), the interfaces and config format will change, and it runs an AI agent that
> executes tools without confirmation. Don't point it at anything you can't afford to break.


Poll Jira for tickets carrying a configurable trigger label (`[labels] trigger`, required), decide which project in a
multi-repo workspace each one targets, implement it with [Harness](https://github.com/alexlayton/harness), and report back on the ticket.
Progress is stored in SQLite, so a restart resumes interrupted work, and a web dashboard shows what's happening.

## Setup
Requires [uv](https://docs.astral.sh/uv/) and a Rust toolchain: [harness](https://github.com/alexlayton/harness) is
installed from GitHub (pinned to a commit in `pyproject.toml`) and compiled on first `uv sync`, which can take a few
minutes (`CARGO_BUILD_JOBS=1 uv sync` if memory is tight). Sign in first with `harness login anthropic-claude`.

Copy `factory.example.toml` to `<workspace>/factory.toml` and edit `[jira]` (url, email, `project = "DIA"`, optionally
`board_id`) and `[labels] trigger`. Then:
```sh
uv sync
export JIRA_API_TOKEN=...
uv run tinyfactory -c factory.toml check      # auth, project/board, the exact JQL, how many tickets are ready
uv run tinyfactory -c factory.toml projects   # workspace projects found
uv run tinyfactory -c factory.toml route DIA-123   # which project? (no ticket writes)
uv run tinyfactory -c factory.toml run DIA-123     # one ticket
uv run tinyfactory -c factory.toml serve      # watch + dashboard (or `watch` headless)
```
The ticket key prefix is the Jira project key (`DIA-123` → `DIA`). `board_id` is the numeric id from the board URL
(`.../boards/12`) and is optional.

## Flow
1. Jira is polled for tickets with the configured trigger label (no default) without `ai-in-progress/done/failed/needs-triage`.
2. **Routing**: `project:<name>` label → Jira component → Jira project key → single project → read-only
   Harness call returning `{project, confidence}`. Below `confidence_threshold` the ticket gets a comment and
   `ai-needs-triage`; nothing is implemented.
3. Work happens in a git worktree `.tinyfactory/worktrees/<project>/<KEY>` on branch `factory/<KEY>`; your checkouts are untouched.
4. The ticket gets labels (`ai-in-progress` → `ai-done`/`ai-failed`), comments, `<KEY>-report.md` and `<KEY>.diff` attachments.

## Skills and AGENTS.md
Implementation runs inside a worktree (its own Git root), so Harness can't see workspace-level files. The factory
bridges that (`inherit_workspace_context`, default on): `skill_dirs` = project → workspace → global skill roots, and
the workspace `AGENTS.md`/`CLAUDE.md` is added to the prompt. A project's own committed `AGENTS.md`/skills still load
automatically and win. Routing runs at the workspace root and uses normal discovery.

## Config
`[harness]` is the base set of `harness.run` options (default: provider `anthropic-claude`, model `claude-haiku-5-5`,
prewalk off, no MCP servers, no session). `[models.route]` and `[models.implement]` override per stage.
State lives in `.tinyfactory/factory.db` (tasks + event log) .
Add `.tinyfactory/` to your ignore file if the workspace is a repo.

Harness runs tools without confirmation and is not a sandbox; run this somewhere you trust.
