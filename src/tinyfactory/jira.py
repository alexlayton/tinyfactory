from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from .config import Labels


@dataclass
class Issue:
    key: str
    summary: str
    description: str
    labels: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    project_key: str = ""
    status: str = ""


def _adf_text(node: dict) -> str:
    if node.get("type") == "text":
        return node.get("text", "")
    parts = [_adf_text(c) for c in node.get("content", [])]
    return ("\n" if node.get("type") in ("paragraph", "heading") else "").join(parts)


def _issue(d: dict) -> Issue:
    f = d["fields"]
    desc = f.get("description") or ""
    if isinstance(desc, dict):  # ADF fallback
        desc = _adf_text(desc)
    return Issue(
        key=d["key"],
        summary=f.get("summary") or "",
        description=desc,
        labels=list(f.get("labels") or []),
        components=[c["name"] for c in f.get("components") or []],
        project_key=(f.get("project") or {}).get("key") or d["key"].split("-")[0],
        status=((f.get("status") or {}).get("name")) or "",
    )


FIELDS = "summary,description,labels,components,project,status"


class Jira:
    def __init__(self, url: str, token: str, email: str | None = None,
                 client: httpx.Client | None = None, labels: Labels | None = None, jql_extra: str = "",
                 projects: list[str] | None = None, board_id: int | None = None):
        self.labels, self.jql_extra = labels or Labels(), jql_extra
        self.projects, self.board_id = list(projects or []), board_id
        auth = (email, token) if email else None  # Cloud: basic; Server/DC: bearer PAT
        headers = {} if email else {"Authorization": f"Bearer {token}"}
        self.http = client or httpx.Client(base_url=url, auth=auth, headers=headers, timeout=30)

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        r = self.http.request(method, f"/rest/api/2{path}", **kw)
        r.raise_for_status()
        return r

    def search(self, jql: str, limit: int = 50) -> list[Issue]:
        params = {"jql": jql, "fields": FIELDS, "maxResults": limit}
        r = self.http.get("/rest/api/2/search/jql", params=params)
        if r.status_code in (404, 410):  # older Server/DC
            r = self.http.get("/rest/api/2/search", params=params)
        r.raise_for_status()
        return [_issue(i) for i in r.json().get("issues", [])]

    def jql(self, order: bool = True) -> str:
        L = self.labels
        excl = ", ".join(f'"{x}"' for x in (L.in_progress, L.done, L.failed, L.triage))
        parts = []
        if self.projects:
            parts.append("project in (%s)" % ", ".join(f'"{p}"' for p in self.projects))
        parts += [f'labels = "{L.trigger}"', f"labels not in ({excl})"]
        if self.jql_extra:
            parts.append(f"({self.jql_extra})")
        return " AND ".join(parts) + (" ORDER BY created ASC" if order else "")

    def poll(self, limit: int) -> list[Issue]:
        if self.board_id is None:
            return self.search(self.jql(), limit)
        # Jira Software board: only issues that are on the board (the Agile API rejects some ORDER BY clauses).
        r = self.http.get(f"/rest/agile/1.0/board/{self.board_id}/issue",
                          params={"jql": self.jql(order=False), "fields": FIELDS, "maxResults": limit})
        r.raise_for_status()
        issues = [_issue(i) for i in r.json().get("issues", [])]
        return sorted(issues, key=lambda i: int(i.key.rsplit("-", 1)[1]))[:limit]

    def check(self) -> list[str]:
        """Connectivity/config report for `tinyfactory check`. Raises on hard failures."""
        me = self._req("GET", "/myself").json()
        lines = [f"authenticated as {me.get('displayName') or me.get('name')}"]
        for key in self.projects:
            pr = self._req("GET", f"/project/{key}").json()
            lines.append(f"project {key}: {pr.get('name')}")
        if self.board_id is not None:
            r = self.http.get(f"/rest/agile/1.0/board/{self.board_id}")
            r.raise_for_status()
            lines.append(f"board {self.board_id}: {r.json().get('name')}")
        lines.append(f"JQL: {self.jql()}")
        lines.append(f"{len(self.poll(50))} ticket(s) currently ready")
        return lines

    def get_issue(self, key: str) -> Issue:
        return _issue(self._req("GET", f"/issue/{key}", params={"fields": FIELDS}).json())

    def comment(self, key: str, body: str) -> None:
        self._req("POST", f"/issue/{key}/comment", json={"body": body})

    def update_labels(self, key: str, add: list[str] = (), remove: list[str] = ()) -> None:
        ops = [{"add": x} for x in add] + [{"remove": x} for x in remove]
        if ops:
            self._req("PUT", f"/issue/{key}", json={"update": {"labels": ops}})

    def attach(self, key: str, name: str, content: bytes) -> None:
        self._req(
            "POST",
            f"/issue/{key}/attachments",
            headers={"X-Atlassian-Token": "no-check"},
            files={"file": (name, content)},
        )

    def transition(self, key: str, name: str) -> bool:
        ts = self._req("GET", f"/issue/{key}/transitions").json()["transitions"]
        for t in ts:
            if t["name"].lower() == name.lower():
                self._req("POST", f"/issue/{key}/transitions", json={"transition": {"id": t["id"]}})
                return True
        return False
