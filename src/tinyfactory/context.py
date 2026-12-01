"""Make workspace-level skills and AGENTS.md reach agents that run inside a project worktree.

Harness discovers context by walking from a workspace up to its Git root. A worktree is its own Git
root, so files in the parent workspace directory are invisible to it. We bridge that from the outside.
"""
from __future__ import annotations

import os
from pathlib import Path

MAX_CONTEXT_CHARS = 20_000
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md")  # first match wins, like Harness


def skill_dirs(worktree: Path, workspace: Path) -> list[str]:
    """Ordered skill roots (first wins on name collisions): project, workspace, global.
    A supplied list replaces Harness's discovery and missing roots are an error, so only
    existing directories are returned and the global roots are re-added explicitly."""
    global_harness = Path(os.environ.get("HARNESS_SKILLS_DIR") or Path.home() / ".harness" / "skills")
    roots = [
        worktree / ".harness" / "skills",
        worktree / ".agents" / "skills",
        workspace / ".harness" / "skills",
        workspace / ".agents" / "skills",
        global_harness,
        Path.home() / ".agents" / "skills",
    ]
    seen, out = set(), []
    for r in roots:
        if r.is_dir() and r.resolve() not in seen:
            seen.add(r.resolve())
            out.append(str(r))
    return out


def workspace_instructions(workspace: Path) -> str:
    for name in INSTRUCTION_FILES:
        f = workspace / name
        if f.is_file():
            text = f.read_text(errors="replace").strip()
            if len(text) > MAX_CONTEXT_CHARS:
                text = text[:MAX_CONTEXT_CHARS] + "\n...(truncated)"
            return text
    return ""
