"""Background collection of ranked solo queue matches from Riot Match-V5."""

from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from .builds import parse_builds, wants_timeline
from .riot_api import REGIONS, RiotApi, RiotError
from .stats import Match, StatsStore

POSITIONS = {'TOP': 0, 'JUNGLE': 1, 'MIDDLE': 2, 'BOTTOM': 3, 'UTILITY': 4}
APEX = ('challengerleagues', 'grandmasterleagues', 'masterleagues')
TIERS = ['MASTER+', 'DIAMOND', 'EMERALD', 'PLATINUM', 'GOLD', 'SILVER']


def parse_match(payload: dict, region: str, tier: str) -> Optional[Match]:
    """Compact form of a finished 5v5 ranked game, or None for remakes and odd data."""
    info = payload.get('info', {})
    if info.get('queueId') != 420 or info.get('gameDuration', 0) < 300:
        return None
    teams = {100: [0] * 5, 200: [0] * 5}
    blue_win = None
    for p in info.get('participants', []):
        slot = POSITIONS.get(p.get('teamPosition', ''))
        if p.get('gameEndedInEarlySurrender') or slot is None or p.get('teamId') not in teams:
            return None
        teams[p['teamId']][slot] = p['championId']
        if p['teamId'] == 100:
            blue_win = bool(p['win'])
    if blue_win is None or 0 in teams[100] or 0 in teams[200]:
        return None
    bans = tuple(b['championId'] for t in info.get('teams', []) for b in t.get('bans', []) if b.get('championId', -1) > 0)
    return Match(
        match_id=payload['metadata']['matchId'], patch='.'.join(info['gameVersion'].split('.')[:2]),
        region=region, tier=tier, blue=tuple(teams[100]), red=tuple(teams[200]), bans=bans,
        blue_win=blue_win, played=int(info.get('gameCreation', 0) / 1000),
        minutes=info['gameDuration'] // 60,
    )


class Collector:
    def __init__(self, store: StatsStore, on_update: Optional[Callable[[], None]] = None, rebuild_every: float = 45.0):
        self.store = store
        self.on_update = on_update
        self.rebuild_every = rebuild_every
        self.backfill_only = False
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self.error = ''
        self.added = 0
        self.scanned = 0
        self.started_at = 0.0
        self.regions: list[str] = []
        self.tier = ''

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    def status(self) -> dict:
        return {
            'running': self.running, 'stopping': self.running and self._stop.is_set(), 'error': self.error,
            'added': self.added, 'scanned': self.scanned, 'regions': self.regions, 'tier': self.tier,
            'elapsed': round(time.time() - self.started_at) if self.running else 0,
        }

    def start(self, api: RiotApi, patches: set[str], regions: Optional[list[str]] = None,
              tier: str = 'MASTER+', days: int = 21) -> bool:
        with self._lock:
            if self.running:
                return False
            self._stop.clear()
            self.error, self.added, self.scanned = '', 0, 0
            self.started_at, self.tier = time.time(), tier
            self.regions = [r for r in (regions or list(REGIONS)) if r in REGIONS]
            self._threads = [
                threading.Thread(target=self._run, args=(api, r, patches, tier, days), daemon=True, name=f'collect-{r}')
                for r in self.regions
            ]
            for t in self._threads:
                t.start()
            threading.Thread(target=self._refresh_loop, daemon=True, name='collect-refresh').start()
            return True

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout: Optional[float] = None) -> None:
        for t in self._threads:
            t.join(timeout)

    def _refresh_loop(self) -> None:
        seen = -1
        while True:
            alive = self.running
            if self.added != seen:
                seen = self.added
                self.store.rebuild()
                if self.on_update:
                    self.on_update()
            if not alive:
                return
            for _ in range(int(self.rebuild_every)):
                if not self.running:
                    break
                time.sleep(1)

    def _players(self, api: RiotApi, platform: str, tier: str):
        if tier == 'MASTER+':
            for league in APEX:
                data = api.get(platform, f'/lol/league/v4/{league}/by-queue/RANKED_SOLO_5x5', stop=self._stop)
                entries = data.get('entries', [])
                random.shuffle(entries)
                yield from (e['puuid'] for e in entries if e.get('puuid'))
            return
        for page in range(1, 60):
            for division in ('I', 'II', 'III', 'IV'):
                rows = api.get(platform, f'/lol/league/v4/entries/RANKED_SOLO_5x5/{tier}/{division}', {'page': page}, stop=self._stop)
                yield from (e['puuid'] for e in rows if e.get('puuid'))

    def _run(self, api: RiotApi, region: str, patches: set[str], tier: str, days: int) -> None:
        start = int(time.time()) - days * 86400

        def fetch(match_id):
            try:
                payload = api.get(region, f'/lol/match/v5/matches/{match_id}', stop=self._stop)
                match = parse_match(payload, region, tier)
                if not match or match.patch not in patches:
                    return None
                timeline = api.get(region, f'/lol/match/v5/matches/{match_id}/timeline', stop=self._stop) if wants_timeline(match_id) else None
                return match, parse_builds(payload, timeline)
            except RiotError as exc:
                if exc.status in (401, 403):
                    raise
                return None

        try:
            with ThreadPoolExecutor(6) as pool:
                old = [m for m, _ in self.store.missing_builds(region)]
                for at in range(0, len(old), 24):
                    if self._stop.is_set():
                        return
                    self.store.add_builds([row for f in pool.map(fetch, old[at:at + 24]) if f for row in f[1]])
                if self.backfill_only:
                    return
                for platform in REGIONS[region]:
                    for puuid in self._players(api, platform, tier):
                        if self._stop.is_set():
                            return
                        ids = api.get(region, f'/lol/match/v5/matches/by-puuid/{puuid}/ids',
                                      {'queue': 420, 'count': 30, 'startTime': start}, stop=self._stop)
                        fresh = [i for i in ids if i not in self.store.known_ids(ids)]
                        found = [f for f in pool.map(fetch, fresh) if f]
                        added = self.store.add_many([m for m, _ in found])
                        self.store.add_builds([row for _, rows in found for row in rows])
                        with self._lock:
                            self.added += added
                            self.scanned += len(ids)
        except RiotError as exc:
            if not self._stop.is_set():
                self.error = exc.message
                if exc.status in (401, 403):
                    self._stop.set()
