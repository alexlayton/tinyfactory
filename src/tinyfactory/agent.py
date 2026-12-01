from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path

# A runner takes (prompt, harness options) and returns the final answer text.
Runner = Callable[[str, dict], str]


def harness_runner(prompt: str, options: dict) -> str:
    import harness  # lazy: native extension

    return harness.run(prompt=prompt, options=options)


def stub_runner(delay: float = 3.0) -> Runner:
    """Credential-free scripted agent for smoke tests. Routes by keyword overlap and
    'implements' by appending to CHANGELOG.md in the workspace."""

    def run(prompt: str, options: dict) -> str:
        time.sleep(delay)
        if prompt.startswith("You are routing"):
            head, ticket = prompt.split("\nTicket ", 1)
            ticket = ticket.split("Reply with ONLY")[0]
            words = set(re.findall(r"[a-z]{4,}", ticket.lower()))
            scores = {}
            for m in re.finditer(r"^- (\S+) \(dir: [^)]*\)(?:: (.*))?$", head, re.M):
                desc = set(re.findall(r"[a-z]{4,}", (m.group(2) or "").lower()))
                scores[m.group(1)] = len(words & desc)
            best = sorted(scores.items(), key=lambda kv: -kv[1])
            if best and best[0][1] > 0 and (len(best) == 1 or best[0][1] > best[1][1]):
                return f'{{"project": "{best[0][0]}", "confidence": 0.9, "reasoning": "keyword overlap (stub)"}}'
            return '{"project": null, "confidence": 0.2, "reasoning": "no clear keyword match (stub)"}'
        key = re.search(r"Ticket (\S+):", prompt).group(1)
        title = re.search(r"Ticket \S+: (.*)", prompt).group(1)
        with open(Path(options["workspace"]) / "CHANGELOG.md", "a") as f:
            f.write(f"- {key}: {title}\n")
        return f"Stub agent: recorded {key} in CHANGELOG.md. No real implementation was done."

    return run
