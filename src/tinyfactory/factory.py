from __future__ import annotations

import logging
import threading
import traceback

from . import context as ctx
from . import workspace as ws
from .agent import Runner
from .config import Config
from .db import Store
from .jira import Issue
from .router import Route, route

log = logging.getLogger("tinyfactory")


def implement_prompt(issue: Issue, project_name: str, guidelines: str = "") -> str:
    shared = (
        f"Workspace-wide guidelines (from the workspace AGENTS.md; the project's own AGENTS.md takes precedence):\n"
        f"<workspace-guidelines>\n{guidelines}\n</workspace-guidelines>\n\n"
        if guidelines else ""
    )
    return f"""{shared}Implement the following Jira ticket in the project "{project_name}" (your current workspace).

Ticket {issue.key}: {issue.summary}

{issue.description}

Guidelines:
- Make the smallest change that fully satisfies the ticket; follow existing conventions.
- Add or update tests where the project has them, and run the project's test suite if you can.
- Do NOT commit, push or switch branches; the factory commits your working-tree changes.
- Finish with a short plain-text summary: what changed, how you verified it, and anything left open."""


def resume_prompt(original: str, status: str, stat: str) -> str:
    return f"""NOTE: You are RESUMING an unfinished task. A previous attempt at this ticket was interrupted
(the process was restarted) and its conversation is lost. This workspace is the same git worktree it was
working in, so earlier progress may already be here. Do not start over: inspect the current state first
(e.g. `git status`, `git diff`, `git log`), keep what is correct, fix anything half-finished, and complete
the remaining work.

Current `git status --short`:
{status or "(clean: no uncommitted changes)"}

Changes already committed on this branch vs. its base:
{stat or "(none)"}

--- ORIGINAL TASK ---
{original}"""


class Factory:
    def __init__(self, cfg: Config, provider, runner: Runner, store: Store | None = None):
        self.cfg, self.provider, self.runner = cfg, provider, runner
        self.store = store or Store(cfg.db_path)
        self.stop = threading.Event()

    # -- loop ------------------------------------------------------------
    def recover(self) -> list[str]:
        """Resume tasks that were mid-flight when the process last stopped."""
        keys = []
        for t in self.store.tasks(status="running"):
            self.store.event(t["key"], "recovered", "factory restarted; resuming")
            try:
                self.process(self.provider.get_issue(t["key"]), resumed=True)
                keys.append(t["key"])
            except Exception:  # noqa: BLE001
                log.error("recovery of %s failed:\n%s", t["key"], traceback.format_exc())
        return keys

    def poll_once(self) -> list[str]:
        done = []
        for issue in self.provider.poll(self.cfg.max_per_poll):
            if self.stop.is_set():
                break
            if self.store.status(issue.key) in ("done", "running"):
                continue
            self.process(issue)
            done.append(issue.key)
        return done

    def run_forever(self) -> None:
        try:
            self.recover()
        except Exception:  # noqa: BLE001
            log.error("recover failed:\n%s", traceback.format_exc())
        while not self.stop.is_set():
            try:
                self.poll_once()
            except Exception:  # noqa: BLE001
                log.error("poll failed:\n%s", traceback.format_exc())
            self.stop.wait(self.cfg.poll_interval)

    # -- one ticket ------------------------------------------------------
    def _route(self, issue: Issue, resumed: bool) -> Route:
        t = self.store.get(issue.key) if resumed else None
        if t and t["project"]:
            p = next((p for p in self.cfg.projects if p.name == t["project"]), None)
            if p:
                return Route(p, t["confidence"] or 1.0, t["reasoning"] or "", t["route_method"] or "resumed")
        self.store.upsert(issue.key, title=issue.summary, status="routing")
        self.store.event(issue.key, "routing", "choosing project")
        return route(issue, self.cfg, self.runner_for("route"))

    def runner_for(self, _kind: str) -> Runner:
        return self.runner

    def process(self, issue: Issue, resumed: bool = False) -> str:
        """Returns final status: done | failed | triage."""
        L, j, st, key = self.cfg.labels, self.provider, self.store, issue.key
        log.info("processing %s%s", key, " (resumed)" if resumed else "")
        r = self._route(issue, resumed)
        if not r.ok:
            self._triage(issue, r)
            return "triage"
        project = r.project
        j.update_labels(key, add=[L.in_progress], remove=[L.trigger])
        st.upsert(key, title=issue.summary, status="running", project=project.name, route_method=r.method,
                  confidence=r.confidence, reasoning=r.reasoning, error=None)
        st.event(key, "routed", f"{project.name} via {r.method} ({r.confidence:.2f}): {r.reasoning}")
        j.comment(
            key,
            ("[tinyfactory] Resuming implementation after a restart.\n" if resumed else "[tinyfactory] Started implementation.\n")
            + f"Project: {project.name} (routed via {r.method}, confidence {r.confidence:.2f}: {r.reasoning})",
        )
        try:
            wt, branch, base = ws.create_worktree(project.path, self.cfg.worktree_dir, key)
            st.upsert(key, branch=branch)
            st.event(key, "worktree", f"{wt} on {branch}")
            st.event(key, "agent", f"implementing with {self.cfg.implement_options.get('model', 'default model')}")
            opts = {**self.cfg.implement_options, "workspace": str(wt)}
            guidelines = ""
            if self.cfg.inherit_workspace_context:
                guidelines = ctx.workspace_instructions(self.cfg.workspace)
                if "skill_dirs" not in opts:  # an explicit config value wins
                    opts["skill_dirs"] = ctx.skill_dirs(wt, self.cfg.workspace)
                st.event(key, "context", f"{len(opts.get('skill_dirs') or [])} skill roots; "
                         f"workspace AGENTS.md {'injected' if guidelines else 'not found'}")
            prompt = implement_prompt(issue, project.name, guidelines)
            if resumed:
                prompt = resume_prompt(prompt, ws.git(wt, "status", "--short").strip(), ws.diffstat(wt, base))
                st.event(key, "resume_prompt", "re-running agent in existing worktree with resume note")
            summary = self.runner(prompt, opts).strip()
            st.event(key, "agent_done", summary[:500])
            ws.commit_all(wt, f"{key}: {issue.summary}\n\nImplemented by tinyfactory.")
            patch = ws.diff(wt, base)
            if not patch.strip():
                raise RuntimeError("agent made no changes")
            stat = ws.diffstat(wt, base)
            st.event(key, "committed", stat)
            pushed = ""
            if self.cfg.push:
                ws.push(wt, branch)
                pushed = " (pushed)"
                st.event(key, "pushed", branch)
            report = (
                f"# {key}: {issue.summary}\n\nProject: {project.name}\nBranch: {branch}{pushed}\n"
                f"Routing: {r.method} ({r.confidence:.2f}) {r.reasoning}\n\n## Agent summary\n\n{summary}\n\n"
                f"## Diffstat\n\n{stat}\n"
            )
            j.attach(key, f"{key}-report.md", report.encode())
            j.attach(key, f"{key}.diff", patch.encode())
            j.comment(
                key,
                f"[tinyfactory] Implementation complete.\nProject: {project.name}\nBranch: {branch}{pushed}"
                f"\n\n{summary[:2000]}\n\n{{noformat}}\n{stat}\n{{noformat}}",
            )
            j.update_labels(key, add=[L.done], remove=[L.in_progress])
            if self.cfg.done_transition:
                j.transition(key, self.cfg.done_transition)
            st.upsert(key, status="done", result=summary, diff=patch)
            st.event(key, "done", "ticket updated")
            return "done"
        except Exception as e:  # noqa: BLE001
            log.error("%s failed:\n%s", key, traceback.format_exc())
            st.upsert(key, status="failed", error=str(e))
            st.event(key, "failed", str(e))
            try:
                j.comment(key, f"[tinyfactory] Implementation failed: {e}")
                j.update_labels(key, add=[L.failed], remove=[L.in_progress])
            except Exception:  # noqa: BLE001
                log.error("could not report failure for %s", key)
            return "failed"

    def _triage(self, issue: Issue, r: Route) -> None:
        L = self.cfg.labels
        names = ", ".join(p.name for p in self.cfg.projects) or "(none found)"
        self.provider.comment(
            issue.key,
            f"[tinyfactory] Not confident which project this ticket targets, so I did not start.\n"
            f"Reason: {r.reasoning} (confidence {r.confidence:.2f}, threshold {self.cfg.confidence_threshold}).\n"
            f"Add a label `{L.project_prefix}<name>` (one of: {names}) and re-add `{L.trigger}` "
            f"after removing `{L.triage}`.",
        )
        self.provider.update_labels(issue.key, add=[L.triage], remove=[L.trigger])
        self.store.upsert(issue.key, title=issue.summary, status="triage", route_method=r.method,
                          confidence=r.confidence, reasoning=r.reasoning)
        self.store.event(issue.key, "triage", f"{r.reasoning} (confidence {r.confidence:.2f})")
