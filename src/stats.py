"""Match statistics: compact match storage plus an in-memory model of win rates.

Every estimate is shrunk toward what the two champions' own win rates predict, so a
handful of games can never look like a strong matchup.
"""

from __future__ import annotations

import math
import random
import sqlite3
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from .builds import SCHEMA as BUILD_SCHEMA

ROLES = ['top', 'jungle', 'mid', 'adc', 'support']

BASE_PRIOR = 150.0
LANE_PRIOR = 120.0
CROSS_PRIOR = 500.0
DUO_PRIOR = 350.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    match_id TEXT PRIMARY KEY,
    patch    TEXT NOT NULL,
    region   TEXT NOT NULL,
    tier     TEXT NOT NULL,
    blue     TEXT NOT NULL,
    red      TEXT NOT NULL,
    bans     TEXT NOT NULL,
    blue_win INTEGER NOT NULL,
    played   INTEGER NOT NULL,
    minutes  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_matches_patch ON matches(patch);
"""


def logit(p: float) -> float:
    p = min(0.999, max(0.001, p))
    return math.log(p / (1 - p))


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def patch_key(patch: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in patch.split('.'))


@dataclass(frozen=True)
class Match:
    match_id: str
    patch: str
    region: str
    tier: str
    blue: tuple   # champion keys in ROLES order
    red: tuple
    bans: tuple
    blue_win: bool
    played: int
    minutes: int = 0


@dataclass
class Model:
    """Counts of [games, wins], keyed by champion key (int) and role index."""
    matches: int = 0
    patches: tuple = ()
    base: dict = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    vs: dict = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    duo: dict = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    bans: dict = field(default_factory=lambda: defaultdict(int))
    curve: dict = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    scale: float = 0.5   # how far raw draft estimates can be trusted, learned by calibrate()

    def add(self, m: Match) -> None:
        self.matches += 1
        phase = 0 if m.minutes < 25 else 1 if m.minutes < 32 else 2
        for team, enemy, won in ((m.blue, m.red, m.blue_win), (m.red, m.blue, not m.blue_win)):
            w = 1 if won else 0
            for i, champ in enumerate(team):
                cell = self.base[(champ, i)]
                cell[0] += 1
                cell[1] += w
                if m.minutes:
                    cell = self.curve[(champ, phase)]
                    cell[0] += 1
                    cell[1] += w
                for j, foe in enumerate(enemy):
                    cell = self.vs[(champ, i, foe, j)]
                    cell[0] += 1
                    cell[1] += w
                for j in range(i + 1, 5):
                    cell = self.duo[(champ, i, team[j], j)]
                    cell[0] += 1
                    cell[1] += w
        for champ in set(m.bans):
            self.bans[champ] += 1

    # -- estimates, all in log-odds ----------------------------------------- #
    def games(self, champ: int, role: int) -> int:
        cell = self.base.get((champ, role))
        return cell[0] if cell else 0

    def base_logit(self, champ: int, role: int) -> float:
        n, w = self.base.get((champ, role), (0, 0))
        return logit((w + BASE_PRIOR * 0.5) / (n + BASE_PRIOR))

    def vs_edge(self, champ: int, role: int, foe: int, foe_role: int) -> tuple[float, int, int]:
        """(edge beyond the champions' own strength, games, wins)."""
        n, w = self.vs.get((champ, role, foe, foe_role), (0, 0))
        if not n:
            return 0.0, 0, 0
        expected = sigmoid(self.base_logit(champ, role) - self.base_logit(foe, foe_role))
        prior = LANE_PRIOR if role == foe_role else CROSS_PRIOR
        return logit((w + prior * expected) / (n + prior)) - logit(expected), n, w

    def duo_edge(self, a: int, a_role: int, b: int, b_role: int) -> tuple[float, int, int]:
        if a_role > b_role:
            a, a_role, b, b_role = b, b_role, a, a_role
        n, w = self.duo.get((a, a_role, b, b_role), (0, 0))
        if not n:
            return 0.0, 0, 0
        expected = sigmoid(self.base_logit(a, a_role) + self.base_logit(b, b_role))
        return logit((w + DUO_PRIOR * expected) / (n + DUO_PRIOR)) - logit(expected), n, w

    def draft_logit(self, blue: dict, red: dict) -> float:
        """Blue's log-odds from picks alone. Teams are {role index: champion key}."""
        total = 0.0
        for team, foe, sign in ((blue, red, 1), (red, blue, -1)):
            for r, c in team.items():
                total += sign * self.base_logit(c, r)
            items = sorted(team.items())
            for x, (r1, c1) in enumerate(items):
                for r2, c2 in items[x + 1:]:
                    total += sign * self.duo_edge(c1, r1, c2, r2)[0]
        for r1, c1 in blue.items():
            for r2, c2 in red.items():
                total += self.vs_edge(c1, r1, c2, r2)[0]
        return total

    def power_curve(self, champ: int) -> list[dict]:
        """Shrunk win rate in short, medium and long games."""
        out = []
        for phase in range(3):
            n, w = self.curve.get((champ, phase), (0, 0))
            out.append({'games': n, 'winRate': round((w + 75) / (n + 150) * 100, 1)})
        return out

    def role_shares(self, champ: int) -> dict[int, float]:
        counts = {r: self.games(champ, r) for r in range(5)}
        total = sum(counts.values())
        return {r: n / total for r, n in counts.items() if n} if total else {}


def _log_loss(pairs) -> float:
    return -sum(math.log(p if won else 1 - p) for p, won in pairs) / len(pairs)


def calibrate(rows: list[Match], folds: int = 3) -> float:
    """How much to shrink raw draft estimates, judged only on matches each model has not seen."""
    if len(rows) < 600:
        return 0.5
    rows = rows[:]
    random.Random(11).shuffle(rows)
    blue = logit(sum(m.blue_win for m in rows) / len(rows))
    raw = []
    for f in range(folds):
        model = Model()
        for i, m in enumerate(rows):
            if i % folds != f:
                model.add(m)
        raw += [(model.draft_logit(dict(enumerate(m.blue)), dict(enumerate(m.red))), m.blue_win) for m in rows[f::folds]]
    return min((x / 20 for x in range(2, 31)), key=lambda k: _log_loss([(sigmoid(blue + k * x), y) for x, y in raw]))


def backtest(matches: Iterable[Match], holdout: float = 0.2, seed: int = 7) -> dict:
    """Train on most matches, predict the winner of the ones the model never saw."""
    rows = list(matches)
    if len(rows) < 200:
        return {'ok': False, 'message': 'At least 200 matches are needed for a meaningful test.', 'matches': len(rows)}
    random.Random(seed).shuffle(rows)
    cut = int(len(rows) * (1 - holdout))
    model = Model()
    for m in rows[:cut]:
        model.add(m)
    model.scale = calibrate(rows[:cut])
    test = rows[cut:]
    blue_rate = sum(m.blue_win for m in rows[:cut]) / cut
    side = logit(blue_rate)
    scored = []
    for m in test:
        x = model.draft_logit(dict(enumerate(m.blue)), dict(enumerate(m.red)))
        scored.append((sigmoid(side + model.scale * x), m.blue_win))

    hits = sum((p > 0.5) == bool(y) for p, y in scored)
    acc = hits / len(scored)
    confident = [(p, y) for p, y in scored if abs(p - 0.5) >= 0.05]
    return {
        'ok': True, 'trained': cut, 'tested': len(test),
        'accuracy': round(acc * 100, 1),
        'margin': round(196 * math.sqrt(acc * (1 - acc) / len(scored)), 1),
        'baseline': round(max(sum(y for _, y in scored), len(scored) - sum(y for _, y in scored)) / len(scored) * 100, 1),
        'logLoss': round(_log_loss(scored), 4),
        'baselineLogLoss': round(_log_loss([(blue_rate, y) for _, y in scored]), 4),
        'scale': model.scale,
        'confidentCount': len(confident),
        'confidentAccuracy': round(sum((p > 0.5) == bool(y) for p, y in confident) / len(confident) * 100, 1) if confident else None,
    }


class StatsStore:
    """Owns the match database and publishes an immutable-by-convention Model."""

    def __init__(self, path: Path, patch_window: int = 2, enough: int = 0):
        self.path = Path(path)
        self.patch_window, self.enough = patch_window, enough
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute('PRAGMA journal_mode=WAL')
        self._conn.executescript(_SCHEMA + BUILD_SCHEMA)
        self._conn.commit()
        self.model = Model()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def patches(self) -> list[tuple[str, int]]:
        with self._lock:
            rows = self._conn.execute('SELECT patch, COUNT(*) FROM matches GROUP BY patch').fetchall()
        return sorted(rows, key=lambda r: patch_key(r[0]), reverse=True)

    def active_patches(self) -> tuple:
        """The newest patches, plus older ones for as long as the newest have too few matches to be useful."""
        active, matches = [], 0
        for patch, count in self.patches():
            if len(active) >= self.patch_window and matches >= self.enough:
                break
            active.append(patch)
            matches += count
        return tuple(active)

    def known_ids(self, ids: list[str]) -> set:
        if not ids:
            return set()
        with self._lock:
            marks = ','.join('?' * len(ids))
            return {r[0] for r in self._conn.execute(f'SELECT match_id FROM matches WHERE match_id IN ({marks})', ids)}

    def add_many(self, matches: list[Match]) -> int:
        with self._lock:
            before = self._conn.total_changes
            self._conn.executemany(
                'INSERT OR IGNORE INTO matches VALUES (?,?,?,?,?,?,?,?,?,?)',
                [(m.match_id, m.patch, m.region, m.tier, ','.join(map(str, m.blue)), ','.join(map(str, m.red)),
                  ','.join(map(str, m.bans)), int(m.blue_win), m.played, m.minutes) for m in matches],
            )
            self._conn.commit()
            return self._conn.total_changes - before

    def import_bundle(self, bundle: Path) -> int:
        """Copies in the matches shipped with the app, once per bundle."""
        if not Path(bundle).is_file():
            return 0
        with self._lock:
            self._conn.execute('ATTACH ? AS bundle', (str(bundle),))
            try:
                stamp = self._conn.execute('PRAGMA bundle.user_version').fetchone()[0]
                if stamp <= self._conn.execute('PRAGMA main.user_version').fetchone()[0]:
                    return 0
                before = self._conn.total_changes
                for table in ('matches', 'builds'):
                    self._conn.execute(f'INSERT OR IGNORE INTO main.{table} SELECT * FROM bundle.{table}')
                self._conn.execute(f'PRAGMA main.user_version = {int(stamp)}')
                self._conn.commit()
                return self._conn.total_changes - before
            finally:
                self._conn.rollback()
                self._conn.execute('DETACH bundle')

    def add_builds(self, rows: list[tuple]) -> None:
        with self._lock:
            self._conn.executemany(f"INSERT OR REPLACE INTO builds VALUES ({','.join('?' * 13)})", rows)
            self._conn.commit()

    def missing_builds(self, region: str) -> list[tuple[str, str]]:
        """(match id, tier) of matches stored before builds were collected, newest first."""
        patches = self.active_patches()
        with self._lock:
            return self._conn.execute(
                f"""SELECT match_id, tier FROM matches m WHERE region = ? AND patch IN ({','.join('?' * len(patches))})
                    AND NOT EXISTS (SELECT 1 FROM builds b WHERE b.match_id = m.match_id) ORDER BY played DESC""",
                (region, *patches)).fetchall()

    def build_rows(self, champion: int, role: int) -> list[tuple]:
        """(foe, win, spells, runes, items, start, path, skills) for the patches in use."""
        patches = self.active_patches()
        with self._lock:
            return self._conn.execute(
                f"""SELECT foe, win, spells, runes, items, start, path, skills FROM builds
                    WHERE champion = ? AND role = ? AND patch IN ({','.join('?' * len(patches))})""",
                (champion, role, *patches)).fetchall()

    def load(self, patches: Optional[tuple] = None) -> list[Match]:
        patches = self.active_patches() if patches is None else patches
        if not patches:
            return []
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM matches WHERE patch IN ({','.join('?' * len(patches))})", patches).fetchall()

        def ints(text):
            return tuple(int(x) for x in text.split(',') if x)
        return [Match(r[0], r[1], r[2], r[3], ints(r[4]), ints(r[5]), ints(r[6]), bool(r[7]), r[8], r[9]) for r in rows]

    def rebuild(self) -> Model:
        patches = self.active_patches()
        model = Model(patches=patches)
        rows = self.load(patches)
        for m in rows:
            model.add(m)
        model.scale = calibrate(rows)
        self.model = model
        return model

    def summary(self) -> dict:
        with self._lock:
            total = self._conn.execute('SELECT COUNT(*) FROM matches').fetchone()[0]
            regions = dict(self._conn.execute('SELECT region, COUNT(*) FROM matches GROUP BY region'))
            tiers = dict(self._conn.execute('SELECT tier, COUNT(*) FROM matches GROUP BY tier'))
            builds = self._conn.execute('SELECT COUNT(DISTINCT match_id) FROM builds').fetchone()[0]
        lanes = [v[0] for (c, r, f, fr), v in self.model.vs.items() if r == fr and c < f]
        return {
            'total': total, 'builds': builds, 'regions': regions, 'tiers': tiers,
            'patches': [{'patch': p, 'matches': n} for p, n in self.patches()],
            'activePatches': list(self.model.patches), 'activeMatches': self.model.matches,
            'laneMatchups': len(lanes),
            'laneMatchups50': sum(n >= 50 for n in lanes),
        }

    def clear(self) -> None:
        with self._lock:
            self._conn.execute('DELETE FROM matches')
            self._conn.execute('DELETE FROM builds')
            self._conn.commit()
        self.model = Model()
