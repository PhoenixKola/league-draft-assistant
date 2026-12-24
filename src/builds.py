"""Runes, items, spells and skill order, learned from how real games were played."""

from __future__ import annotations

import zlib
from typing import Optional

POSITIONS = {'TOP': 0, 'JUNGLE': 1, 'MIDDLE': 2, 'BOTTOM': 3, 'UTILITY': 4}
SKILLS = 'QWER'

SCHEMA = """
CREATE TABLE IF NOT EXISTS builds (
    match_id TEXT NOT NULL,
    seat     INTEGER NOT NULL,
    patch    TEXT NOT NULL,
    champion INTEGER NOT NULL,
    role     INTEGER NOT NULL,
    foe      INTEGER NOT NULL,
    win      INTEGER NOT NULL,
    spells   TEXT NOT NULL,
    runes    TEXT NOT NULL,
    items    TEXT NOT NULL,
    start    TEXT,
    path     TEXT,
    skills   TEXT,
    PRIMARY KEY (match_id, seat)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_builds_champion ON builds(champion, role);
"""


def wants_timeline(match_id: str) -> bool:
    """Item and skill order need a second, larger download, so only half of the matches get one."""
    return zlib.crc32(match_id.encode()) % 2 == 0


def _purchases(events: list[dict]) -> dict[int, list[tuple[int, int]]]:
    """What each player bought and kept, as (item, second), with undone purchases removed."""
    out: dict[int, list[tuple[int, int]]] = {}
    for e in events:
        rows = out.setdefault(e.get('participantId', 0), [])
        if e['type'] == 'ITEM_PURCHASED':
            rows.append((e['itemId'], e['timestamp'] // 1000))
        elif e['type'] == 'ITEM_UNDO' and e.get('beforeId'):
            at = next((i for i in range(len(rows) - 1, -1, -1) if rows[i][0] == e['beforeId']), None)
            if at is not None:
                rows.pop(at)
    return out


def parse_builds(payload: dict, timeline: Optional[dict] = None) -> list[tuple]:
    """One row per player. Holds no names or account ids."""
    info, match_id = payload['info'], payload['metadata']['matchId']
    patch = '.'.join(info['gameVersion'].split('.')[:2])
    lanes = {(p['teamId'], POSITIONS.get(p.get('teamPosition', ''))): p['championId'] for p in info['participants']}
    frames = ((timeline or {}).get('info') or {}).get('frames') or []
    events = [e for f in frames for e in f['events']]
    timeline = bool(frames)
    bought = _purchases([e for e in events if e['type'] in ('ITEM_PURCHASED', 'ITEM_UNDO')])
    skills: dict[int, str] = {}
    for e in events:
        if e['type'] == 'SKILL_LEVEL_UP' and e.get('levelUpType') == 'NORMAL' and 1 <= e.get('skillSlot', 0) <= 4:
            skills[e['participantId']] = skills.get(e['participantId'], '') + SKILLS[e['skillSlot'] - 1]
    rows = []
    for index, p in enumerate(info['participants']):
        seat, role = p.get('participantId', index), POSITIONS.get(p.get('teamPosition', ''))
        styles = {s['description']: s for s in p.get('perks', {}).get('styles', [])}
        if role is None or not {'primaryStyle', 'subStyle'} <= styles.keys():
            continue
        main, sub, stat = styles['primaryStyle'], styles['subStyle'], p['perks']['statPerks']
        runes = [main['style'], sub['style'], *(x['perk'] for x in main['selections']), *(x['perk'] for x in sub['selections']),
                 stat['offense'], stat['flex'], stat['defense']]
        if len(runes) != 11:
            continue
        items = [p.get(f'item{i}', 0) for i in range(6)] + [p.get('roleBoundItem', 0)]
        mine = bought.get(seat, [])
        rows.append((
            match_id, seat, patch, p['championId'], role, lanes.get((300 - p['teamId'], role), 0), int(p['win']),
            ','.join(map(str, sorted((p['summoner1Id'], p['summoner2Id'])))), ','.join(map(str, runes)),
            ','.join(str(i) for i in items if i),
            ','.join(str(i) for i, t in mine if t < 75) if timeline else None,
            ','.join(f'{i}:{t // 60}' for i, t in mine if t >= 75) if timeline else None,
            skills.get(seat, '') if timeline else None,
        ))
    return rows
