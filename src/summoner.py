"""Summoner / player data import via Riot API (Phase 9).

Optional and fully graceful: if RIOT_API_KEY is missing, every call returns a
structured status the UI can render. The app never blocks or crashes when the
Riot API is unavailable or rate-limited.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

import requests

from .config import DEFAULT_REGION, RIOT_API_KEY, riot_regional_route
from .knowledge import infer_roles

# Map Data Dragon champion key (numeric) -> name is resolved by the caller; here
# we work with championId from match data and translate via a provided lookup.

_QUEUE_RANKED = {420, 440, 400, 430, 450, 700}


class SummonerImporter:
    def __init__(self, api_key: str = RIOT_API_KEY, region: str = DEFAULT_REGION):
        self.api_key = (api_key or '').strip()
        self.region = region
        self.timeout = 10

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> Dict[str, str]:
        return {'X-Riot-Token': self.api_key}

    def _get(self, url: str) -> Optional[requests.Response]:
        try:
            return requests.get(url, headers=self._headers(), timeout=self.timeout)
        except Exception:
            return None

    def fetch_profile(
        self,
        game_name: str,
        tag_line: str,
        champ_id_to_name: Optional[Dict[str, str]] = None,
        match_count: int = 20,
    ) -> Dict[str, Any]:
        """Returns a structured status dict the UI can render directly.

        status: 'no_api_key' | 'invalid_input' | 'not_found' | 'rate_limited'
                | 'error' | 'ok'
        """
        if not self.configured:
            return {'status': 'no_api_key', 'message': 'No Riot API key configured. Add RIOT_API_KEY to .env to enable import.'}
        if not game_name or not tag_line:
            return {'status': 'invalid_input', 'message': 'Enter both a Riot ID game name and tagline (e.g. Name#EUW).'}

        regional = riot_regional_route(self.region)

        acct = self._get(
            f'https://{regional}.api.riotgames.com/riot/account/v1/accounts/by-riot-id/'
            f'{requests.utils.quote(game_name)}/{requests.utils.quote(tag_line)}'
        )
        if acct is None:
            return {'status': 'error', 'message': 'Could not reach the Riot API. Check your connection.'}
        if acct.status_code == 429:
            return {'status': 'rate_limited', 'message': 'Riot API rate limit hit. Try again shortly.'}
        if acct.status_code == 404:
            return {'status': 'not_found', 'message': f'Riot ID {game_name}#{tag_line} not found.'}
        if acct.status_code != 200:
            return {'status': 'error', 'message': f'Riot API error ({acct.status_code}).'}

        puuid = acct.json().get('puuid')
        if not puuid:
            return {'status': 'error', 'message': 'Riot account lookup returned no PUUID.'}

        ids_resp = self._get(
            f'https://{regional}.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids'
            f'?start=0&count={max(1, min(match_count, 50))}'
        )
        if ids_resp is None or ids_resp.status_code != 200:
            return {'status': 'error', 'message': 'Could not fetch recent matches.', 'puuid': puuid}

        match_ids = ids_resp.json() or []
        champ_counter: Counter = Counter()
        role_counter: Counter = Counter()

        for match_id in match_ids:
            m = self._get(f'https://{regional}.api.riotgames.com/lol/match/v5/matches/{match_id}')
            if m is None or m.status_code != 200:
                continue
            info = m.json().get('info', {})
            for participant in info.get('participants', []):
                if participant.get('puuid') != puuid:
                    continue
                champ_name = participant.get('championName', '')
                if champ_name:
                    champ_counter[champ_name] += 1
                pos = (participant.get('teamPosition') or '').lower()
                role_counter[_normalize_position(pos)] += 1

        most_played = [{'champion': c, 'games': n} for c, n in champ_counter.most_common(15)]
        comfort_by_role = _bucket_comfort_by_role(champ_counter)

        return {
            'status': 'ok',
            'riotId': f'{game_name}#{tag_line}',
            'puuid': puuid,
            'matchesScanned': len(match_ids),
            'mostPlayed': most_played,
            'roleTendencies': dict(role_counter),
            'comfortByRole': comfort_by_role,
        }


def _normalize_position(pos: str) -> str:
    return {
        'top': 'top', 'jungle': 'jungle', 'middle': 'mid', 'mid': 'mid',
        'bottom': 'adc', 'utility': 'support', 'support': 'support',
    }.get(pos, pos or 'unknown')


def _bucket_comfort_by_role(champ_counter: Counter) -> Dict[str, List[str]]:
    """Infer a suggested champion-pool grouping from most-played champions."""
    buckets: Dict[str, List[str]] = {}
    for champ, _games in champ_counter.most_common(20):
        roles = infer_roles(champ, [])
        primary = roles[0] if roles else 'mid'
        buckets.setdefault(primary, [])
        if champ not in buckets[primary] and len(buckets[primary]) < 5:
            buckets[primary].append(champ)
    return buckets
