"""Champion catalogue: bundled seed data first, refreshed from Data Dragon in the background."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Optional

import requests

from .config import CACHE_DIR, DD_BASE, ROLES, SEED_FILE
from .utils import read_json, slugify, write_json

TAG_ROLES = {'Marksman': 'adc', 'Support': 'support', 'Mage': 'mid', 'Assassin': 'mid', 'Fighter': 'top', 'Tank': 'top'}


class Catalog:
    def __init__(self, seed_file: Path = SEED_FILE, cache_dir: Path = CACHE_DIR):
        seed = json.loads(Path(seed_file).read_text(encoding='utf-8'))
        self._version_file = Path(cache_dir) / 'version.json'
        cached = read_json(self._version_file, {}) or {}
        self.version: str = cached.get('version') or seed['version']
        self.rates_patch: str = seed.get('ratesPatch', '')
        self.online: Optional[bool] = None
        self.by_key: dict[int, dict] = {}
        self._names: dict[str, int] = {}
        for key, data in seed['champions'].items():
            self._add(int(key), data)
        for key, data in (cached.get('extra') or {}).items():
            self._add(int(key), data)

    def _add(self, key: int, data: dict) -> None:
        if key in self.by_key:
            return
        champ = {**data, 'key': key}
        self.by_key[key] = champ
        for alias in (champ['name'], champ['id']):
            self._names[slugify(alias)] = key

    @property
    def patch(self) -> str:
        return '.'.join(self.version.split('.')[:2])

    def recent_patches(self) -> set[str]:
        major, minor = (int(x) for x in self.patch.split('.'))
        return {self.patch, f'{major}.{minor - 1}'} if minor > 1 else {self.patch}

    def resolve(self, name) -> Optional[int]:
        """Champion key from a numeric key, display name or internal Riot id."""
        if isinstance(name, int) or (isinstance(name, str) and name.isdigit()):
            return int(name) if int(name) in self.by_key else None
        return self._names.get(slugify(str(name or '')))

    def name(self, key: int) -> str:
        champ = self.by_key.get(key)
        return champ['name'] if champ else 'Unknown'

    def refresh(self) -> bool:
        """Pick up the latest patch and any champion newer than the bundled data."""
        try:
            version = requests.get(f'{DD_BASE}/api/versions.json', timeout=8).json()[0]
            self.online = True
            if version == self.version and self._version_file.exists():
                return False
            listing = requests.get(f'{DD_BASE}/cdn/{version}/data/en_US/champion.json', timeout=12).json()['data']
        except (requests.RequestException, ValueError, KeyError, IndexError):
            self.online = False
            return False
        extra = {}
        for item in listing.values():
            key = int(item['key'])
            if key not in self.by_key:
                extra[str(key)] = self._from_listing(item)
                self._add(key, extra[str(key)])
        self.version = version
        write_json(self._version_file, {'version': version, 'extra': extra})
        return True

    def refresh_async(self) -> None:
        threading.Thread(target=self.refresh, daemon=True, name='catalog-refresh').start()

    def _from_listing(self, item: dict) -> dict:
        """A brand-new champion borrows the average traits of champions with the same class."""
        peers = [c for c in self.by_key.values() if c['tags'][:1] == item['tags'][:1]] or list(self.by_key.values())
        traits = {k: round(sum(c['traits'][k] for c in peers) / len(peers), 2) for k in peers[0]['traits']}
        role = next((TAG_ROLES[t] for t in item['tags'] if t in TAG_ROLES), ROLES[0])
        magic = item['info']['magic'] > item['info']['attack']
        return {
            'id': item['id'], 'name': item['name'], 'title': item['title'], 'tags': item['tags'], 'traits': traits,
            'roleShares': {role: 1.0}, 'damage': 'magic' if magic else 'physical',
            'difficulty': 2, 'playstyle': {}, 'ranged': item['stats']['attackrange'] >= 350,
            'spells': [], 'tips': [], 'against': [],
        }
