"""Champion select sync through the local League client.

Never reads player names, so hidden identities stay hidden. The only thing it ever writes is
its own rune page, and only when the user asks for it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import requests
import urllib3

from .config import ROLES

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
PAGE_NAME = 'Draft Assistant'
_POSITIONS = dict(zip(['top', 'jungle', 'middle', 'bottom', 'utility'], ROLES))


def install_dirs() -> list[Path]:
    dirs = []
    if os.getenv('LEAGUE_PATH'):
        dirs.append(Path(os.environ['LEAGUE_PATH']))
    manifest = Path(os.environ.get('PROGRAMDATA', 'C:/ProgramData')) / 'Riot Games' / 'RiotClientInstalls.json'
    try:
        dirs += [Path(p) for p in json.loads(manifest.read_text(encoding='utf-8')).get('associated_client', {}) if 'League of Legends' in p]
    except (OSError, ValueError, AttributeError):
        pass
    return dirs + [Path(f'{d}:/Riot Games/League of Legends') for d in 'CDEF']


def parse_session(session: dict) -> dict:
    """Champion select session to the app's draft shape."""
    me = session.get('localPlayerCellId')
    mine, theirs = session.get('myTeam') or [], session.get('theirTeam') or []
    in_progress, locked = {}, set()
    turn = None
    bans: dict[str, list] = {'ally': [], 'enemy': []}
    for group in session.get('actions') or []:
        for a in group:
            ally = bool(a.get('isAllyAction'))
            if a.get('type') == 'ban' and a.get('completed') and a.get('championId', 0) > 0:
                bans['ally' if ally else 'enemy'].append(a['championId'])
            if a.get('type') == 'pick' and a.get('completed'):
                locked.add(a.get('actorCellId'))
            if a.get('isInProgress') and not a.get('completed'):
                in_progress[a.get('actorCellId')] = a.get('type')
                if a.get('actorCellId') == me:
                    turn = a.get('type')
    side = 'red' if mine and mine[0].get('team') == 2 else 'blue'

    def team(members):
        slots: list[Optional[dict]] = [None] * 5
        for i, m in enumerate(members[:5]):
            role = _POSITIONS.get((m.get('assignedPosition') or '').lower())
            index = ROLES.index(role) if role else i
            if slots[index] is not None:
                index = slots.index(None)
            champ, hover = m.get('championId') or 0, m.get('championPickIntent') or 0
            slots[index] = {
                'champion': champ if champ > 0 else None, 'hover': hover if hover > 0 and champ <= 0 else None,
                'locked': m.get('cellId') in locked, 'role': role, 'acting': in_progress.get(m.get('cellId')),
                'me': m.get('cellId') == me,
            }
        return slots

    ally, enemy = team(mine), team(theirs)
    own = next((s for s in ally if s and s['me']), None)
    timer = session.get('timer') or {}
    pad = lambda xs: (xs + [None] * 5)[:5]
    flip = side == 'red'
    return {
        'side': side, 'role': own['role'] if own else None, 'turn': turn, 'phase': timer.get('phase', ''),
        'timeLeft': round(max(0, timer.get('adjustedTimeLeftInPhase', 0)) / 1000),
        'blue': enemy if flip else ally, 'red': ally if flip else enemy,
        'bans': {'blue': pad(bans['enemy' if flip else 'ally']), 'red': pad(bans['ally' if flip else 'enemy'])},
    }


class LiveClient:
    def __init__(self, dirs: Optional[list[Path]] = None):
        self._dirs = dirs

    def _lockfile(self) -> Optional[list[str]]:
        for d in self._dirs if self._dirs is not None else install_dirs():
            try:
                parts = (d / 'lockfile').read_text().strip().split(':')
                if len(parts) == 5 and parts[2].isdigit():
                    return parts
            except OSError:
                continue
        return None

    def _call(self, method: str, path: str, body: Optional[dict] = None):
        lock = self._lockfile()
        if not lock:
            raise ValueError('Open the League client first.')
        try:
            # Riot's client uses a self-signed local certificate.
            resp = requests.request(method, f'{lock[4]}://127.0.0.1:{int(lock[2])}{path}', auth=('riot', lock[3]), json=body, verify=False, timeout=5)
        except requests.RequestException as exc:
            raise ValueError('The League client did not answer. Try again.') from exc
        if resp.status_code >= 400:
            raise ValueError('The League client refused that. Try again once it has finished loading.')
        return resp.json() if resp.content else None

    def import_runes(self, champion: str, primary: int, sub: int, perks: list[int]) -> None:
        """Replaces only the page this app made before; pages the user made are never touched."""
        old = [p for p in self._call('GET', '/lol-perks/v1/pages') if str(p.get('name', '')).startswith(PAGE_NAME) and p.get('isDeletable')]
        if not old and not self._call('GET', '/lol-perks/v1/inventory').get('canAddCustomPage'):
            raise ValueError('All your rune pages are in use. Delete one in the League client, then try again.')
        for page in old:
            self._call('DELETE', f"/lol-perks/v1/pages/{int(page['id'])}")
        self._call('POST', '/lol-perks/v1/pages', {
            'name': f'{PAGE_NAME}: {champion}', 'primaryStyleId': primary, 'subStyleId': sub, 'selectedPerkIds': perks, 'current': True})

    def recent_games(self) -> list[dict]:
        """The user's own last games: champion, result and start time only."""
        found = self._call('GET', '/lol-match-history/v1/products/lol/current-summoner/matches?begIndex=0&endIndex=9')
        out = []
        for g in ((found or {}).get('games') or {}).get('games') or []:
            players = g.get('participants') or []
            if len(players) == 1 and g.get('gameDuration', 0) >= 300:
                out.append({'champion': players[0].get('championId'), 'win': bool((players[0].get('stats') or {}).get('win')),
                            'started': g.get('gameCreation', 0) / 1000})
        return out

    def poll(self) -> dict:
        lock = self._lockfile()
        if not lock:
            return {'state': 'offline'}
        _, _, port, password, protocol = lock
        try:
            resp = requests.get(
                f'{protocol}://127.0.0.1:{int(port)}/lol-champ-select/v1/session',
                auth=('riot', password), verify=False, timeout=1.5,  # Riot's client uses a self-signed local certificate
            )
        except requests.RequestException:
            return {'state': 'offline'}
        if resp.status_code != 200:
            return {'state': 'idle'}
        return {'state': 'drafting', 'session': parse_session(resp.json())}
