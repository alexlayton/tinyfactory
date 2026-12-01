"""In-memory TaskProvider test double (tests only)."""
from tinyfactory.jira import Issue


class MemoryProvider:
    def __init__(self, trigger="ai-implement", skip=("ai-in-progress", "ai-done", "ai-failed", "ai-needs-triage")):
        self.issues, self.comments_, self.attachments_, self.trigger, self.skip = {}, {}, {}, trigger, set(skip)

    def create(self, summary, description="", labels=(), components=()):
        key = f"DIA-{len(self.issues) + 1}"
        self.issues[key] = Issue(key, summary, description, list(labels), list(components), "DIA", "To Do")
        return key

    def poll(self, limit):
        return [i for i in self.issues.values() if self.trigger in i.labels and not self.skip & set(i.labels)][:limit]

    def get_issue(self, key):
        return self.issues[key]

    def comment(self, key, body):
        self.comments_.setdefault(key, []).append({"body": body})

    def comments(self, key):
        return self.comments_.get(key, [])

    def update_labels(self, key, add=(), remove=()):
        i = self.issues[key]
        i.labels = [l for l in i.labels if l not in remove] + [l for l in add if l not in i.labels]

    def attach(self, key, name, content):
        self.attachments_.setdefault(key, []).append(name)

    def attachments(self, key):
        return self.attachments_.get(key, [])

    def transition(self, key, name):
        return True
