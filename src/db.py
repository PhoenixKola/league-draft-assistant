"""SQLite storage for settings, champion pool, saved drafts and your ranked record.

A corrupt file is moved aside and recreated so the app always starts.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any, Dict, List, Optional

from .config import DB_FILE
from .utils import now_iso

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS champion_pool (
    role     TEXT NOT NULL,
    champion TEXT NOT NULL,
    added_at TEXT,
    PRIMARY KEY (role, champion)
);
CREATE TABLE IF NOT EXISTS drafts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT,
    payload    TEXT
);
CREATE TABLE IF NOT EXISTS personal_stats (
    champion INTEGER PRIMARY KEY,
    role     TEXT NOT NULL,
    games    INTEGER NOT NULL,
    wins     INTEGER NOT NULL
);
"""


class Database:
    """Thin, thread-safe wrapper around a single SQLite file."""

    def __init__(self, path=DB_FILE):
        self.path = path
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self._init()

    def _init(self) -> None:
        try:
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            with self._lock:
                self._conn.executescript(_SCHEMA)
                self._conn.commit()
        except sqlite3.DatabaseError:
            # Corrupted DB file: back it up and start fresh so the app still runs.
            try:
                if self._conn is not None:
                    self._conn.close()
            except Exception:
                pass
            try:
                if self.path.exists():
                    self.path.rename(self.path.with_suffix('.corrupt'))
            except Exception:
                pass
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            with self._lock:
                self._conn.executescript(_SCHEMA)
                self._conn.commit()

    # -- low-level helpers -------------------------------------------------- #
    def execute(self, sql: str, params: tuple = ()) -> None:
        with self._lock:
            self._conn.execute(sql, params)
            self._conn.commit()

    def query(self, sql: str, params: tuple = ()) -> List[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            return cur.fetchall()

    def query_one(self, sql: str, params: tuple = ()) -> Optional[sqlite3.Row]:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # -- settings ----------------------------------------------------------- #
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.query_one('SELECT value FROM settings WHERE key = ?', (key,))
        if row is None:
            return default
        try:
            return json.loads(row['value'])
        except (TypeError, ValueError, json.JSONDecodeError):
            return row['value']

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            'INSERT INTO settings(key, value) VALUES(?, ?) '
            'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
            (key, json.dumps(value)),
        )

    # -- champion pool ------------------------------------------------------ #
    def pool_all(self) -> Dict[str, List[str]]:
        rows = self.query('SELECT role, champion FROM champion_pool ORDER BY added_at')
        out: Dict[str, List[str]] = {}
        for row in rows:
            out.setdefault(row['role'], []).append(row['champion'])
        return out

    def pool_add(self, role: str, champion: str) -> None:
        self.execute(
            'INSERT OR IGNORE INTO champion_pool(role, champion, added_at) VALUES(?, ?, ?)',
            (role, champion, now_iso()),
        )

    def pool_remove(self, role: str, champion: str) -> None:
        self.execute('DELETE FROM champion_pool WHERE role = ? AND champion = ?', (role, champion))

    def pool_clear(self) -> None:
        self.execute('DELETE FROM champion_pool', ())

    # -- drafts ------------------------------------------------------------- #
    def add_draft(self, payload: Dict[str, Any]) -> int:
        with self._lock:
            cur = self._conn.execute(
                'INSERT INTO drafts(created_at, payload) VALUES(?, ?)',
                (payload.get('timestamp', now_iso()), json.dumps(payload)),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_drafts(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self.query('SELECT id, payload FROM drafts ORDER BY id DESC LIMIT ?', (limit,))
        result = []
        for row in rows:
            try:
                data = json.loads(row['payload'])
            except (TypeError, ValueError):
                continue
            data['id'] = row['id']
            result.append(data)
        return result

    def get_draft(self, draft_id: int) -> Optional[Dict[str, Any]]:
        row = self.query_one('SELECT id, payload FROM drafts WHERE id = ?', (draft_id,))
        if not row:
            return None
        try:
            data = json.loads(row['payload'])
            data['id'] = row['id']
            return data
        except (TypeError, ValueError):
            return None

    def delete_draft(self, draft_id: int) -> None:
        self.execute('DELETE FROM drafts WHERE id = ?', (draft_id,))

    def clear_drafts(self) -> None:
        self.execute('DELETE FROM drafts', ())

    def update_draft(self, draft_id: int, payload: Dict[str, Any]) -> None:
        self.execute('UPDATE drafts SET payload = ? WHERE id = ?', (json.dumps(payload), draft_id))

    # -- personal ranked record -------------------------------------------- #
    def personal_all(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.query('SELECT champion, role, games, wins FROM personal_stats ORDER BY games DESC')]

    def personal_replace(self, rows: List[tuple]) -> None:
        with self._lock:
            self._conn.execute('DELETE FROM personal_stats')
            self._conn.executemany('INSERT INTO personal_stats VALUES (?, ?, ?, ?)', rows)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
