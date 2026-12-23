"""Read-only champion select sync through the local League client.

Never writes to the client and never reads player names, so hidden identities stay hidden.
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
