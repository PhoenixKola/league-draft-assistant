"""Rate-limited Riot API client. Limits apply per routing host, so each host gets its own budget."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Optional

import requests

REGIONS = {
    'europe': ['euw1', 'eun1', 'tr1'],
    'americas': ['na1', 'br1', 'la1'],
    'asia': ['kr', 'jp1'],
    'sea': ['vn2', 'tw2', 'oc1'],
}
PLATFORM_ROUTE = {p: r for r, ps in REGIONS.items() for p in ps}
PLATFORM_ROUTE.update({'ru': 'europe', 'la2': 'americas', 'sg2': 'sea', 'ph2': 'sea', 'th2': 'sea'})


class RiotError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


_MESSAGES = {
    400: 'Riot rejected the request.',
    401: 'Riot does not recognise this API key. Paste a new one.',
    403: 'This Riot API key has expired or lacks access. Development keys last 24 hours.',
    404: 'Not found.',
    429: 'Riot rate limit reached. Try again in a moment.',
}


class _Budget:
    """Sliding-window limiter that stays slightly below the published limits."""

    def __init__(self, windows=((18, 1.0), (96, 121.0))):
        self.windows = [(limit, span, deque()) for limit, span in windows]
        self.blocked_until = 0.0
        self.lock = threading.Lock()

    def reserve(self) -> float:
        with self.lock:
            now = time.monotonic()
            wait = max(0.0, self.blocked_until - now)
            for limit, span, hits in self.windows:
                while hits and now - hits[0] >= span:
                    hits.popleft()
                if len(hits) >= limit:
                    wait = max(wait, span - (now - hits[0]))
            if wait <= 0:
                for _, _, hits in self.windows:
                    hits.append(now)
            return wait

    def block(self, seconds: float) -> None:
        with self.lock:
            self.blocked_until = max(self.blocked_until, time.monotonic() + seconds)


class RiotApi:
    def __init__(self, key: str = '', session: Optional[requests.Session] = None):
        self.key = (key or '').strip()
        self._session = session or requests.Session()
        self._budgets: dict[str, _Budget] = {}
        self._lock = threading.Lock()

    def _budget(self, host: str) -> _Budget:
        with self._lock:
            return self._budgets.setdefault(host, _Budget())

    def get(self, host: str, path: str, params: Optional[dict] = None,
            stop: Optional[threading.Event] = None, max_wait: float = 300.0) -> Any:
        budget = self._budget(host)
        deadline = time.monotonic() + max_wait
        failures = 0
        while True:
            wait = budget.reserve()
            if wait > 0:
                if time.monotonic() + wait > deadline:
                    raise RiotError(429, _MESSAGES[429])
                if stop is not None:
                    if stop.wait(min(wait, 2.0)):
                        raise RiotError(0, 'Stopped.')
                else:
                    time.sleep(min(wait, 2.0))
                continue
            try:
                resp = self._session.get(
                    f'https://{host}.api.riotgames.com{path}', params=params,
                    headers={'X-Riot-Token': self.key}, timeout=15,
                )
            except requests.RequestException as exc:
                failures += 1
                if failures >= 3:
                    raise RiotError(0, 'Could not reach Riot. Check your connection.') from exc
                continue
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                budget.block(float(resp.headers.get('Retry-After', 5)))
                continue
            if resp.status_code >= 500:
                failures += 1
                if failures < 3:
                    budget.block(1.5 * failures)
                    continue
            raise RiotError(resp.status_code, _MESSAGES.get(resp.status_code, f'Riot returned an error ({resp.status_code}).'))
