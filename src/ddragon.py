"""Data Dragon client = PatchDataService + ChampionDataService (Phase 2).

- Resolves the best available patch (prefers TARGET_PATCH, falls back to latest
  published, then cached, never crashing offline).
- Loads champion data, caching JSON per patch version.
- Recomputes derived roles/profiles on load so cached files always reflect the
  current knowledge layer (decouples profiles from cache freshness).
- Caches champion icon URLs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

import requests

from .config import (
    CACHE_DIR,
    DDRAGON_CHAMPION_ICON_URL,
    DDRAGON_CHAMPION_LIST_URL,
    DDRAGON_SPLASH_URL,
    DDRAGON_VERSIONS_URL,
    DEFAULT_LOCALE,
    TARGET_PATCH,
)
from .knowledge import build_profile, infer_roles
from .utils import read_json, write_json


def _version_key(version: str) -> tuple:
    parts = []
    for part in version.split('.'):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


class DataDragonClient:
    def __init__(self, locale: str = DEFAULT_LOCALE, timeout: int = 12):
        self.locale = locale
        self.timeout = timeout
        self.version: str = 'unknown'
        self.all_versions: List[str] = []
        self.patch_warning: Optional[str] = None
        self.offline: bool = False
        self._icon_url_cache: Dict[str, str] = {}

    # -- PatchDataService --------------------------------------------------- #
    def get_best_version(self) -> str:
        self.patch_warning = None
        self.offline = False
        try:
            response = requests.get(DDRAGON_VERSIONS_URL, timeout=self.timeout)
            response.raise_for_status()
            self.all_versions = response.json() or []
        except Exception:
            self.all_versions = []

        if self.all_versions:
            target = TARGET_PATCH.strip() if TARGET_PATCH else ''
            if target:
                for v in self.all_versions:
                    if v.startswith(target):
                        return v
                self.patch_warning = (
                    f"Target patch {target} is not published by Data Dragon yet. "
                    f"Loaded latest available: {self.all_versions[0]}."
                )
            return self.all_versions[0]

        # Offline: use newest cached patch.
        cached = sorted(
            CACHE_DIR.glob(f'champions_*_{self.locale}.json'),
            key=lambda p: _version_key(p.stem.replace('champions_', '').replace(f'_{self.locale}', '')),
            reverse=True,
        )
        if cached:
            name = cached[0].stem
            version = name.replace('champions_', '').replace(f'_{self.locale}', '')
            self.patch_warning = f"Offline mode. Using cached patch {version}."
            self.offline = True
            return version
        raise RuntimeError('No Data Dragon version available and no cache exists.')

    def _cache_file(self, version: str) -> Path:
        return CACHE_DIR / f'champions_{version}_{self.locale}.json'

    # -- ChampionDataService ------------------------------------------------ #
    def champion_icon_url(self, champion_id: str) -> str:
        cached = self._icon_url_cache.get(champion_id)
        if cached:
            return cached
        url = DDRAGON_CHAMPION_ICON_URL.format(version=self.version, champion_id=champion_id)
        self._icon_url_cache[champion_id] = url
        return url

    def champion_splash_url(self, champion_id: str) -> str:
        return DDRAGON_SPLASH_URL.format(champion_id=champion_id)

    def _normalize(self, raw_champions: Dict) -> List[Dict]:
        champions = []
        for item in raw_champions.values():
            name = item['name']
            tags = item.get('tags', [])
            champions.append({
                'id': item['id'],
                'key': item.get('key', ''),
                'name': name,
                'title': item.get('title', ''),
                'tags': tags,
                'roles': infer_roles(name, tags),
                'profile': build_profile(name, tags),
            })
        champions.sort(key=lambda c: c['name'])
        return champions

    def _rehydrate(self, cached: List[Dict]) -> List[Dict]:
        """Recompute roles/profile from cached id/name/tags using current knowledge."""
        out = []
        for item in cached:
            name = item.get('name')
            if not name:
                continue
            tags = item.get('tags', [])
            out.append({
                'id': item.get('id', name.replace(' ', '')),
                'key': item.get('key', ''),
                'name': name,
                'title': item.get('title', ''),
                'tags': tags,
                'roles': infer_roles(name, tags),
                'profile': build_profile(name, tags),
            })
        out.sort(key=lambda c: c['name'])
        return out

    def load_champions(self, force_refresh: bool = False) -> List[Dict]:
        self._icon_url_cache.clear()
        version = self.get_best_version()
        self.version = version
        cache_file = self._cache_file(version)

        if cache_file.exists() and not force_refresh:
            cached = read_json(cache_file, [])
            if cached:
                return self._rehydrate(cached)

        try:
            response = requests.get(
                DDRAGON_CHAMPION_LIST_URL.format(version=version, locale=self.locale),
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
            raw_champions = payload.get('data', {})
        except Exception:
            self.offline = True
            if cache_file.exists():
                return self._rehydrate(read_json(cache_file, []))
            cached = sorted(CACHE_DIR.glob(f'champions_*_{self.locale}.json'), reverse=True)
            if cached:
                return self._rehydrate(read_json(cached[0], []))
            return []

        champions = self._normalize(raw_champions)
        write_json(cache_file, champions)
        return champions
