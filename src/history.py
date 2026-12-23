"""Draft history + comfort tracking, backed by SQLite (Phase 3 + 15).

Keeps the original HistoryStore API used by the recommender (favorite_bonus,
record_pick, record_draft) and adds rich history listing/restore/delete plus a
one-time migration of the legacy data/history.json file.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import HISTORY_FILE
from .db import Database, get_db
from .utils import now_iso, read_json, slugify


class HistoryStore:
    def __init__(self, db: Optional[Database] = None):
        self.db = db or get_db()
        self._migrate_legacy_json()

    def _migrate_legacy_json(self) -> None:
        if self.db.get_setting('legacy_history_migrated'):
            return
        raw = read_json(HISTORY_FILE, None)
        if isinstance(raw, dict):
            for key, count in (raw.get('picks', {}) or {}).items():
                try:
                    self.db.increment_pick(slugify(key), int(count))
                except Exception:
                    continue
            for draft in (raw.get('drafts', []) or []):
                if isinstance(draft, dict):
                    self.db.add_draft(draft)
        self.db.set_setting('legacy_history_migrated', True)

    # -- comfort ------------------------------------------------------------ #
    def record_pick(self, champion_name: str) -> None:
        self.db.increment_pick(slugify(champion_name))

    def favorite_bonus(self, champion_name: str) -> float:
        count = self.db.pick_counts().get(slugify(champion_name), 0)
        return min(1.5, count * 0.1)

    def pick_counts(self) -> Dict[str, int]:
        return self.db.pick_counts()

    # -- drafts ------------------------------------------------------------- #
    def record_draft(
        self,
        role: str,
        ally_picks: List[str],
        enemy_picks: List[str],
        bans: List[str],
        recommendations: List[Dict],
        model_used: str,
        patch: str,
        matchup_evidence_available: bool,
        side: str = 'blue',
        archetype: Optional[Dict[str, Any]] = None,
        coach_personality: str = '',
        ollama_used: bool = False,
        pool_active: bool = False,
    ) -> int:
        top = recommendations[0] if recommendations else {}
        record = {
            'timestamp': now_iso(),
            'patch': patch,
            'side': side,
            'role': role,
            'allyPicks': ally_picks,
            'enemyPicks': enemy_picks,
            'bans': bans,
            'topPick': top.get('champion', ''),
            'topScore': top.get('score', 0),
            'topConfidence': top.get('confidence', ''),
            'backupPicks': [
                {'champion': r.get('champion', ''), 'score': r.get('score', 0)}
                for r in recommendations[1:5]
            ],
            'scoreBreakdown': top.get('scoreBreakdown', {}),
            'archetype': archetype or {},
            'modelUsed': model_used,
            'coachPersonality': coach_personality,
            'ollamaUsed': ollama_used,
            'matchupEvidenceAvailable': matchup_evidence_available,
            'poolActive': pool_active,
            'recommendations': [
                {
                    'champion': r.get('champion', ''),
                    'score': r.get('score', 0),
                    'confidence': r.get('confidence', ''),
                    'reasonType': r.get('reasonType', ''),
                }
                for r in recommendations[:5]
            ],
        }
        return self.db.add_draft(record)

    def list_drafts(self, limit: int = 100) -> List[Dict[str, Any]]:
        return self.db.list_drafts(limit)

    def get_draft(self, draft_id: int) -> Optional[Dict[str, Any]]:
        return self.db.get_draft(draft_id)

    def delete_draft(self, draft_id: int) -> None:
        self.db.delete_draft(draft_id)

    def clear(self) -> None:
        self.db.clear_drafts()
        self.db.clear_pick_counts()

    @property
    def draft_count(self) -> int:
        return len(self.db.list_drafts(1000))
