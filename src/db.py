"""SQLite storage layer (Phase 3).

The database creates itself if missing and never crashes on an empty or
corrupted file. JSON is retained only for static seeds and import/export.

Tables:
  - settings            key/value user settings
  - champion_pool       per-role personal champion pool
  - pick_counts         comfort/usage counter per champion
  - drafts              saved draft history (rich payload as JSON)
  - matchup_records     imported/computed matchup evidence
  - champion_profiles   structured champion identity overrides
  - ai_responses        cached AI explanations (optional)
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
CREATE TABLE IF NOT EXISTS pick_counts (
    champion TEXT PRIMARY KEY,
    count    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS drafts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT,
    payload    TEXT
);
CREATE TABLE IF NOT EXISTS matchup_records (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    champion   TEXT,
    enemy      TEXT,
    role       TEXT,
    games      INTEGER,
    payload    TEXT
);
CREATE TABLE IF NOT EXISTS champion_profiles (
    champion TEXT PRIMARY KEY,
    payload  TEXT
);
CREATE TABLE IF NOT EXISTS ai_responses (
    cache_key  TEXT PRIMARY KEY,
    created_at TEXT,
    response   TEXT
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

    # -- pick counts (comfort) --------------------------------------------- #
    def increment_pick(self, champion_key: str, amount: int = 1) -> None:
        self.execute(
            'INSERT INTO pick_counts(champion, count) VALUES(?, ?) '
            'ON CONFLICT(champion) DO UPDATE SET count = count + ?',
            (champion_key, amount, amount),
        )

    def pick_counts(self) -> Dict[str, int]:
        rows = self.query('SELECT champion, count FROM pick_counts')
        return {row['champion']: int(row['count']) for row in rows}

    def clear_pick_counts(self) -> None:
        self.execute('DELETE FROM pick_counts', ())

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

    # -- matchup records ---------------------------------------------------- #
    def matchup_count(self) -> int:
        row = self.query_one('SELECT COUNT(*) AS n FROM matchup_records')
        return int(row['n']) if row else 0

    def add_matchup(self, record: Dict[str, Any]) -> None:
        self.execute(
            'INSERT INTO matchup_records(champion, enemy, role, games, payload) VALUES(?, ?, ?, ?, ?)',
            (
                record.get('champion', ''),
                record.get('enemy', ''),
                record.get('role', ''),
                int(record.get('games', 0)),
                json.dumps(record),
            ),
        )

    def all_matchups(self) -> List[Dict[str, Any]]:
        rows = self.query('SELECT payload FROM matchup_records')
        out = []
        for row in rows:
            try:
                out.append(json.loads(row['payload']))
            except (TypeError, ValueError):
                continue
        return out

    def clear_matchups(self) -> None:
        self.execute('DELETE FROM matchup_records', ())

    # -- champion profiles -------------------------------------------------- #
    def upsert_profile(self, champion_key: str, payload: Dict[str, Any]) -> None:
        self.execute(
            'INSERT INTO champion_profiles(champion, payload) VALUES(?, ?) '
            'ON CONFLICT(champion) DO UPDATE SET payload = excluded.payload',
            (champion_key, json.dumps(payload)),
        )

    def all_profiles(self) -> Dict[str, Dict[str, Any]]:
        rows = self.query('SELECT champion, payload FROM champion_profiles')
        out = {}
        for row in rows:
            try:
                out[row['champion']] = json.loads(row['payload'])
            except (TypeError, ValueError):
                continue
        return out

    # -- AI response cache -------------------------------------------------- #
    def get_ai_response(self, cache_key: str) -> Optional[str]:
        row = self.query_one('SELECT response FROM ai_responses WHERE cache_key = ?', (cache_key,))
        return row['response'] if row else None

    def set_ai_response(self, cache_key: str, response: str) -> None:
        self.execute(
            'INSERT INTO ai_responses(cache_key, created_at, response) VALUES(?, ?, ?) '
            'ON CONFLICT(cache_key) DO UPDATE SET response = excluded.response, created_at = excluded.created_at',
            (cache_key, now_iso(), response),
        )


# Shared singleton instance for the running app.
_DB: Optional[Database] = None


def get_db() -> Database:
    global _DB
    if _DB is None:
        _DB = Database()
    return _DB
