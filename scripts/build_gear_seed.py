"""Rebuild data/seeds/gear.json (items, runes, summoner spells) for the newest patch."""

import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import DD_BASE
from src.gear import SEED, download

if __name__ == '__main__':
    data = download(requests.get(f'{DD_BASE}/api/versions.json', timeout=20).json()[0])
    SEED.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(data['version'], len(data['items']), 'items', SEED.stat().st_size // 1024, 'KB')
