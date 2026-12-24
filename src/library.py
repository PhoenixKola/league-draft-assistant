"""User data: preferences, champion pool, ranked record and saved drafts."""

from __future__ import annotations

from typing import Any, Optional

from .champions import Catalog
from .config import HISTORY_FILE, OLLAMA_MODEL, RIOT_REGION, ROLES
from .db import Database
from .engine import Player
from .utils import now_iso, read_json

DEFAULTS: dict[str, Any] = {
    'role': 'mid', 'comfort_weight': 0.5, 'coach_personality': 'pro', 'ollama_mode': 'gpu',
    'ollama_model': OLLAMA_MODEL, 'riot_region': RIOT_REGION, 'riot_id': '', 'sound': True,
    'motion': 'full', 'live_sync': True, 'auto_runes': False, 'onboarded': False,
}
_CHECKS = {
    'role': lambda v: v in ROLES,
    'comfort_weight': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1,
    'ollama_mode': lambda v: v in ('gpu', 'best', 'off'),
    'motion': lambda v: v in ('full', 'reduced'),
}


class Library:
    def __init__(self, db: Database, catalog: Catalog):
        self.db = db
        self.catalog = catalog
        self._migrate_history_file()

    # -- settings ------------------------------------------------------------ #
    def settings(self) -> dict[str, Any]:
        return {k: self.db.get_setting(k, v) for k, v in DEFAULTS.items()}

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        for key, value in changes.items():
            default = DEFAULTS.get(key)
            if key not in DEFAULTS or (not isinstance(value, type(default)) and key != 'comfort_weight') \
                    or not _CHECKS.get(key, lambda v: True)(value):
                raise ValueError(f'Invalid setting: {key}')
        for key, value in changes.items():
            self.db.set_setting(key, value)
        return self.settings()

    # -- pool ---------------------------------------------------------------- #
    def pool(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {r: [] for r in ROLES}
        for role, names in self.db.pool_all().items():
            for name in names:
                key = self.catalog.resolve(name)
                if role in out and key and key not in out[role]:
                    out[role].append(key)
        return out

    def set_pool(self, role: str, champions: list[int]) -> dict[str, list[int]]:
        if role not in ROLES:
            raise ValueError('Unknown role')
        for name in self.db.pool_all().get(role, []):
            self.db.pool_remove(role, name)
        for key in dict.fromkeys(champions):
            if key in self.catalog.by_key:
                self.db.pool_add(role, self.catalog.name(key))
        return self.pool()

    def player(self) -> Player:
        return Player(
            pool={r: set(keys) for r, keys in self.pool().items()},
            personal={r['champion']: (r['games'], r['wins']) for r in self.db.personal_all()},
            comfort=float(self.settings()['comfort_weight']),
        )

    # -- drafts -------------------------------------------------------------- #
    def save_draft(self, draft: dict) -> int:
        return self.db.add_draft({**draft, 'v': 2, 'timestamp': now_iso(), 'patch': self.catalog.patch})

    def drafts(self, limit: int = 200) -> list[dict]:
        return [self._modern(d) for d in self.db.list_drafts(limit)]

    def draft(self, draft_id: int) -> Optional[dict]:
        found = self.db.get_draft(draft_id)
        return self._modern(found) if found else None

    def annotate(self, draft_id: int, changes: dict) -> Optional[dict]:
        found = self.draft(draft_id)
        if not found:
            return None
        found.update({k: v for k, v in changes.items() if k in ('result', 'note')})
        self.db.update_draft(draft_id, {k: v for k, v in found.items() if k != 'id'})
        return found

    def _modern(self, d: dict) -> dict:
        """Drafts saved by version 1 stored names and mixed both teams' bans together."""
        if d.get('v') == 2:
            return d
        side = d.get('side', 'blue')

        def team(names):
            slots = [{'champion': k, 'role': None} for k in (self.catalog.resolve(n) for n in names or []) if k]
            return (slots + [None] * 5)[:5]
        ally, enemy = team(d.get('allyPicks')), team(d.get('enemyPicks'))
        bans = ([k for k in (self.catalog.resolve(n) for n in d.get('bans', [])) if k] + [None] * 10)[:10]
        split = {'blue': bans[:5], 'red': bans[5:]}
        return {
            'v': 2, 'id': d.get('id'), 'timestamp': d.get('timestamp', ''), 'patch': d.get('patch', ''), 'mode': 'soloq',
            'side': side, 'role': d.get('role', 'mid'), 'intent': 'balanced',
            'blue': ally if side == 'blue' else enemy, 'red': enemy if side == 'blue' else ally,
            'bans': split, 'edge': None, 'result': None, 'note': '',
        }

    def _migrate_history_file(self) -> None:
        if self.db.get_setting('legacy_history_migrated'):
            return
        raw = read_json(HISTORY_FILE, None)
        for draft in (raw or {}).get('drafts', []) if isinstance(raw, dict) else []:
            if isinstance(draft, dict):
                self.db.add_draft(draft)
        self.db.set_setting('legacy_history_migrated', True)
