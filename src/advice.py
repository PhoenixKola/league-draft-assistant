"""Turns recorded games into a build for one champion in one draft.

Choices come from what high-rank players did. Games against the same lane opponent count
extra, and flexible items are ordered by what the enemy team brings.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Optional

from .champions import Catalog
from .config import ROLES
from .engine import WR, Engine
from .gear import STARTERS, Gear
from .stats import StatsStore

FOE_WEIGHT = 3
MIN_GAMES = 8
HEALERS = {
    'Aatrox', 'Soraka', 'Yuumi', 'Sona', 'Nami', 'Dr. Mundo', 'Warwick', 'Vladimir', 'Sylas', 'Fiddlesticks', 'Swain', 'Briar',
    'Olaf', 'Illaoi', 'Samira', 'Kayn', 'Fiora', 'Trundle', 'Seraphine', 'Senna', 'Taric', 'Milio', 'Nasus', 'Volibear', 'Zac', 'Gwen', 'Lillia',
}
SUPPORT_ITEMS = {3869, 3870, 3871, 3876, 3877}


def _ints(text: Optional[str]) -> list[int]:
    return [int(x) for x in text.split(',') if x] if text else []


class Game:
    __slots__ = ('foe', 'win', 'spells', 'runes', 'items', 'start', 'path', 'skills', 'weight')

    def __init__(self, row: tuple, gear: Gear, foe: Optional[int]):
        self.foe, self.win = row[0], row[1]
        self.spells, self.runes = tuple(_ints(row[2])), _ints(row[3])
        self.items = {gear.root(i) for i in _ints(row[4])}
        self.start = tuple(sorted(i for i in _ints(row[5]) if i not in (3340, 3363, 3364, 2055))) if row[5] is not None else None
        self.path = None
        if row[6] is not None:
            self.path = [(gear.root(int(i)), int(m)) for i, m in (x.split(':') for x in row[6].split(',') if x)]
        self.skills = row[7]
        self.weight = FOE_WEIGHT if foe and self.foe == foe else 1


def _top(counter: Counter):
    return min(counter, key=lambda k: (-counter[k], str(k))) if counter else None


def _tally(games, pick) -> Counter:
    out: Counter = Counter()
    for g in games:
        for value in pick(g):
            out[value] += g.weight
    return out


class Advisor:
    def __init__(self, catalog: Catalog, store: StatsStore, engine: Engine, gear: Gear):
        self.catalog, self.store, self.engine, self.gear = catalog, store, engine, gear
        self._rows: dict = {}

    def clear(self) -> None:
        self._rows = {}

    def _games(self, champion: int, role: str, foe: Optional[int]) -> list[Game]:
        rows = self._rows.get((champion, role))
        if rows is None:
            if len(self._rows) > 60:
                self._rows = {}
            rows = self._rows[(champion, role)] = self.store.build_rows(champion, ROLES.index(role))
        return [Game(r, self.gear, foe) for r in rows]

    def build(self, champion: int, role: str, enemies: dict[str, int]) -> dict:
        foe = enemies.get(role)
        games, asked = self._games(champion, role, foe), role
        if len(games) < MIN_GAMES:
            usual = max(ROLES, key=lambda r: len(self._games(champion, r, None)))
            if len(self._games(champion, usual, None)) > len(games):
                role, games = usual, self._games(champion, usual, foe)
        out = {
            'champion': champion, 'role': asked, 'dataRole': role, 'games': len(games),
            'winRate': round(sum(g.win for g in games) / len(games) * 100, 1) if games else None,
            'ready': len(games) >= MIN_GAMES, 'threats': self._threats(enemies), 'lane': self._lane(champion, asked, foe),
        }
        if not out['ready']:
            return out
        return {**out, 'runes': self._runes(games, foe), 'spells': self._spells(games), 'skills': self._skills(games),
                **self._items(games, role, enemies)}

    # -- runes, spells, skills ----------------------------------------------- #
    def _runes(self, games: list[Game], foe: Optional[int]) -> list[dict]:
        groups: dict = defaultdict(list)
        for g in games:
            groups[(g.runes[2], g.runes[1])].append(g)
        ranked = sorted(groups.items(), key=lambda x: (-sum(g.weight for g in x[1]), x[0]))
        pages, seen = [], set()
        for (keystone, sub), rows in ranked:
            if len(pages) == 3 or (pages and len(rows) < max(3, len(games) * 0.04)):
                break
            if keystone in seen and len(pages) >= 2:
                continue
            best = _top(_tally(rows, lambda g: [tuple(g.runes[6:8])]))
            perks = [keystone, *(_top(_tally(rows, lambda g, i=i: [g.runes[i]])) for i in (3, 4, 5)), *best,
                     *(_top(_tally(rows, lambda g, i=i: [g.runes[i]])) for i in (8, 9, 10))]
            primary = rows[0].runes[0]
            if not self.gear.valid_page(primary, sub, perks):
                continue
            into = [g for g in rows if foe and g.foe == foe]
            seen.add(keystone)
            pages.append({
                'primary': primary, 'sub': sub, 'perks': perks, 'games': len(rows), 'share': round(len(rows) / len(games) * 100),
                'winRate': round(sum(g.win for g in rows) / len(rows) * 100, 1),
                'foeGames': len(into), 'foeWins': sum(g.win for g in into),
            })
        return pages

    @staticmethod
    def _spells(games: list[Game]) -> list[dict]:
        out = []
        for pair, _ in _tally(games, lambda g: [g.spells]).most_common(2):
            rows = [g for g in games if g.spells == pair]
            if not out or len(rows) >= len(games) * 0.08:
                out.append({'ids': list(pair), 'share': round(len(rows) / len(games) * 100), 'winRate': round(sum(g.win for g in rows) / len(rows) * 100, 1)})
        return out

    @staticmethod
    def _skills(games: list[Game]) -> Optional[dict]:
        def order(path: str) -> str:
            basics = [s for s in 'QWE' if s in path]
            fifth = {s: [i for i, x in enumerate(path) if x == s] for s in basics}
            return ''.join(sorted(basics, key=lambda s: (-min(5, len(fifth[s])), fifth[s][-1])))
        known = [g for g in games if g.skills and len(g.skills) >= 9 and len(set(g.skills) - {'R'}) == 3]
        if len(known) < 3:
            return None
        best = _top(_tally(known, lambda g: [order(g.skills)]))
        rows = [g for g in known if order(g.skills) == best]
        first = _top(_tally(rows, lambda g: [g.skills[:3]]))
        levels = None
        if 'R' not in first and sum('R' in g.skills[:5] for g in rows) < len(rows) * 0.2:
            levels = list(first)
            for level in range(4, 19):
                if level in (6, 11, 16):
                    levels.append('R')
                else:
                    levels.append(next(s for s in best if levels.count(s) < min(5, (level + 1) // 2)))
        return {'max': best, 'start': first, 'levels': ''.join(levels) if levels else None,
                'share': round(len(rows) / len(known) * 100), 'games': len(known)}

    # -- items --------------------------------------------------------------- #
    def _items(self, games: list[Game], role: str, enemies: dict[str, int]) -> dict:
        gear = self.gear
        kind = lambda k: lambda g: [i for i in g.items if gear.kind(i) == k]
        timed = [g for g in games if g.path is not None]
        total = len(games)
        share = lambda item: round(sum(item in g.items for g in games) / total * 100)

        starts = _tally([g for g in timed if g.start], lambda g: [g.start])
        start = _top(starts)
        if start and role == 'jungle' and not set(start) & STARTERS:
            start = _top(Counter({k: v for k, v in starts.items() if set(k) & STARTERS})) or start

        orders = []
        for g in timed:
            seen: list[int] = []
            minutes = {}
            for item, minute in g.path:
                if gear.kind(item) == 'full' and item not in seen:
                    seen.append(item)
                    minutes[item] = minute
            orders.append((g, seen, minutes))
        core: list[int] = []
        popular = _tally(games, kind('full'))
        for slot in range(3):
            counts: Counter = Counter()
            for g, seen, _ in orders:
                if len(seen) > slot and seen[slot] not in core:
                    counts[seen[slot]] += g.weight * (3 if seen[:slot] == core else 1)
            if sum(counts.values()) < 6:
                counts = Counter({k: v for k, v in popular.items() if k not in core})
            if counts:
                core.append(_top(counts))
        core_rows = []
        for slot, item in enumerate(core):
            done = [m[seen[slot]] for _, seen, m in orders if len(seen) > slot]
            core_rows.append({'item': item, 'share': share(item), 'minute': round(sum(done) / len(done)) if done else None})

        boots = _tally(games, kind('boots')).most_common(3)
        booted = sum(any(gear.kind(i) == 'boots' for i in g.items) for g in games)
        boot_rows = [{'item': i, 'share': round(sum(i in g.items for g in games) / booted * 100)} for i, _ in boots]
        boot_rows = [b for n, b in enumerate(boot_rows) if n == 0 or b['share'] >= 10]

        flexible = []
        most = max((n for i, n in popular.items() if i not in core), default=1)
        for item, n in popular.items():
            seen_in = sum(item in g.items for g in games)
            if item in core or seen_in < max(2, total * 0.04):
                continue
            need, reason = self._answers(item, enemies)
            flexible.append((n / most + need, {'item': item, 'share': share(item), 'reason': reason}))
        flexible.sort(key=lambda x: (-x[0], x[1]['item']))
        if start and role == 'support' and not set(start) & STARTERS:
            start = (3865, *start)
        support = _top(_tally(games, lambda g: [i for i in g.items if i in SUPPORT_ITEMS])) if role == 'support' else None
        return {
            'start': [{'item': i, 'count': n} for i, n in Counter(start).items()] if start else [],
            'core': core_rows, 'boots': boot_rows, 'situational': [f for _, f in flexible[:6]], 'supportItem': support,
        }

    def _profile(self, enemies: dict[str, int]) -> dict:
        champs = [self.catalog.by_key[k] for k in enemies.values()]
        return {
            'n': len(champs),
            'magic': [c['name'] for c in champs if c['traits']['magic'] > c['traits']['physical'] * 1.3],
            'physical': [c['name'] for c in champs if c['traits']['physical'] > c['traits']['magic'] * 1.3],
            'tanks': [c['name'] for c in champs if c['traits']['frontline'] >= 2.4],
            'healers': [c['name'] for c in champs if c['name'] in HEALERS],
            'control': [c['name'] for c in champs if c['traits']['cc'] >= 2.6],
            'divers': [c['name'] for c in champs if c['traits']['dive'] >= 2.6],
        }

    def _answers(self, item: int, enemies: dict[str, int]) -> tuple[float, str]:
        """How much this enemy team calls for an item, and why."""
        if not enemies:
            return 0.0, ''
        p, d = self._profile(enemies), self.gear.items[item]
        tags, options = set(d['tags']), []
        listed = lambda names: ' and '.join(names[:2])
        if d['heal_cut'] and p['healers']:
            options.append((0.55 + 0.3 * len(p['healers']), f"Cuts healing from {listed(p['healers'])}"))
        if tags & {'ArmorPenetration', 'MagicPenetration'} and p['tanks']:
            options.append((0.3 * len(p['tanks']), f"Gets through {listed(p['tanks'])}"))
        if tags & {'SpellBlock', 'MagicResist'} and 'Armor' not in tags and len(p['magic']) >= 2:
            options.append((0.25 * len(p['magic']), f"{len(p['magic'])} of {p['n']} enemies deal magic damage"))
        if 'Armor' in tags and not tags & {'SpellBlock', 'MagicResist'} and len(p['physical']) >= 2:
            options.append((0.2 * len(p['physical']), f"{len(p['physical'])} of {p['n']} enemies deal physical damage"))
        if 'Tenacity' in tags and len(p['control']) >= 2:
            options.append((0.2 * len(p['control']), f"Helps against control from {listed(p['control'])}"))
        return max(options, default=(0.0, ''))

    def _threats(self, enemies: dict[str, int]) -> list[dict]:
        if not enemies:
            return []
        p, out = self._profile(enemies), []
        names = lambda key: ', '.join(p[key])
        for key, label, enough in (('healers', 'Healing', 1), ('tanks', 'Hard to kill', 1), ('control', 'Crowd control', 1), ('divers', 'Will jump on you', 1)):
            if len(p[key]) >= enough:
                out.append({'label': label, 'text': names(key)})
        if p['n'] >= 2:
            magic, physical = len(p['magic']), len(p['physical'])
            text = 'Mostly magic' if magic >= p['n'] * 0.7 else 'Mostly physical' if physical >= p['n'] * 0.7 else 'Mixed'
            out.append({'label': 'Damage', 'text': f"{text} ({magic} magic, {physical} physical)"})
        return out

    # -- lane ---------------------------------------------------------------- #
    def _lane(self, champion: int, role: str, foe: Optional[int]) -> Optional[dict]:
        if not foe:
            return None
        model, ri = self.engine.model, ROLES.index(role)
        edge, games, wins = model.vs_edge(champion, ri, foe, ri) if self.engine.has_data else (0.0, 0, 0)
        notes = []
        me, them = self.catalog.name(champion), self.catalog.name(foe)
        if self.engine.has_data:
            a, b = model.power_curve(champion), model.power_curve(foe)
            if min(x['games'] for x in a + b) >= 40:
                gap = [a[i]['winRate'] - b[i]['winRate'] for i in range(3)]
                if gap[2] - gap[0] >= 3:
                    notes.append(f'Time is on your side: {me} does better than {them} the longer the game goes.')
                elif gap[0] - gap[2] >= 3:
                    notes.append(f'Press your advantage early: {them} gains on {me} in long games.')
        return {'champion': foe, 'games': games, 'winRate': round(wins / games * 100, 1) if games else None, 'edge': round(edge * WR, 1),
                'notes': notes, 'against': self.catalog.by_key[foe]['against'][:3]}
