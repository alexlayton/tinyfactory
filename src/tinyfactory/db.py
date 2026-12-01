"""SQLite store: durable task state + event log. Safe to share across threads."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(
  key TEXT PRIMARY KEY, title TEXT, status TEXT, project TEXT, branch TEXT,
  route_method TEXT, confidence REAL, reasoning TEXT, result TEXT, error TEXT, diff TEXT,
  created TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, ts TEXT, kind TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS events_key ON events(key);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)

    def upsert(self, key: str, **fields) -> None:
        fields["updated"] = now()
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO tasks(key, created) VALUES(?, ?)", (key, now()))
            cols = ", ".join(f"{k}=?" for k in fields)
            self.db.execute(f"UPDATE tasks SET {cols} WHERE key=?", (*fields.values(), key))

    def get(self, key: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM tasks WHERE key=?", (key,)).fetchone()
        return dict(r) if r else None

    def status(self, key: str) -> str | None:
        t = self.get(key)
        return t["status"] if t else None

    def tasks(self, status: str | None = None) -> list[dict]:
        q, a = "SELECT key,title,status,project,branch,route_method,confidence,error,created,updated FROM tasks", ()
        if status:
            q, a = q + " WHERE status=?", (status,)
        with self.lock:
            return [dict(r) for r in self.db.execute(q + " ORDER BY created DESC, key DESC", a)]

    def event(self, key: str, kind: str, message: str = "") -> None:
        with self.lock:
            self.db.execute("INSERT INTO events(key, ts, kind, message) VALUES(?,?,?,?)", (key, now(), kind, message))

    def events(self, key: str) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT ts,kind,message FROM events WHERE key=? ORDER BY id", (key,))]
