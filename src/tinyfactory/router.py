from __future__ import annotations

import json
from dataclasses import dataclass

from .agent import Runner
from .config import Config, Project
from .jira import Issue


@dataclass
class Route:
    project: Project | None
    confidence: float
    reasoning: str
    method: str

    @property
    def ok(self) -> bool:
        return self.project is not None


def _by_name(cfg: Config, name: str) -> Project | None:
    return next((p for p in cfg.projects if p.name.lower() == name.lower()), None)


def explicit(issue: Issue, cfg: Config) -> Route | None:
    prefix = cfg.labels.project_prefix
    named = [l[len(prefix):] for l in issue.labels if l.startswith(prefix)]
    if named:
        p = _by_name(cfg, named[0])
        if p and len(named) == 1:
            return Route(p, 1.0, f"label {prefix}{named[0]}", "label")
        return Route(None, 0.0, f"label(s) {named} do not identify exactly one known project", "label")
    comps = {c.lower() for c in issue.components}
    cands = [p for p in cfg.projects if {c.lower() for c in p.components} & comps]
    if len(cands) == 1:
        return Route(cands[0], 1.0, "matched Jira component", "component")
    cands = [p for p in cfg.projects if issue.project_key in p.jira_projects]
    if len(cands) == 1:
        return Route(cands[0], 1.0, f"Jira project {issue.project_key} maps to it", "jira-project")
    if len(cfg.projects) == 1:
        return Route(cfg.projects[0], 1.0, "only project in workspace", "single")
    return None


def extract_json(text: str) -> dict | None:
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                obj, _ = dec.raw_decode(text[i:])
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                return obj
    return None


def llm_prompt(issue: Issue, cfg: Config) -> str:
    projs = "\n".join(
        f"- {p.name} (dir: {p.path.name}){': ' + p.description if p.description else ''}" for p in cfg.projects
    )
    return f"""You are routing a Jira ticket to the correct project in this workspace.
Inspect the projects read-only (do NOT modify any files) and decide which ONE project the ticket is about.

Projects:
{projs}

Ticket {issue.key}: {issue.summary}
Components: {', '.join(issue.components) or '-'}
Labels: {', '.join(issue.labels) or '-'}

{issue.description}

Reply with ONLY a JSON object: {{"project": "<name or null>", "confidence": <0..1>, "reasoning": "<one or two sentences>"}}.
Use a low confidence if the ticket is ambiguous or could span several projects."""


def route(issue: Issue, cfg: Config, runner: Runner) -> Route:
    r = explicit(issue, cfg)
    if r is not None:
        return r
    if not cfg.projects:
        return Route(None, 0.0, "no projects found in workspace", "none")
    opts = {**cfg.route_options, "workspace": str(cfg.workspace)}
    try:
        out = runner(llm_prompt(issue, cfg), opts)
    except Exception as e:  # noqa: BLE001
        return Route(None, 0.0, f"routing agent failed: {e}", "llm")
    data = extract_json(out)
    if not data:
        return Route(None, 0.0, "routing agent returned no parseable JSON", "llm")
    proj = _by_name(cfg, str(data.get("project") or ""))
    try:
        conf = float(data.get("confidence", 0))
    except (TypeError, ValueError):
        conf = 0.0
    reason = str(data.get("reasoning", ""))
    if proj is None:
        return Route(None, conf, reason or "no matching project", "llm")
    if conf < cfg.confidence_threshold:
        return Route(None, conf, f"low confidence for {proj.name}: {reason}", "llm")
    return Route(proj, conf, reason, "llm")
