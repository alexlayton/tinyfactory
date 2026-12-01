from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Per-call harness defaults for factory runs. Prewalk and the user's global MCP servers
# are off so unattended runs are predictable; override in [harness] / [models.*].
DEFAULT_HARNESS = {
    "provider": "anthropic-claude",
    "model": "claude-haiku-5-5",
    "prewalk": False,
    "mcp_servers": [],
    "no_session": True,
}


@dataclass
class Project:
    name: str
    path: Path
    description: str = ""
    components: list[str] = field(default_factory=list)
    jira_projects: list[str] = field(default_factory=list)


@dataclass
class Labels:
    trigger: str = "ai-implement"
    in_progress: str = "ai-in-progress"
    done: str = "ai-done"
    failed: str = "ai-failed"
    triage: str = "ai-needs-triage"
    project_prefix: str = "project:"


@dataclass
class Config:
    workspace: Path
    projects: list[Project]
    labels: Labels = field(default_factory=Labels)
    jira_url: str = ""
    jira_email: str | None = None
    jira_token_env: str = "JIRA_API_TOKEN"
    jira_projects: list[str] = field(default_factory=list)  # project keys, e.g. ["DIA"]
    jira_board_id: int | None = None
    jql_extra: str = ""
    poll_interval: int = 60
    max_per_poll: int = 3
    confidence_threshold: float = 0.8
    push: bool = False
    inherit_workspace_context: bool = True
    done_transition: str | None = None
    db_path: Path = Path(".tinyfactory/factory.db")
    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8765
    route_options: dict = field(default_factory=lambda: dict(DEFAULT_HARNESS))
    implement_options: dict = field(default_factory=lambda: dict(DEFAULT_HARNESS))

    @property
    def jira_token(self) -> str:
        tok = os.environ.get(self.jira_token_env)
        if not tok:
            raise RuntimeError(f"environment variable {self.jira_token_env} is not set")
        return tok

    @property
    def worktree_dir(self) -> Path:
        return self.workspace / ".tinyfactory" / "worktrees"


def discover_projects(workspace: Path) -> list[Project]:
    return [
        Project(name=c.name, path=c)
        for c in sorted(workspace.iterdir())
        if c.is_dir() and not c.name.startswith(".") and (c / ".git").exists()
    ]


def load(path: str | Path) -> Config:
    path = Path(path)
    raw = tomllib.loads(path.read_text())
    workspace = (path.resolve().parent / os.path.expanduser(raw.get("factory", {}).get("workspace", "."))).resolve()
    f, jira = raw.get("factory", {}), raw.get("jira", {})
    projects = [
        Project(
            name=p["name"],
            path=(workspace / os.path.expanduser(p.get("path", p["name"]))).resolve(),
            description=p.get("description", ""),
            components=p.get("components", []),
            jira_projects=p.get("jira_projects", []),
        )
        for p in raw.get("projects", [])
    ] or discover_projects(workspace)

    def rel(v: str) -> Path:
        p = Path(v)
        return p if p.is_absolute() else workspace / p

    if not raw.get("labels", {}).get("trigger"):
        raise ValueError('config: [labels] trigger is required (the Jira label that tells the factory to pick up a ticket)')
    if jira.get("url", "").rstrip("/").endswith(".atlassian.net") and not jira.get("email"):
        raise ValueError("config: [jira] email is required for Jira Cloud (basic auth with an API token)")
    labels = Labels(**raw.get("labels", {}))
    for name, value in vars(labels).items():
        if not value or any(c.isspace() or c in '",()' for c in value):
            raise ValueError(f"[labels] {name} = {value!r}: Jira labels can't be empty or contain spaces, quotes, commas or parentheses")

    base = {**DEFAULT_HARNESS, **raw.get("harness", {})}
    models = raw.get("models", {})
    dash = raw.get("dashboard", {})
    return Config(
        workspace=workspace,
        projects=projects,
        labels=labels,
        jira_url=jira.get("url", "").rstrip("/"),
        jira_email=jira.get("email"),
        jira_token_env=jira.get("token_env", "JIRA_API_TOKEN"),
        jira_projects=[jira["project"]] if "project" in jira else list(jira.get("projects", [])),
        jira_board_id=jira.get("board_id"),
        jql_extra=jira.get("jql_extra", ""),
        poll_interval=f.get("poll_interval", 60),
        max_per_poll=f.get("max_per_poll", 3),
        confidence_threshold=f.get("confidence_threshold", 0.8),
        push=f.get("push", False),
        inherit_workspace_context=f.get("inherit_workspace_context", True),
        done_transition=f.get("done_transition"),
        db_path=rel(f.get("db_path", ".tinyfactory/factory.db")),
        dashboard_host=dash.get("host", "127.0.0.1"),
        dashboard_port=dash.get("port", 8765),
        route_options={**base, **models.get("route", {})},
        implement_options={**base, **models.get("implement", {})},
    )
