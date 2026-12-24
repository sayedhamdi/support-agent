"""Durable state in one SQLite file: the plan of every ticket, its progress, and the trace.

The rule that makes a crash harmless: a ticket's complete plan (every write, its idempotency key and
the exact reply) is committed in one transaction before the first write is sent. After a restart, a
ticket either has no plan, so nothing was sent and it starts again, or it has one and we follow it.
"""
from __future__ import annotations

import fcntl
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
  ticket_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, language TEXT NOT NULL, planned_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY, ticket_id TEXT NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL,
  body TEXT NOT NULL, key TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'pending', answer TEXT);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, ticket_id TEXT NOT NULL, run_id TEXT NOT NULL, at REAL NOT NULL,
  step TEXT NOT NULL, ms REAL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, about TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_by_ticket ON events (ticket_id, id);
"""


class StateLocked(Exception):
    pass


class Store:
    def __init__(self, folder: Path, exclusive: bool = True):
        folder.mkdir(parents=True, exist_ok=True)
        self._lock_file = None
        if exclusive:  # two agents on one state folder would race; the OS drops this lock on kill -9
            self._lock_file = open(folder / "lock", "w")
            try:
                fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self._lock_file.close()
                raise StateLocked(f"another agent is already using {folder}")
        self.run_id = f"{time.time():.3f}"
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(folder / "agent.db"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()
        if self._lock_file:
            self._lock_file.close()

    # --- plans ---
    def has_plan(self, ticket_id: str) -> bool:
        return bool(self._all("SELECT 1 FROM plans WHERE ticket_id = ?", ticket_id))

    def is_done(self, ticket_id: str) -> bool:
        return self.has_plan(ticket_id) and not self.pending(ticket_id)

    def language(self, ticket_id: str) -> str:
        return self._all("SELECT language FROM plans WHERE ticket_id = ?", ticket_id)[0]["language"]

    def save_plan(self, ticket_id: str, customer_id: str, language: str, actions: List[dict]) -> None:
        """actions: dicts with kind, path, body and key, in sending order. The reply comes last."""
        with self.lock, self.db:  # one transaction: all of the plan or none of it
            self.db.execute("INSERT INTO plans VALUES (?, ?, ?, ?)", (ticket_id, customer_id, language, time.time()))
            self._insert_actions(ticket_id, actions)

    def pending(self, ticket_id: str) -> List[dict]:
        rows = self._all("SELECT * FROM actions WHERE ticket_id = ? AND status = 'pending' ORDER BY id", ticket_id)
        return [{**dict(r), "body": json.loads(r["body"])} for r in rows]

    def finish(self, action_id: int, answer: Any) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE actions SET status = 'done', answer = ? WHERE id = ?",
                            (json.dumps(answer), action_id))

    def replace_rest(self, ticket_id: str, failed_id: int, error: str, actions: List[dict]) -> None:
        """The API rejected a write for good: drop what was left and follow `actions` instead."""
        with self.lock, self.db:
            self.db.execute("UPDATE actions SET status = 'failed', answer = ? WHERE id = ?", (json.dumps(error), failed_id))
            self.db.execute("DELETE FROM actions WHERE ticket_id = ? AND status = 'pending'", (ticket_id,))
            self._insert_actions(ticket_id, actions)

    def requested_approvals(self, customer_id: str) -> List[dict]:
        """Approvals cannot be read back from the API, so we remember which ones we asked for."""
        rows = self._all("SELECT a.body FROM actions a JOIN plans p USING (ticket_id) "
                         "WHERE p.customer_id = ? AND a.kind = 'approval' AND a.status != 'failed'", customer_id)
        return [json.loads(r["body"]) for r in rows]

    def _insert_actions(self, ticket_id: str, actions: List[dict]) -> None:
        self.db.executemany(
            "INSERT INTO actions (ticket_id, kind, path, body, key) VALUES (?, ?, ?, ?, ?)",
            [(ticket_id, a["kind"], a["path"], json.dumps(a["body"], ensure_ascii=False), a["key"]) for a in actions])

    # --- trace ---
    def describe_run(self, about: dict) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO runs VALUES (?, ?)", (self.run_id, json.dumps(about)))

    def about_run(self, run_id: str) -> dict:
        rows = self._all("SELECT about FROM runs WHERE run_id = ?", run_id)
        return json.loads(rows[0]["about"]) if rows else {}

    def event(self, ticket_id: str, step: str, data: Any, ms: Optional[float] = None) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO events (ticket_id, run_id, at, step, ms, data) VALUES (?, ?, ?, ?, ?, ?)",
                            (ticket_id, self.run_id, time.time(), step, ms, json.dumps(data, ensure_ascii=False)))

    def events(self, ticket_id: str) -> List[dict]:
        rows = self._all("SELECT * FROM events WHERE ticket_id = ? ORDER BY id", ticket_id)
        return [{**dict(r), "data": json.loads(r["data"])} for r in rows]

    def ticket_ids(self) -> List[str]:
        return [r["ticket_id"] for r in self._all("SELECT ticket_id FROM events GROUP BY ticket_id ORDER BY ticket_id")]

    def _all(self, sql: str, *args) -> List[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()
