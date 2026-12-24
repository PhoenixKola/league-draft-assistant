"""Champion art served from disk, downloaded once on first use."""

from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import requests

from .champions import Catalog
from .config import BUNDLED_IMAGES, DD_BASE, IMAGE_DIR
from .gear import Gear

_ABILITY = re.compile(r'^[A-Za-z0-9_.\-]+\.png$')


class ImageCache:
    def __init__(self, catalog: Catalog, gear: Gear, root: Path = IMAGE_DIR, bundled: Path = BUNDLED_IMAGES):
        self.gear = gear
        self.catalog, self.root, self.bundled = catalog, Path(root), Path(bundled)
        self._session = requests.Session()

    def champion(self, kind: str, key: int) -> Optional[Path]:
        champ = self.catalog.by_key.get(key)
        if not champ or kind not in ('icon', 'loading', 'splash'):
            return None
        cid, version = champ['id'], self.catalog.version
        url = {
            'icon': f'{DD_BASE}/cdn/{version}/img/champion/{cid}.png',
            'loading': f'{DD_BASE}/cdn/img/champion/loading/{cid}_0.jpg',
            'splash': f'{DD_BASE}/cdn/img/champion/centered/{cid}_0.jpg',
        }[kind]
        found = self._fetch(url, f"{kind}/{key}{'.png' if kind == 'icon' else '.jpg'}")
        return found or (self.champion('loading', key) if kind == 'splash' else None)

    def ability(self, slot: str, filename: str) -> Optional[Path]:
        if not _ABILITY.match(filename) or '..' in filename:
            return None
        folder = 'passive' if slot == 'P' else 'spell'
        return self._fetch(f'{DD_BASE}/cdn/{self.catalog.version}/img/{folder}/{filename}', f'{folder}/{filename}')

    def item(self, kind: str, key: int) -> Optional[Path]:
        url = self.gear.icon_url(kind, key)
        return self._fetch(url, f'{kind}/{key}.png') if url else None

    def prefetch_gear(self) -> None:
        wanted = [('item', i) for i in self.gear.items] + [('rune', i) for i in self.gear.runes] + [('spell', i) for i in self.gear.spells]
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(lambda x: self.item(*x), wanted))

    def _fetch(self, url: str, name: str) -> Optional[Path]:
        for base in (self.root, self.bundled):
            if (base / name).is_file():
                return base / name
        try:
            resp = self._session.get(url, timeout=12)
        except requests.RequestException:
            return None
        if resp.status_code != 200 or not resp.headers.get('content-type', '').startswith('image/'):
            return None
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(f'{target.name}.{threading.get_ident()}.part')
        part.write_bytes(resp.content)
        part.replace(target)
        return target

    def prefetch(self, kinds=('icon', 'loading')) -> None:
        with ThreadPoolExecutor(6) as pool:
            for kind in kinds:
                list(pool.map(lambda k: self.champion(kind, k), list(self.catalog.by_key)))
