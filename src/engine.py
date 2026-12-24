"""Draft analysis: role assignment, composition, pick and ban suggestions.

Scores start at 50 and move by named, signed factors, so every number shown in the UI can be
explained. Statistical factors come from collected matches; trait factors fill in where games
are missing and fade out as evidence grows.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import permutations
from typing import Optional

from .champions import Catalog
from .config import ROLES
from .stats import Model, sigmoid
from .utils import clamp

TRAITS = ['magic', 'physical', 'frontline', 'cc', 'engage', 'peel', 'dive', 'poke', 'scaling', 'early', 'pick']
TARGETS = {'frontline': 4.2, 'engage': 5.0, 'cc': 7.6, 'peel': 3.2, 'magic': 4.0, 'physical': 4.0}
NEED_TEXT = {
    'frontline': 'frontline', 'engage': 'engage', 'cc': 'crowd control', 'peel': 'peel',
    'magic': 'magic damage', 'physical': 'physical damage',
}
INTENTS = {
    'balanced': ('Balanced', {}),
    'early': ('Snowball early', {'early': 1.0, 'dive': 0.6}),
    'scaling': ('Scale late', {'scaling': 1.2, 'peel': 0.4}),
    'engage': ('Hard engage', {'engage': 1.0, 'frontline': 0.5, 'cc': 0.4}),
    'poke': ('Poke and siege', {'poke': 1.3}),
    'protect': ('Protect the carry', {'peel': 1.1, 'cc': 0.4}),
}
PAIRS = {
    ('Yasuo', 'Malphite'): 3.5, ('Yasuo', 'Rell'): 2.5, ('Yasuo', 'Rakan'): 2.3, ('Yasuo', 'Gragas'): 2.2,
    ('Yasuo', 'Diana'): 2.2, ('Samira', 'Rell'): 2.7, ('Samira', 'Nautilus'): 2.6, ('Samira', 'Alistar'): 2.5,
    ('Samira', 'Rakan'): 2.4, ("Kai'Sa", 'Rell'): 2.4, ("Kai'Sa", 'Leona'): 2.3, ("Kai'Sa", 'Nautilus'): 2.3,
    ('Xayah', 'Rakan'): 3.0, ('Lucian', 'Nami'): 3.0, ('Lucian', 'Milio'): 2.4, ("Kog'Maw", 'Lulu'): 3.3,
    ("Kog'Maw", 'Milio'): 3.1, ('Jinx', 'Thresh'): 2.1, ('Jinx', 'Lulu'): 2.0, ('Jinx', 'Milio'): 2.1,
    ('Zeri', 'Lulu'): 2.4, ('Zeri', 'Yuumi'): 2.0, ('Zeri', 'Renata Glasc'): 1.7, ('Draven', 'Blitzcrank'): 2.7,
    ('Draven', 'Nautilus'): 2.3, ('Orianna', 'Jarvan IV'): 3.1, ('Orianna', 'Malphite'): 2.6,
    ('Orianna', 'Nocturne'): 2.0, ('Miss Fortune', 'Amumu'): 2.6, ('Miss Fortune', 'Leona'): 1.8,
    ('Miss Fortune', 'Rell'): 2.0, ('Brand', 'Amumu'): 2.2, ('Brand', 'Maokai'): 1.8, ('Azir', 'Maokai'): 1.7,
    ('Caitlyn', 'Lux'): 2.7, ('Caitlyn', 'Morgana'): 2.2, ('Jhin', 'Xerath'): 2.4, ('Jhin', 'Karma'): 1.8,
}

WR = 25.0          # log-odds to win-rate points, close to 50%
POINTS_PER_WR = 3  # score points per win-rate point
MIN_DATA = 1000    # matches needed before statistics are shown at all


@dataclass
class Pick:
    champion: int
    role: Optional[str] = None


@dataclass
class DraftInput:
    side: str = 'blue'
    role: str = 'mid'
    blue: list[Pick] = field(default_factory=list)
    red: list[Pick] = field(default_factory=list)
    bans: list[int] = field(default_factory=list)
    unavailable: list[int] = field(default_factory=list)
    intent: str = 'balanced'
    open_roles: bool = False   # tournament: suggest for every open role
    acting: Optional[str] = None  # whose picks to suggest; defaults to the user's side


@dataclass
class Player:
    pool: dict[str, set[int]] = field(default_factory=dict)
    personal: dict[int, tuple[int, int]] = field(default_factory=dict)  # champion -> (games, wins)
    comfort: float = 0.5


class Engine:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.model = Model()
        self._averages: dict[str, dict[str, float]] = {}
        self._pairs = {}
        for (a, b), value in PAIRS.items():
            ka, kb = catalog.resolve(a), catalog.resolve(b)
            if ka and kb:
                self._pairs[frozenset((ka, kb))] = value
        self.set_model(Model())

    def set_model(self, model: Model) -> None:
        self.model = model
        self._shares = {}
        for key, champ in self.catalog.by_key.items():
            seed, prior = champ['roleShares'], 40.0
            counts = [model.games(key, i) + prior * seed.get(r, 0.0) for i, r in enumerate(ROLES)]
            total = sum(counts)
            self._shares[key] = {r: counts[i] / total for i, r in enumerate(ROLES)} if total else {'mid': 1.0}
        self._averages = {}
        for r in ROLES:
            weights = {k: self._shares[k].get(r, 0.0) for k in self.catalog.by_key}
            total = sum(weights.values()) or 1.0
            self._averages[r] = {
                t: sum(w * self.catalog.by_key[k]['traits'][t] for k, w in weights.items()) / total for t in TRAITS}

    @property
    def has_data(self) -> bool:
        return self.model.matches >= MIN_DATA

    # -- roles --------------------------------------------------------------- #
    def shares(self, key: int) -> dict[str, float]:
        return self._shares.get(key) or {}

    def roles(self, key: int) -> list[str]:
        ranked = sorted(((s, r) for r, s in self.shares(key).items() if s >= 0.08), reverse=True)
        return [r for _, r in ranked] or ['mid']

    def assign(self, picks: list[Pick]) -> list[str]:
        """Most plausible role for each pick; roles set by the user are kept."""
        fixed = {p.role for p in picks if p.role}
        free = [i for i, p in enumerate(picks) if not p.role]
        open_roles = [r for r in ROLES if r not in fixed]
        best, best_score = (), -math.inf
        for combo in permutations(open_roles, len(free)):
            score = sum(math.log(self.shares(picks[i].champion).get(r, 0.0) + 0.004) for i, r in zip(free, combo))
            if score > best_score:
                best, best_score = combo, score
        out = [p.role or '' for p in picks]
        for i, r in zip(free, best):
            out[i] = r
        return out

    # -- composition --------------------------------------------------------- #
    def composition(self, team: dict[str, int]) -> dict:
        """Team profile projected to five players by filling open roles with typical champions."""
        totals = {t: sum(self.catalog.by_key[k]['traits'][t] for k in team.values()) for t in TRAITS}
        projected = {t: totals[t] + sum(self._averages[r][t] for r in ROLES if r not in team) for t in TRAITS}
        gaps = {t: max(0.0, goal - projected[t]) for t, goal in TARGETS.items()}
        damage = (totals['magic'] + totals['physical']) or 1.0
        n = len(team)
        tags, warnings = [], []
        if n >= 2:
            styles = {
                'Dive': projected['dive'] / 5.4, 'Poke': projected['poke'] / 6.6,
                'Hard engage': projected['engage'] / 8.0, 'Protect the carry': projected['peel'] / 6.0,
                'Pick': projected['pick'] / 5.6, 'Scaling': projected['scaling'] / 9.4,
                'Early pressure': projected['early'] / 10.2,
            }
            tags = [s for s, v in sorted(styles.items(), key=lambda x: -x[1]) if v >= 1.0][:2] or ['Balanced']
            for t, text in (('frontline', 'Thin frontline'), ('engage', 'Hard to start fights'),
                            ('cc', 'Light on crowd control'), ('peel', 'Little peel for carries')):
                if gaps[t] > TARGETS[t] * 0.18:
                    warnings.append(text)
            if n >= 3 and totals['magic'] / damage < 0.2:
                warnings.append('Almost all physical damage')
            if n >= 3 and totals['physical'] / damage < 0.2:
                warnings.append('Almost all magic damage')
        return {
            'totals': {t: round(v, 2) for t, v in totals.items()},
            'projected': {t: round(v, 2) for t, v in projected.items()},
            'gaps': {t: round(v, 2) for t, v in gaps.items() if v > 0.25},
            'magicShare': round(totals['magic'] / damage * 100) if team else 50,
            'tags': tags, 'warnings': warnings, 'picks': n,
        }

    # -- candidate scoring --------------------------------------------------- #
    def _score(self, key: int, role: str, ally: dict, enemy: dict, comp: dict, enemy_comp: dict,
               intent: str, player: Optional[Player]) -> dict:
        champ, traits, model = self.catalog.by_key[key], self.catalog.by_key[key]['traits'], self.model
        ri = ROLES.index(role)
        factors, reasons, risks = [], [], []
        data = self.has_data

        def add(name: str, label: str, points: float, detail: str) -> float:
            points = round(points, 1)
            if points:
                factors.append({'key': name, 'label': label, 'points': points, 'detail': detail})
            return points

        base_games = model.games(key, ri) if data else 0
        meta = 0.0
        if base_games:
            n, w = model.base[(key, ri)]
            meta = model.base_logit(key, ri) * WR
            add('meta', 'Patch strength', clamp(meta * POINTS_PER_WR, -12, 12), f'{w / n * 100:.1f}% win rate over {n:,} games')
            if meta >= 1.2 and n >= 150:
                reasons.append((meta * 2, f'Winning {w / n * 100:.1f}% of {n:,} games'))
            elif meta <= -1.5:
                risks.append(f'Winning only {w / n * 100:.1f}% of {n:,} games')

        lane_games, lane_edge = 0, 0.0
        foe = enemy.get(role)
        if foe:
            foe_name = self.catalog.name(foe)
            if data:
                edge, lane_games, lane_wins = model.vs_edge(key, ri, foe, ri)
                lane_edge = edge * WR
                if lane_games:
                    wr = lane_wins / lane_games * 100
                    add('lane', f'Lane vs {foe_name}', clamp(lane_edge * POINTS_PER_WR * 1.4, -18, 18),
                        f'Won {lane_wins} of {lane_games} games, adjusted for sample size')
                    if abs(lane_edge) >= 0.8 and lane_games < 20:
                        text = f'{"Ahead of" if lane_edge > 0 else "Behind"} {foe_name} so far: won {lane_wins} of {lane_games} games'
                        if lane_edge > 0:
                            reasons.append((1.8, text))
                        else:
                            risks.append(text)
                    elif lane_edge >= 0.8:
                        reasons.append((9 + lane_edge, f'Beats {foe_name}: {wr:.0f}% over {lane_games} games'))
                    elif lane_edge <= -0.8:
                        risks.append(f'Loses to {foe_name}: {wr:.0f}% over {lane_games} games')
            trust = 1 - lane_games / (lane_games + 80)
            style = self._style_edge(traits, self.catalog.by_key[foe]['traits']) * trust
            if add('style', f'Style into {foe_name}', clamp(style * 2.2, -6, 6), 'Estimated from both kits') >= 2.5:
                reasons.append((2, f'Kit lines up well into {foe_name}'))

        team_edge, team_games = 0.0, 0
        for r, k in enemy.items():
            if r != role and data:
                edge, n, _ = model.vs_edge(key, ri, k, ROLES.index(r))
                team_edge, team_games = team_edge + edge * WR, team_games + n
        if team_games:
            add('enemies', 'Into the rest of their team', clamp(team_edge * POINTS_PER_WR, -9, 9), f'{team_games:,} games against these champions')

        duo_edge, duo_games, best_duo = 0.0, 0, (0.0, 0)
        for r, k in ally.items():
            edge, n, _ = model.duo_edge(key, ri, k, ROLES.index(r)) if data else (0.0, 0, 0)
            known = self._pairs.get(frozenset((key, k)), 0.0) * 0.45 * (1 - n / (n + 250))
            value = edge * WR + known
            duo_edge, duo_games = duo_edge + value, duo_games + n
            if value > best_duo[0]:
                best_duo = (value, k)
        if duo_edge:
            add('synergy', 'Synergy with your team', clamp(duo_edge * POINTS_PER_WR, -9, 11),
                f'{duo_games:,} games together' if duo_games else 'Known combination')
        if best_duo[0] >= 0.7:
            reasons.append((3 + best_duo[0], f'Pairs well with {self.catalog.name(best_duo[1])}'))

        fill, filled = 0.0, []
        avg = self._averages[role]
        for t, gap in comp['gaps'].items():
            gain = clamp(traits[t] - avg[t], -1.5, gap)
            fill += gain * (1.5 if t in ('frontline', 'engage') else 1.1)
            if gain >= 0.5:
                filled.append(NEED_TEXT[t])
        if len(ally) >= 1:
            add('comp', 'Fits your composition', clamp(fill * 2.4, -7, 12), f"Adds {', '.join(filled[:2])}" if filled else 'Compared with a typical pick for this role')
            if filled and fill > 1:
                reasons.append((2 + fill, f"Adds the {' and '.join(filled[:2])} you need"))
        if len(ally) >= 2:
            share = comp['magicShare'] / 100
            lean = (traits['magic'] - traits['physical']) / ((traits['magic'] + traits['physical']) or 1)
            balance = (0.5 - share) * 2 * lean
            add('damage', 'Damage mix', clamp(balance * 7, -7, 7), f"Team is {comp['magicShare']}% magic so far")
            if balance < -0.55:
                risks.append('Makes your damage easier to itemise against')

        if enemy_comp['picks'] >= 2:
            p = enemy_comp['projected']
            answer = 0.0
            if p['dive'] > 6.2:
                answer += (traits['peel'] + traits['cc'] * 0.6 - 2.0)
            if p['poke'] > 7.4:
                answer += (traits['engage'] + traits['dive'] * 0.5 - 1.8)
            if p['frontline'] > 7.4:
                answer += (traits['scaling'] - 1.6)
            add('answer', 'Answers their style', clamp(answer * 1.6, -4, 6), 'Based on the enemy composition')

        intent_label, weights = INTENTS.get(intent, INTENTS['balanced'])
        if weights:
            fit = sum((traits[t] - avg[t]) * w for t, w in weights.items())
            add('intent', f'Plan: {intent_label}', clamp(fit * 3, -8, 10), 'Compared with a typical pick for this role')
            if fit > 1:
                reasons.append((1.5 + fit, f'Suits your plan: {intent_label.lower()}'))

        if not foe:
            safety = self._blind_safety(key, ri)
            if safety is not None:
                add('blind', 'Safe to pick early', clamp(safety * 3, -5, 5), 'How badly its worst lanes go')
                if safety >= 0.6:
                    reasons.append((1.5, 'Few bad lanes, safe to pick early'))
                elif safety <= -0.9:
                    risks.append('Has punishing counters if picked early')

        in_pool, personal = False, None
        if player:
            in_pool = key in player.pool.get(role, set())
            personal = player.personal.get(key)
            comfort = 0.0
            detail = 'In your champion pool' if in_pool else 'From your recent ranked games'
            if in_pool:
                comfort += 8
            if personal:
                n, w = personal
                comfort += min(4, n * 0.4) + ((w + 10) / (n + 20) - 0.5) * 30
                detail += f': {w}W {n - w}L recently'
            if add('comfort', 'Your comfort', clamp(comfort * player.comfort, -4, 10), detail) >= 2 and in_pool:
                reasons.append((2.2, 'One of your champions'))

        share = self.shares(key).get(role, 0.0)
        if share < 0.25:
            add('role', 'Uncommon in this role', -8 * (1 - share / 0.25), f'{share * 100:.0f}% of its games')

        score = int(round(clamp(50 + sum(f['points'] for f in factors), 1, 99)))
        reasons.sort(reverse=True)
        kind = self._kind(factors, lane_games, lane_edge, meta, base_games, in_pool)
        if base_games >= 300 and (not foe or lane_games >= 60):
            confidence = 'high'
        elif base_games >= 80:
            confidence = 'medium'
        else:
            confidence = 'low'
        if not reasons:
            top = max(factors, key=lambda f: f['points'], default=None)
            reasons = [(0, f"{top['label']}: {top['detail'][0].lower()}{top['detail'][1:]}" if top and top['points'] >= 1.5
                        else f'Solid {role} pick for this draft')]
        return {
            'champion': key, 'role': role, 'score': score, 'kind': kind, 'confidence': confidence,
            'factors': sorted(factors, key=lambda f: -abs(f['points'])),
            'reasons': [t for _, t in reasons][:3],
            'risks': risks[:2], 'inPool': in_pool, 'games': base_games, 'laneGames': lane_games,
            'personal': {'games': personal[0], 'wins': personal[1]} if personal else None,
        }

    @staticmethod
    def _kind(factors, lane_games, lane_edge, meta, base_games, in_pool) -> str:
        points = {f['key']: f['points'] for f in factors}
        if lane_games >= 40 and lane_edge >= 1.0:
            return 'counter'
        best = max(points, key=lambda k: points[k], default='')
        if points.get(best, 0) < 2:
            return 'safe'
        return {'meta': 'meta', 'synergy': 'synergy', 'comp': 'comp', 'damage': 'comp', 'answer': 'comp',
                'intent': 'comp', 'comfort': 'comfort', 'lane': 'lane', 'style': 'lane', 'enemies': 'lane'}.get(best, 'safe')

    @staticmethod
    def _style_edge(a: dict, b: dict) -> float:
        def threat(x, y):
            return (max(0, x['dive'] - 1.5) * max(0, 2.2 - y['peel'] * 0.5 - y['frontline'] * 0.5 - y['cc'] * 0.35)
                    + max(0, x['poke'] - 1.5) * max(0, 1.6 - y['dive'] * 0.5 - y['engage'] * 0.3)
                    + max(0, x['early'] - 1.4) * max(0, y['scaling'] - 1.6) * 0.8)
        return threat(a, b) - threat(b, a)

    def _blind_safety(self, key: int, ri: int) -> Optional[float]:
        if not self.has_data:
            return None
        lanes = [(e * WR, n) for foe in self.catalog.by_key for e, n, _ in [self.model.vs_edge(key, ri, foe, ri)] if n >= 8]
        if len(lanes) < 6:
            return None
        worst = sorted(e for e, _ in lanes)[:max(3, len(lanes) // 4)]
        return 0.9 + sum(worst) / len(worst)

    # -- public analysis ----------------------------------------------------- #
    def suggest(self, d: DraftInput, side: str, roles: list[str], player: Optional[Player], limit: int,
                teams: dict[str, dict[str, int]]) -> list[dict]:
        ally_all, enemy = teams[side], teams['red' if side == 'blue' else 'blue']
        taken = {p.champion for p in d.blue + d.red} | set(d.bans) | set(d.unavailable)
        results: dict[int, dict] = {}
        for role in roles:
            ally = {r: k for r, k in ally_all.items() if r != role}
            comp, enemy_comp = self.composition(ally), self.composition(enemy)
            for key in self.catalog.by_key:
                pooled = bool(player and key in player.pool.get(role, set()))
                if key in taken or (self.shares(key).get(role, 0.0) < 0.05 and not pooled):
                    continue
                rec = self._score(key, role, ally, enemy, comp, enemy_comp, d.intent, player)
                if key not in results or rec['score'] > results[key]['score']:
                    results[key] = rec
        exact = lambda r: (r['score'], sum(f['points'] for f in r['factors']), -r['champion'])
        return sorted(results.values(), key=exact, reverse=True)[:limit]

    def bans(self, d: DraftInput, player: Player, teams: dict, limit: int = 6) -> list[dict]:
        """Champions that would hurt this draft most, weighted by how often they show up."""
        enemy_side = 'red' if d.side == 'blue' else 'blue'
        mine, theirs = teams[d.side], teams[enemy_side]
        taken = {p.champion for p in d.blue + d.red} | set(d.bans) | set(d.unavailable)
        my_lane = mine.get(d.role)
        pool = [my_lane] if my_lane else sorted(player.pool.get(d.role, set()))
        comp = self.composition(theirs)
        out: dict[int, dict] = {}
        for role in (r for r in ROLES if r not in theirs):
            ri, own_lane = ROLES.index(role), role == d.role and not d.open_roles
            for key in self.catalog.by_key:
                share = self.shares(key).get(role, 0.0)
                if key in taken or key in player.pool.get(d.role, set()) or share < 0.2:
                    continue
                reasons, score = [], 40.0
                n = self.model.games(key, ri) if self.has_data else 0
                presence = 0.0
                if n:
                    presence = n / self.model.matches
                    meta = self.model.base_logit(key, ri) * WR
                    score += clamp(meta * 4, -14, 18) + min(12, presence * 45)
                    if meta >= 1.0 and n >= 150:
                        w = self.model.base[(key, ri)][1]
                        reasons.append((meta, f'Winning {w / n * 100:.1f}% and in {presence * 100:.0f}% of games'))
                    elif presence > 0.18:
                        reasons.append((presence * 3, f'In {presence * 100:.0f}% of games'))
                else:
                    score += 4 * share
                hurt, losing = 0.0, []
                if own_lane:
                    for k in pool:
                        edge, games, _ = self.model.vs_edge(key, ri, k, ri) if self.has_data else (0, 0, 0)
                        style = self._style_edge(self.catalog.by_key[key]['traits'], self.catalog.by_key[k]['traits'])
                        value = edge * WR + style * 0.5 * (1 - games / (games + 80))
                        hurt += value
                        if value >= 0.5:
                            losing.append(self.catalog.name(k))
                    score += clamp(hurt / max(1, len(pool)) * 7, -8, 20) + 4
                    if losing:
                        reasons.append((3 + len(losing), f"Hard lane for your {' and '.join(losing[:2])}"))
                elif self.has_data:
                    for r, k in mine.items():
                        edge, _, _ = self.model.vs_edge(key, ri, k, ROLES.index(r))
                        hurt += edge * WR
                    score += clamp(hurt * 3, -6, 12)
                    if hurt >= 0.8:
                        reasons.append((2 + hurt, 'Performs well into your team'))
                gain = sum(min(gap, max(0, self.catalog.by_key[key]['traits'][t] - self._averages[role][t])) for t, gap in comp['gaps'].items())
                if theirs and gain > 0.8:
                    score += min(8, gain * 3)
                    reasons.append((1 + gain, 'Fixes a gap in their composition'))
                reasons.sort(reverse=True)
                rec = {'champion': key, 'role': role, 'score': int(round(clamp(score, 1, 99))),
                       'reasons': [t for _, t in reasons][:2] or [f'Common {role} pick'],
                       'presence': round(presence * 100, 1), 'games': n}
                if key not in out or rec['score'] > out[key]['score']:
                    out[key] = rec
        return sorted(out.values(), key=lambda r: (r['score'], r['presence'], -r['champion']), reverse=True)[:limit]

    def analyze(self, d: DraftInput, player: Player, limit: int = 12) -> dict:
        known = lambda picks: [p for p in picks if p.champion in self.catalog.by_key]
        d.blue, d.red = known(d.blue), known(d.red)
        roles = {'blue': self.assign(d.blue), 'red': self.assign(d.red)}
        teams = {s: dict(zip(roles[s], [p.champion for p in getattr(d, s)])) for s in ('blue', 'red')}
        acting = d.acting or d.side
        mine = acting == d.side
        targets = [r for r in ROLES if r not in teams[acting]] if d.open_roles else [d.role]
        picks = self.suggest(d, acting, targets, player if mine else None, limit, teams)
        edge = None
        if self.has_data and teams['blue'] and teams['red']:
            prob = sigmoid(self.model.scale * self.model.draft_logit(
                {ROLES.index(r): k for r, k in teams['blue'].items()}, {ROLES.index(r): k for r, k in teams['red'].items()}))
            edge = round(prob * 100, 1)
        return {
            'roles': roles, 'picks': picks, 'bans': self.bans(d, player, teams),
            'comp': {s: self.composition(teams[s]) for s in ('blue', 'red')},
            'edge': edge, 'hasData': self.has_data, 'matches': self.model.matches,
            'lanes': self._lanes(teams),
        }

    def _lanes(self, teams) -> list[dict]:
        out = []
        for i, r in enumerate(ROLES):
            b, e = teams['blue'].get(r), teams['red'].get(r)
            if not (b and e):
                continue
            edge, n, w = self.model.vs_edge(b, i, e, i) if self.has_data else (0.0, 0, 0)
            out.append({'role': r, 'blue': b, 'red': e, 'games': n, 'winRate': round(w / n * 100, 1) if n else None,
                        'edge': round(edge * WR, 1)})
        return out

    # -- champion detail ----------------------------------------------------- #
    def champion_detail(self, key: int, role: Optional[str] = None) -> dict:
        role = role if role in ROLES else self.roles(key)[0]
        ri, m = ROLES.index(role), self.model
        n, w = m.base.get((key, ri), (0, 0)) if self.has_data else (0, 0)
        lanes, duos = [], []
        if self.has_data:
            for foe in self.catalog.by_key:
                edge, games, wins = m.vs_edge(key, ri, foe, ri)
                if games >= 10:
                    lanes.append({'champion': foe, 'games': games, 'winRate': round(wins / games * 100, 1), 'edge': round(edge * WR, 2)})
                for r2 in range(5):
                    if r2 != ri:
                        e2, g2, w2 = m.duo_edge(key, ri, foe, r2)
                        if g2 >= 15:
                            duos.append({'champion': foe, 'role': ROLES[r2], 'games': g2, 'winRate': round(w2 / g2 * 100, 1), 'edge': round(e2 * WR, 2)})
        lanes.sort(key=lambda x: -x['edge'])
        duos.sort(key=lambda x: -x['edge'])
        return {
            'champion': key, 'role': role, 'roles': [{'role': r, 'share': round(self.shares(key)[r], 3)} for r in self.roles(key)],
            'games': n, 'winRate': round(w / n * 100, 1) if n else None,
            'pickRate': round(n / m.matches * 100, 1) if n else None,
            'banRate': round(m.bans.get(key, 0) / m.matches * 100, 1) if self.has_data else None,
            'curve': m.power_curve(key) if self.has_data else None,
            'strong': [x for x in lanes if x['edge'] > 0][:6], 'weak': [x for x in reversed(lanes) if x['edge'] < 0][:6],
            'duos': [x for x in duos if x['edge'] > 0][:6],
        }

    def tier_list(self) -> dict[str, list[dict]]:
        out = defaultdict(list)
        if self.has_data:
            floor = max(20, self.model.matches * 0.004)
            for (key, ri), (n, w) in self.model.base.items():
                if n >= floor and key in self.catalog.by_key:
                    out[ROLES[ri]].append({'champion': key, 'games': n, 'winRate': round(w / n * 100, 1),
                                           'pickRate': round(n / self.model.matches * 100, 1),
                                           'strength': round(self.model.base_logit(key, ri) * WR, 2)})
            for rows in out.values():
                rows.sort(key=lambda r: (r['pickRate'] < 1.5, -r['strength']))
        return out
