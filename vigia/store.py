"""Almacenamiento en SQLite: resultados, estado actual, latidos, informes del recolector y notificaciones."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Optional

from .util import timeline_stats

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY, check_id TEXT NOT NULL, ts REAL NOT NULL, status TEXT NOT NULL,
    message TEXT, value REAL, latency REAL);
CREATE INDEX IF NOT EXISTS idx_results_check_ts ON results(check_id, ts);
CREATE TABLE IF NOT EXISTS state (
    check_id TEXT PRIMARY KEY, status TEXT, raw_status TEXT, since REAL, last_ts REAL, row_ts REAL,
    message TEXT, fails INTEGER DEFAULT 0, notified_status TEXT, last_notified REAL);
CREATE TABLE IF NOT EXISTS pushes (id INTEGER PRIMARY KEY, check_id TEXT, ts REAL, status TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS idx_pushes ON pushes(check_id, ts);
CREATE TABLE IF NOT EXISTS agent_reports (id INTEGER PRIMARY KEY, check_id TEXT, ts REAL, host TEXT, payload TEXT);
CREATE INDEX IF NOT EXISTS idx_agent ON agent_reports(check_id, ts);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY, ts REAL, channel TEXT, title TEXT, body TEXT, ok INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

STATE_FIELDS = ["status", "raw_status", "since", "last_ts", "row_ts", "message", "fails", "notified_status", "last_notified"]


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self._lock:
            if path != ":memory:":
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            self.db.commit()

    # ── utilidades ────────────────────────────────────────────────
    def _q(self, sql: str, args=(), one: bool = False):
        with self._lock:
            rows = [dict(r) for r in self.db.execute(sql, args).fetchall()]
        if one:
            return rows[0] if rows else None
        return rows

    def _x(self, sql: str, args=()):
        with self._lock:
            self.db.execute(sql, args)
            self.db.commit()

    # ── resultados y estado ───────────────────────────────────────
    def add_result(self, check_id, ts, status, message, value=None, latency=None):
        self._x("INSERT INTO results(check_id, ts, status, message, value, latency) VALUES (?,?,?,?,?,?)",
                (check_id, ts, status, message, value, latency))

    def get_state(self, check_id) -> Optional[dict]:
        return self._q("SELECT * FROM state WHERE check_id=?", (check_id,), one=True)

    def save_state(self, check_id, st: dict):
        vals = [st.get(f) for f in STATE_FIELDS]
        self._x(f"INSERT OR REPLACE INTO state(check_id, {', '.join(STATE_FIELDS)}) VALUES (?{',?' * len(STATE_FIELDS)})",
                [check_id] + vals)

    def all_states(self) -> dict:
        return {r["check_id"]: r for r in self._q("SELECT * FROM state")}

    def history(self, check_id, since=0.0, until=None, limit=None, desc=False) -> list:
        until = until or time.time() + 1
        sql = f"SELECT * FROM results WHERE check_id=? AND ts>=? AND ts<? ORDER BY ts {'DESC' if desc else 'ASC'}"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return self._q(sql, (check_id, since, until))

    def recent_statuses(self, check_id, n=48) -> list:
        rows = self._q("SELECT status FROM results WHERE check_id=? ORDER BY ts DESC LIMIT ?", (check_id, n))
        return [r["status"] for r in reversed(rows)]

    def stats(self, check_id, since, until=None) -> dict:
        until = until or time.time()
        prev = self._q("SELECT ts, status FROM results WHERE check_id=? AND ts<? ORDER BY ts DESC LIMIT 1",
                       (check_id, since), one=True)
        rows = self._q("SELECT ts, status FROM results WHERE check_id=? AND ts>=? AND ts<? ORDER BY ts",
                       (check_id, since, until))
        if prev:
            rows = [{"ts": since, "status": prev["status"]}] + rows
        return timeline_stats(rows, since, until)

    # ── latidos (push) ────────────────────────────────────────────
    def add_push(self, check_id, ts, status, message):
        self._x("INSERT INTO pushes(check_id, ts, status, message) VALUES (?,?,?,?)", (check_id, ts, status, message))

    def last_push(self, check_id) -> Optional[dict]:
        return self._q("SELECT * FROM pushes WHERE check_id=? ORDER BY ts DESC LIMIT 1", (check_id,), one=True)

    def pushes(self, check_id, limit=30) -> list:
        return self._q("SELECT * FROM pushes WHERE check_id=? ORDER BY ts DESC LIMIT ?", (check_id, limit))

    # ── informes del recolector ───────────────────────────────────
    def add_agent_report(self, check_id, ts, host, payload: dict):
        self._x("INSERT INTO agent_reports(check_id, ts, host, payload) VALUES (?,?,?,?)",
                (check_id, ts, host, json.dumps(payload, ensure_ascii=False)))

    def last_agent_report(self, check_id) -> Optional[dict]:
        r = self._q("SELECT * FROM agent_reports WHERE check_id=? ORDER BY ts DESC LIMIT 1", (check_id,), one=True)
        if r:
            r["payload"] = json.loads(r["payload"])
        return r

    # ── notificaciones ────────────────────────────────────────────
    def log_notification(self, channel, title, body, ok, error=None, ts=None):
        self._x("INSERT INTO notifications(ts, channel, title, body, ok, error) VALUES (?,?,?,?,?,?)",
                (ts or time.time(), channel, title, body, 1 if ok else 0, error))

    def notifications(self, limit=200) -> list:
        return self._q("SELECT * FROM notifications ORDER BY ts DESC LIMIT ?", (limit,))

    def count_notifications(self, since, until) -> int:
        r = self._q("SELECT COUNT(*) AS n FROM notifications WHERE ts>=? AND ts<?", (since, until), one=True)
        return r["n"] if r else 0

    # ── meta y mantenimiento ──────────────────────────────────────
    def get_meta(self, key) -> Optional[str]:
        r = self._q("SELECT value FROM meta WHERE key=?", (key,), one=True)
        return r["value"] if r else None

    def set_meta(self, key, value):
        self._x("INSERT OR REPLACE INTO meta(key, value) VALUES (?,?)", (key, value))

    def purge(self, days: int):
        limit = time.time() - days * 86400
        for table in ("results", "pushes", "agent_reports", "notifications"):
            self._x(f"DELETE FROM {table} WHERE ts < ?", (limit,))

