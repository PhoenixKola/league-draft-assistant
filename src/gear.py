"""Items, runes and summoner spells: bundled seed first, refreshed when a new patch arrives."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Optional

import requests

from .config import CACHE_DIR, DD_BASE, RESOURCE_DIR
from .utils import read_json, write_json

SEED = RESOURCE_DIR / 'data' / 'seeds' / 'gear.json'
SHARD_URL = 'https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/'
STARTERS = {1101, 1102, 1103, 3865}


def _plain(text: str) -> str:
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', text or ''))).replace(' .', '.').replace(' ,', ',').strip()


def _short(text: str, limit: int = 150) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0].rstrip('.,') + '…'


def download(version: str) -> dict:
    def get(url):
        resp = requests.get(url, timeout=20)
        resp.raise_for_status()
        return resp.json()
    base = f'{DD_BASE}/cdn/{version}/data/en_US'
    raw, trees, spells = (get(f'{base}/{f}.json') for f in ('item', 'runesReforged', 'summoner'))
    items = {}
    for key, d in raw['data'].items():
        key = int(key)
        if key > 9999 or not d['maps'].get('11'):
            continue
        tags, cost = set(d['tags']), d['gold']['total']
        boots = 'Boots' in tags
        text = _plain(d['description'])
        items[key] = {
            'name': _plain(d['name']), 'gold': cost, 'text': _plain(d.get('plaintext', '')) or _short(text), 'tags': sorted(tags),
            'kind': ('boots' if key not in (1001, 2422) else 'part') if boots else 'full' if cost >= 2000 and 'Consumable' not in tags and not (
                d.get('into') and not d.get('specialRecipe') and cost < 2200) else 'part',
            'base': d.get('specialRecipe') or (int(d['from'][0]) if boots and cost == raw['data'].get((d.get('from') or ['0'])[0], {}).get('gold', {}).get('total') else 0),
            'heal_cut': bool(re.search(r'\bWounds\b', text)),
        }
    for key in [k for k, d in items.items() if d['kind'] == 'boots']:
        for upgrade in map(int, raw['data'][str(key)].get('into') or []):
            if upgrade not in items and str(upgrade) in raw['data']:
                d = raw['data'][str(upgrade)]
                items[upgrade] = {**items[key], 'name': _plain(d['name']), 'text': _short(_plain(d['description'])), 'base': key}
    perks = {p['id']: p for p in get(SHARD_URL + 'perks.json')}
    shard_rows = [s['perks'] for s in get(SHARD_URL + 'perkstyles.json')['styles'][0]['slots'] if s['type'] == 'kStatMod']
    return {
        'version': version, 'items': items,
        'trees': [{'id': t['id'], 'name': t['name'], 'icon': t['icon'], 'rows': [[
            {'id': r['id'], 'name': r['name'], 'icon': r['icon'], 'text': _plain(r['shortDesc'])} for r in s['runes']] for s in t['slots']]} for t in trees],
        'shards': [[{'id': i, 'name': perks[i]['name'], 'icon': 'perk-images/StatMods/' + perks[i]['iconPath'].rsplit('/', 1)[1],
                     'text': _plain(perks[i]['shortDesc'])} for i in row] for row in shard_rows],
        'spells': {int(s['key']): {'name': s['name'], 'icon': s['image']['full'], 'text': _plain(s['description'])} for s in spells['data'].values()},
    }


class Gear:
    def __init__(self, seed: Path = SEED, cache_dir: Path = CACHE_DIR):
        self._cache = Path(cache_dir) / 'gear.json'
        self._load(read_json(self._cache, None) or json.loads(Path(seed).read_text(encoding='utf-8')))

    def _load(self, data: dict) -> None:
        self.version = data['version']
        self.items = {int(k): v for k, v in data['items'].items()}
        self.spells = {int(k): v for k, v in data['spells'].items()}
        self.trees, self.shards = data['trees'], data['shards']
        self.runes = {r['id']: r for t in self.trees for row in t['rows'] for r in row}
        self.runes.update({r['id']: r for row in self.shards for r in row})
        self.runes.update({t['id']: t for t in self.trees})

    def refresh(self, version: str) -> bool:
        if version == self.version:
            return False
        try:
            data = download(version)
        except (requests.RequestException, ValueError, KeyError):
            return False
        write_json(self._cache, data)
        self._load(json.loads(json.dumps(data)))
        return True

    def root(self, item: int) -> int:
        """Upgraded forms count as the item players actually buy, such as Muramana as Manamune."""
        for _ in range(3):
            base = self.items.get(item, {}).get('base')
            if not base:
                break
            item = base
        return item

    def kind(self, item: int) -> str:
        return self.items.get(item, {}).get('kind', '')

    def name(self, item: int) -> str:
        return self.items.get(item, {}).get('name', '')

    def valid_page(self, primary: int, sub: int, perks: list[int]) -> bool:
        """True for a page the client would accept: four primary, two secondary from different rows, three shards."""
        trees = {t['id']: [{r['id'] for r in row} for row in t['rows']] for t in self.trees}
        if primary == sub or primary not in trees or sub not in trees or len(perks) != 9:
            return False
        rows = [next((i for i, row in enumerate(trees[sub]) if i and p in row), 0) for p in perks[4:6]]
        return (all(p in row for p, row in zip(perks[:4], trees[primary])) and 0 not in rows and rows[0] != rows[1]
                and all(p in {r['id'] for r in row} for p, row in zip(perks[6:], self.shards)))

    def icon_url(self, kind: str, key: int) -> Optional[str]:
        if kind == 'item' and key in self.items:
            return f'{DD_BASE}/cdn/{self.version}/img/item/{key}.png'
        if kind == 'spell' and key in self.spells:
            return f"{DD_BASE}/cdn/{self.version}/img/spell/{self.spells[key]['icon']}"
        if kind == 'rune' and key in self.runes:
            return f"{DD_BASE}/cdn/img/{self.runes[key]['icon']}"
        return None
