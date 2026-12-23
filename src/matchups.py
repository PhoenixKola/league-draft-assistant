"""Matchup evidence layer (Phase 2 + Phase 7).

Provider-based architecture so the app never relies on a manually populated
empty JSON file and never crashes when no data exists:

    OptionalImportedProvider  - reads data/matchups/matchups_*.json
    LocalCacheProvider        - reads computed records stored in SQLite
    RiotMatchV5ComputedProvider - placeholder hook for background collection
    UnavailableProvider       - explicit "no data" fallback

Counter evidence is held to strict rules (config thresholds). Without real
evidence, NOTHING is ever labelled a "Confirmed Counter".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional

from .config import (
    CONFIRMED_COUNTER_MIN_GAMES,
    COUNTER_WIN_RATE_DELTA,
    GOOD_INTO_WIN_RATE_DELTA,
    MATCHUP_DIR,
    MIN_MATCHUP_GAMES,
    STRONG_ANSWER_DELTA,
    STRONG_ANSWER_MIN_GAMES,
)
from .utils import read_json, slugify


@dataclass
class CounterEvidence:
    champion: str
    enemy: str
    role: str
    games: int
    champion_win_rate: float
    enemy_win_rate: float
    delta: float
    source: str
    patch: str
    last_updated: str

    @property
    def confidence(self) -> str:
        if self.games >= CONFIRMED_COUNTER_MIN_GAMES and self.delta >= COUNTER_WIN_RATE_DELTA:
            return "High"
        if self.games >= STRONG_ANSWER_MIN_GAMES and self.delta >= STRONG_ANSWER_DELTA:
            return "Medium"
        if self.games >= MIN_MATCHUP_GAMES and self.delta >= GOOD_INTO_WIN_RATE_DELTA:
            return "Low"
        return "Insufficient"

    @property
    def label(self) -> str:
        if self.delta >= COUNTER_WIN_RATE_DELTA and self.games >= CONFIRMED_COUNTER_MIN_GAMES:
            return "Confirmed Counter"
        if self.delta >= STRONG_ANSWER_DELTA and self.games >= STRONG_ANSWER_MIN_GAMES:
            return "Strong Draft Answer"
        if self.delta >= GOOD_INTO_WIN_RATE_DELTA and self.games >= MIN_MATCHUP_GAMES:
            return "Possible Answer"
        return "Slight Edge"

    @property
    def is_confirmed_counter(self) -> bool:
        return self.label == "Confirmed Counter"

    def summary(self) -> str:
        return (
            f"{self.champion} vs {self.enemy} ({self.role}): "
            f"{self.champion_win_rate:.1f}% WR over {self.games:,} games "
            f"(+{self.delta:.1f}% delta) [{self.label}]"
        )


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #
class MatchupProvider:
    name = 'base'

    def records(self) -> List[Dict]:
        return []


class OptionalImportedProvider(MatchupProvider):
    name = 'imported'

    def records(self) -> List[Dict]:
        out: List[Dict] = []
        for path in sorted(MATCHUP_DIR.glob('matchups_*.json')):
            data = read_json(path, {})
            if isinstance(data, dict):
                out.extend(data.get('matchups', []) or [])
        return out


class LocalCacheProvider(MatchupProvider):
    name = 'local_cache'

    def __init__(self, db=None):
        self.db = db

    def records(self) -> List[Dict]:
        if self.db is None:
            return []
        try:
            return self.db.all_matchups()
        except Exception:
            return []


class RiotMatchV5ComputedProvider(MatchupProvider):
    """Placeholder hook for background Riot Match-V5 collection (Phase 9/future).

    Without a configured Riot API key + a collection pipeline this returns no
    records, by design. It exists so the architecture is ready.
    """

    name = 'riot_computed'

    def records(self) -> List[Dict]:
        return []


class UnavailableProvider(MatchupProvider):
    name = 'unavailable'


class MatchupDatabase:
    """Aggregates matchup evidence from all providers and answers counter queries."""

    def __init__(self, db=None):
        self.db = db
        self.providers: List[MatchupProvider] = [
            OptionalImportedProvider(),
            LocalCacheProvider(db),
            RiotMatchV5ComputedProvider(),
        ]
        self._data: List[Dict] = []
        self._index: Dict[str, List[Dict]] = {}
        self._sources: List[str] = []
        self._last_refresh: Optional[str] = None
        self._load()

    def _load(self) -> None:
        self._data = []
        self._index = {}
        self._sources = []
        for provider in self.providers:
            try:
                records = provider.records()
            except Exception:
                records = []
            if records:
                self._sources.append(provider.name)
                self._data.extend(records)
        for record in self._data:
            key = slugify(record.get('champion', ''))
            self._index.setdefault(key, []).append(record)
        if self._data:
            self._last_refresh = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')

    def reload(self) -> None:
        self._load()

    @property
    def total_records(self) -> int:
        return len(self._data)

    @property
    def has_data(self) -> bool:
        return len(self._data) > 0

    @property
    def sources(self) -> List[str]:
        return self._sources

    @property
    def last_refresh(self) -> Optional[str]:
        return self._last_refresh

    @property
    def status_label(self) -> str:
        if self.has_data:
            return f"{self.total_records:,} matchup records loaded"
        return "Draft logic mode"

    @property
    def status_detail(self) -> str:
        if self.has_data:
            srcs = ', '.join(self._sources) or 'unknown'
            return f"Sources: {srcs}. Last refresh: {self._last_refresh or 'unknown'}"
        return (
            "Draft logic mode is active. Recommendations use champion roles, team "
            "composition, synergy, and enemy draft shape until matchup data is imported."
        )

    def get_counter_evidence(
        self, champion: str, enemy: str, role: Optional[str] = None
    ) -> Optional[CounterEvidence]:
        records = self._index.get(slugify(champion), [])
        enemy_key = slugify(enemy)

        best: Optional[Dict] = None

        def consider(require_role: bool):
            nonlocal best
            for record in records:
                if slugify(record.get('enemy', '')) != enemy_key:
                    continue
                if record.get('games', 0) < MIN_MATCHUP_GAMES:
                    continue
                if require_role and role and record.get('role', '').upper() != role.upper():
                    continue
                if best is None or record.get('games', 0) > best.get('games', 0):
                    best = record

        consider(require_role=True)
        if best is None:
            consider(require_role=False)
        if not best:
            return None

        return CounterEvidence(
            champion=best.get('champion', champion),
            enemy=best.get('enemy', enemy),
            role=best.get('role', 'unknown'),
            games=best.get('games', 0),
            champion_win_rate=best.get('championWinRate', 50.0),
            enemy_win_rate=best.get('enemyWinRate', 50.0),
            delta=best.get('delta', 0.0),
            source=best.get('source', 'unknown'),
            patch=best.get('patch', 'unknown'),
            last_updated=best.get('lastUpdated', 'unknown'),
        )

    def get_all_evidence_for(
        self, champion: str, enemy_names: List[str], role: Optional[str] = None
    ) -> List[CounterEvidence]:
        results = []
        for enemy in enemy_names:
            evidence = self.get_counter_evidence(champion, enemy, role)
            if evidence:
                results.append(evidence)
        return results

    def save_computed_matchup(self, record: Dict) -> None:
        """Persist a computed matchup record to SQLite and reload providers."""
        if self.db is not None:
            try:
                self.db.add_matchup(record)
            except Exception:
                pass
        self._load()
