"""User-facing data services backed by SQLite (Phase 2, 8).

- SettingsService: persistent user settings with sensible defaults.
- ChampionPoolService: personal champion pool grouped by role, with the default
  starter pool from next_prompt.txt, plus import/export/reset.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import (
    COMFORT_WEIGHT_DEFAULT,
    DEFAULT_COACH_PERSONALITY,
    OLLAMA_MODEL,
    OLLAMA_REQUIRE_GPU,
    ROLES,
)
from .db import Database, get_db
from .utils import slugify

DEFAULT_POOL: Dict[str, List[str]] = {
    'top': ['Camille', 'Ornn', 'Gwen'],
    'jungle': ['Vi', 'Jarvan IV', 'Viego'],
    'mid': ['Ahri', 'Syndra', 'Orianna'],
    'adc': ['Jhin', "Kai'Sa", 'Ezreal'],
    'support': ['Nautilus', 'Rakan', 'Lulu'],
}

_SETTING_DEFAULTS = {
    'ui_mode': 'simple',                       # simple | advanced
    'coach_personality': DEFAULT_COACH_PERSONALITY,
    'comfort_enabled': True,
    'comfort_weight': COMFORT_WEIGHT_DEFAULT,
    'ollama_model': OLLAMA_MODEL,
    'ollama_require_gpu': OLLAMA_REQUIRE_GPU,
    'ollama_mode': 'gpu' if OLLAMA_REQUIRE_GPU else 'best',  # gpu | best | off
    'pool_seeded': False,
}


class SettingsService:
    def __init__(self, db: Optional[Database] = None):
        self.db = db or get_db()

    def get(self, key: str, default: Any = None) -> Any:
        if default is None:
            default = _SETTING_DEFAULTS.get(key)
        return self.db.get_setting(key, default)

    def set(self, key: str, value: Any) -> None:
        self.db.set_setting(key, value)

    def all(self) -> Dict[str, Any]:
        out = dict(_SETTING_DEFAULTS)
        for key in _SETTING_DEFAULTS:
            out[key] = self.get(key)
        return out


class ChampionPoolService:
    def __init__(self, db: Optional[Database] = None, settings: Optional[SettingsService] = None):
        self.db = db or get_db()
        self.settings = settings or SettingsService(self.db)
        self._seed_if_needed()

    def _seed_if_needed(self) -> None:
        if self.settings.get('pool_seeded'):
            return
        for role, champs in DEFAULT_POOL.items():
            for champ in champs:
                self.db.pool_add(role, champ)
        self.settings.set('pool_seeded', True)

    def all(self) -> Dict[str, List[str]]:
        stored = self.db.pool_all()
        return {role: stored.get(role, []) for role in ROLES}

    def add(self, role: str, champion: str) -> None:
        if role in ROLES and champion:
            self.db.pool_add(role, champion)

    def remove(self, role: str, champion: str) -> None:
        self.db.pool_remove(role, champion)

    def reset(self) -> None:
        self.db.pool_clear()
        self.settings.set('pool_seeded', False)
        self._seed_if_needed()

    def clear(self) -> None:
        self.db.pool_clear()

    def in_pool(self, champion: str, role: Optional[str] = None) -> bool:
        key = slugify(champion)
        pool = self.all()
        if role:
            return key in {slugify(c) for c in pool.get(role, [])}
        return any(key in {slugify(c) for c in champs} for champs in pool.values())

    def role_keys(self, role: str) -> set:
        return {slugify(c) for c in self.all().get(role, [])}

    # -- import/export ------------------------------------------------------ #
    def export(self) -> Dict[str, List[str]]:
        return self.all()

    def import_pool(self, data: Dict[str, List[str]], replace: bool = True) -> None:
        if replace:
            self.db.pool_clear()
        for role, champs in (data or {}).items():
            if role not in ROLES:
                continue
            for champ in champs or []:
                self.db.pool_add(role, str(champ))
        self.settings.set('pool_seeded', True)
