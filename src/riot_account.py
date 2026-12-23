"""Riot key handling and import of a player's ranked record."""

from __future__ import annotations

import os
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from dotenv import dotenv_values, set_key

from .config import ENV_FILE, ROLES
from .riot_api import PLATFORM_ROUTE, RiotApi, RiotError

_KEY = re.compile(r'^RGAPI-[0-9a-fA-F\-]{30,50}$')
_POSITIONS = dict(zip(['TOP', 'JUNGLE', 'MIDDLE', 'BOTTOM', 'UTILITY'], ROLES))


def current_key(env_file: Path = ENV_FILE) -> str:
    """Read from the file each time, so editing .env never needs a restart."""
    value = dotenv_values(env_file).get('RIOT_API_KEY') if Path(env_file).exists() else None
    return (value or os.getenv('RIOT_API_KEY', '')).strip()


def save_key(key: str, env_file: Path = ENV_FILE) -> None:
    key = key.strip()
    if not _KEY.match(key):
        raise ValueError('That does not look like a Riot API key. It should start with RGAPI-.')
    Path(env_file).parent.mkdir(parents=True, exist_ok=True)
    Path(env_file).touch()
    set_key(str(env_file), 'RIOT_API_KEY', key, quote_mode='never')


def import_record(api: RiotApi, riot_id: str, platform: str, count: int = 60) -> dict:
    """Games and wins per champion, bucketed by the role actually played."""
    name, _, tag = riot_id.partition('#')
    if not name.strip() or not tag.strip():
        raise ValueError('Enter your full Riot ID, for example Name#EUW.')
    route = PLATFORM_ROUTE.get(platform, 'europe')
    account_route = 'asia' if route == 'sea' else route
    try:
        account = api.get(account_route, f'/riot/account/v1/accounts/by-riot-id/{quote(name.strip())}/{quote(tag.strip())}', max_wait=20)
    except RiotError as exc:
        if exc.status == 404:
            raise ValueError('No player has that Riot ID. Check the name and tag.') from exc
        raise
    puuid = account['puuid']
    ids = api.get(route, f'/lol/match/v5/matches/by-puuid/{puuid}/ids', {'type': 'ranked', 'count': min(count, 90)}, max_wait=20)
    record: dict = defaultdict(lambda: [0, 0, defaultdict(int)])

    def load(match_id):
        return api.get(route, f'/lol/match/v5/matches/{match_id}', max_wait=150)

    scanned = 0
    with ThreadPoolExecutor(8) as pool:
        for payload in pool.map(load, ids):
            info = payload['info']
            me = next((p for p in info['participants'] if p['puuid'] == puuid), None)
            role = _POSITIONS.get(me.get('teamPosition', '')) if me else None
            if not me or not role or me.get('gameEndedInEarlySurrender'):
                continue
            scanned += 1
            row = record[me['championId']]
            row[0] += 1
            row[1] += bool(me['win'])
            row[2][role] += 1
    rows = [(k, max(roles, key=roles.get), g, w) for k, (g, w, roles) in record.items()]
    rows.sort(key=lambda r: -r[2])
    return {'riotId': f"{account.get('gameName', name)}#{account.get('tagLine', tag)}", 'matches': scanned, 'rows': rows}
