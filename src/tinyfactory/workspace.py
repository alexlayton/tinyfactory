from __future__ import annotations

import re
import subprocess
from pathlib import Path


def git(cwd: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def branch_name(key: str) -> str:
    return "factory/" + re.sub(r"[^A-Za-z0-9._-]", "-", key)


def create_worktree(repo: Path, base_dir: Path, key: str) -> tuple[Path, str, str]:
    """Return (worktree path, branch, base sha). Reuses an existing worktree."""
    branch = branch_name(key)
    wt = base_dir / repo.name / key
    if wt.exists():
        base = git(repo, "merge-base", "HEAD", branch).strip()
        return wt, branch, base
    base = git(repo, "rev-parse", "HEAD").strip()
    wt.parent.mkdir(parents=True, exist_ok=True)
    if git(repo, "rev-parse", "--verify", "--quiet", branch, check=False).strip():
        git(repo, "worktree", "add", str(wt), branch)
    else:
        git(repo, "worktree", "add", "-b", branch, str(wt), base)
    return wt, branch, base


def commit_all(wt: Path, message: str) -> bool:
    git(wt, "add", "-A")
    if not git(wt, "status", "--porcelain").strip():
        return False
    git(wt, "-c", "user.name=tinyfactory", "-c", "user.email=tinyfactory@localhost", "commit", "-m", message)
    return True


def diff(wt: Path, base: str) -> str:
    return git(wt, "diff", f"{base}..HEAD")


def diffstat(wt: Path, base: str) -> str:
    return git(wt, "diff", "--stat", f"{base}..HEAD").strip()


def push(wt: Path, branch: str) -> None:
    git(wt, "push", "-u", "origin", branch)
