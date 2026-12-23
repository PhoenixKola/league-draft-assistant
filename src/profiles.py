"""Structured champion identity profiles (Phase 4).

These profiles are derived deterministically from the numeric trait vectors in
knowledge.py and enriched with human-readable identity/strength/weakness tags.

IMPORTANT: profiles are draft-logic heuristics, NOT real matchup evidence. They
may only drive "Composition Fit", "Synergy Pick", "Safe Blind", and
"Strong Draft Answer" reasoning - never "Confirmed Counter".

Profiles can be overridden/seeded via the SQLite `champion_profiles` table or a
JSON seed in data/seeds/champion_profiles.json.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import SEED_DIR
from .knowledge import ALLY_PAIR_BONUSES
from .utils import read_json, slugify

_IDENTITY_THRESHOLD = 1.8
_STRENGTH_THRESHOLD = 2.2

# Maps numeric trait keys to readable identity words.
_IDENTITY_WORDS = {
    'engage': 'engage',
    'peel': 'peel',
    'frontline': 'frontline',
    'cc': 'lockdown',
    'poke': 'poke',
    'dive': 'dive',
    'scaling': 'scaling',
    'early': 'early game',
    'pick': 'pick',
}

_STRENGTH_WORDS = {
    'engage': 'reliable engage',
    'peel': 'strong peel',
    'frontline': 'frontline presence',
    'cc': 'crowd control',
    'poke': 'poke pressure',
    'dive': 'dive threat',
    'scaling': 'scales well',
    'early': 'early pressure',
    'pick': 'pick potential',
}


def _damage_profile(profile: Dict[str, float]) -> str:
    magic = profile.get('magic', 0.0)
    physical = profile.get('physical', 0.0)
    if magic >= physical + 1.0:
        return 'magic'
    if physical >= magic + 1.0:
        return 'physical'
    if magic > 0 or physical > 0:
        return 'mixed'
    return 'unknown'


def _good_with(champion_key: str) -> List[str]:
    partners = []
    for (a, b) in ALLY_PAIR_BONUSES:
        if a == champion_key:
            partners.append(b)
        elif b == champion_key:
            partners.append(a)
    return sorted(set(partners))


def build_identity_profile(champion: Dict[str, Any]) -> Dict[str, Any]:
    """Derive a structured identity profile from a champion record."""
    profile = champion.get('profile', {})
    key = slugify(champion['name'])

    identity = [
        word for trait, word in _IDENTITY_WORDS.items()
        if profile.get(trait, 0.0) >= _IDENTITY_THRESHOLD
    ]
    strengths = [
        word for trait, word in _STRENGTH_WORDS.items()
        if profile.get(trait, 0.0) >= _STRENGTH_THRESHOLD
    ]

    weaknesses: List[str] = []
    if profile.get('frontline', 0.0) < 1.0:
        weaknesses.append('low frontline')
    if profile.get('peel', 0.0) < 1.0:
        weaknesses.append('limited peel')
    if profile.get('cc', 0.0) < 1.0:
        weaknesses.append('low CC')
    if profile.get('scaling', 0.0) < 1.0 and profile.get('early', 0.0) < 1.5:
        weaknesses.append('falls off / weak scaling')
    if profile.get('dive', 0.0) >= 2.5 and profile.get('peel', 0.0) < 1.0:
        weaknesses.append('all-in dependent')

    team_needs: List[str] = []
    if profile.get('dive', 0.0) >= 2.0 or profile.get('engage', 0.0) >= 2.0:
        team_needs.append('engage follow-up')
    if profile.get('scaling', 0.0) >= 2.5:
        team_needs.append('protection while scaling')
    if profile.get('poke', 0.0) >= 2.5:
        team_needs.append('disengage to hold space')
    if profile.get('physical', 0.0) >= 2.5 or profile.get('magic', 0.0) >= 2.5:
        team_needs.append('frontline to peel')

    return {
        'champion': champion['name'],
        'roles': [r.upper() for r in champion.get('roles', [])],
        'damageProfile': _damage_profile(profile),
        'identity': identity or ['flexible'],
        'strengths': strengths or ['well-rounded kit'],
        'weaknesses': weaknesses or ['no glaring weakness'],
        'teamNeeds': team_needs,
        'goodWith': _good_with(key),
        'riskyInto': [],
        'notes': '',
    }


class ChampionProfileService:
    """Provides structured identity profiles, merging derived + seeded + DB overrides."""

    def __init__(self, db=None):
        self.db = db
        self._seed = read_json(SEED_DIR / 'champion_profiles.json', {}) or {}
        self._cache: Dict[str, Dict[str, Any]] = {}

    def _overrides(self) -> Dict[str, Any]:
        merged = dict(self._seed)
        if self.db is not None:
            try:
                merged.update(self.db.all_profiles())
            except Exception:
                pass
        return merged

    def get(self, champion: Dict[str, Any]) -> Dict[str, Any]:
        key = slugify(champion['name'])
        if key in self._cache:
            return self._cache[key]
        derived = build_identity_profile(champion)
        override = self._overrides().get(key)
        if isinstance(override, dict):
            derived.update({k: v for k, v in override.items() if v})
        self._cache[key] = derived
        return derived

    def seed_all(self, champions: List[Dict[str, Any]]) -> None:
        """Pre-build all profiles (used to warm the cache)."""
        for champ in champions:
            self.get(champ)

    def save_override(self, champion_key: str, payload: Dict[str, Any]) -> None:
        if self.db is not None:
            self.db.upsert_profile(champion_key, payload)
        self._cache.pop(champion_key, None)
