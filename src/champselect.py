"""Tournament champ-select session (pro draft flow).

Wraps DraftSimulator with side awareness ("my team" vs "enemy team") and
step-specific suggestions. All scoring is delegated to the existing
DraftRecommender / DraftArchetypeAnalyzer, so suggestions degrade gracefully
when matchup data is missing (comp/synergy/heuristic reasoning takes over).
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

from .archetype import DraftArchetypeAnalyzer
from .config import ROLES
from .recommender import DraftRecommender
from .simulator import DraftSimulator
from .utils import slugify

# Compact suggestion type shown on cards, derived from the engine's reasonType.
PICK_SUGGESTION_TYPES = {
    'confirmed_counter': 'Counter',
    'strong_draft_answer': 'Counter',
    'possible_answer': 'Counter',
    'good_into': 'Counter',
    'synergy_pick': 'Synergy',
    'composition_fit': 'Comp Fit',
    'safe_blind': 'Safe Pick',
    'data_unavailable': 'Safe Pick',
}

# Step index ranges of TOURNAMENT_ORDER -> human phase names.
_PHASES = [
    (range(0, 6), 'Ban Phase 1'),
    (range(6, 12), 'Pick Phase 1'),
    (range(12, 16), 'Ban Phase 2'),
    (range(16, 20), 'Pick Phase 2'),
]


def phase_name(step_index: int) -> str:
    for indices, name in _PHASES:
        if step_index in indices:
            return name
    return 'Draft'


class ChampSelectSession:
    """One tournament draft from the perspective of a chosen side."""

    def __init__(
        self,
        champions: List[Dict],
        recommender: DraftRecommender,
        archetype_analyzer: Optional[DraftArchetypeAnalyzer] = None,
    ):
        self.champions = champions
        self.recommender = recommender
        self.archetype_analyzer = archetype_analyzer or DraftArchetypeAnalyzer()
        self.my_side: Optional[str] = None
        self.sim = DraftSimulator(champions)

    # -- lifecycle ----------------------------------------------------------- #
    @property
    def started(self) -> bool:
        return self.my_side is not None

    def choose_side(self, side: str) -> None:
        if side not in ('blue', 'red'):
            raise ValueError(f'Invalid side: {side}')
        self.my_side = side
        self.sim.reset()

    def change_side(self) -> None:
        self.my_side = None
        self.sim.reset()

    def reset(self) -> None:
        self.sim.reset()

    def undo(self) -> bool:
        return self.sim.undo()

    def submit(self, champion_name: str) -> Dict:
        return self.sim.submit(champion_name)

    def legal(self, champion_name: str) -> bool:
        return self.sim.legal(champion_name)

    # -- step / side mapping -------------------------------------------------- #
    @property
    def enemy_side(self) -> str:
        return 'red' if self.my_side == 'blue' else 'blue'

    @property
    def complete(self) -> bool:
        return self.sim.complete

    @property
    def current_step(self):
        return self.sim.current_step

    @property
    def is_my_turn(self) -> bool:
        step = self.sim.current_step
        return bool(self.started and step and step.side == self.my_side)

    def action_label(self) -> str:
        """'My Ban' / 'Enemy Ban' / 'My Pick' / 'Enemy Pick' for the current step."""
        step = self.sim.current_step
        if step is None:
            return 'Draft complete'
        who = 'My' if step.side == self.my_side else 'Enemy'
        return f'{who} {step.action.title()}'

    def current_phase(self) -> str:
        step = self.sim.current_step
        return phase_name(step.index) if step else 'Complete'

    def my_team(self):
        return self.sim.draft.blue if self.my_side == 'blue' else self.sim.draft.red

    def enemy_team(self):
        return self.sim.draft.red if self.my_side == 'blue' else self.sim.draft.blue

    # -- role coverage --------------------------------------------------------- #
    def open_roles(self, side: str) -> List[str]:
        """Roles not yet covered by a side's picks (greedy first-role assignment)."""
        team = self.sim.draft.blue if side == 'blue' else self.sim.draft.red
        assigned: set = set()
        for champ in team.picks:
            for role in champ.get('roles', []):
                if role not in assigned:
                    assigned.add(role)
                    break
        return [role for role in ROLES if role not in assigned]

    # -- suggestions ------------------------------------------------------------ #
    def suggestions(
        self,
        limit: int = 5,
        pool_keys_for_role: Optional[Callable[[str], set]] = None,
        comfort_weight: float = 0.0,
    ) -> List[Dict]:
        """Suggestions for the current step. Empty unless it's my turn."""
        if not self.is_my_turn or self.complete:
            return []
        step = self.sim.current_step
        if step.action == 'ban':
            return self._ban_suggestions(limit)
        return self._pick_suggestions(limit, pool_keys_for_role, comfort_weight)

    def _pick_suggestions(self, limit, pool_keys_for_role, comfort_weight) -> List[Dict]:
        """Best picks for me: strengthen my comp + answer the enemy draft."""
        roles = self.open_roles(self.my_side) or list(ROLES)
        my_picks = self.my_team().picks
        enemy_picks = self.enemy_team().picks
        archetype = self.archetype_analyzer.analyze(my_picks, enemy_picks)
        window = 'counter' if self.sim.is_counter_pick_window() else 'middle'

        merged: Dict[str, Dict] = {}
        for role in roles:
            pool_keys = pool_keys_for_role(role) if pool_keys_for_role else set()
            recs = self.recommender.recommend(
                self.sim.draft, self.my_side, role, limit=3,
                intent='balanced', pick_phase=window,
                needs_boost=archetype.get('recommendedNeeds', []),
                pool_keys=pool_keys, comfort_weight=comfort_weight,
            )
            for rec in recs:
                key = slugify(rec['champion'])
                if key not in merged or rec['score'] > merged[key]['score']:
                    merged[key] = self._to_suggestion(rec, rec['role'])
        ranked = sorted(merged.values(), key=lambda s: s['score'], reverse=True)
        return ranked[:limit]

    def _ban_suggestions(self, limit) -> List[Dict]:
        """Champions the enemy most wants next: their strongest options, counters
        to my current picks, and pieces that would complete their comp."""
        roles = self.open_roles(self.enemy_side) or list(ROLES)
        enemy_picks = self.enemy_team().picks
        my_picks = self.my_team().picks
        # Analyze from the enemy's perspective so needs_boost reflects THEIR gaps.
        archetype = self.archetype_analyzer.analyze(enemy_picks, my_picks)

        merged: Dict[str, Dict] = {}
        for role in roles:
            recs = self.recommender.recommend(
                self.sim.draft, self.enemy_side, role, limit=3,
                intent='balanced', pick_phase='middle',
                needs_boost=archetype.get('recommendedNeeds', []),
            )
            for rec in recs:
                key = slugify(rec['champion'])
                if key not in merged or rec['score'] > merged[key]['score']:
                    suggestion = self._to_suggestion(rec, rec['role'])
                    suggestion['type'] = 'Ban Threat'
                    suggestion['reason'] = self._ban_reason(rec)
                    merged[key] = suggestion
        ranked = sorted(merged.values(), key=lambda s: s['score'], reverse=True)
        return ranked[:limit]

    def _to_suggestion(self, rec: Dict, role: str) -> Dict:
        return {
            'champion': rec['champion'],
            'championData': rec.get('championData', {}),
            'role': role,
            'score': rec['score'],
            'confidence': rec['confidence'],
            'type': PICK_SUGGESTION_TYPES.get(rec['reasonType'], 'Safe Pick'),
            'reason': rec.get('shortReason', '') or 'Fits the current draft',
            'reasonType': rec['reasonType'],
        }

    def _ban_reason(self, rec: Dict) -> str:
        # rec is scored from the enemy's perspective, so "Counter to X" already
        # refers to one of MY champions - reword it as a threat to me.
        short = rec.get('shortReason', '')
        for prefix in ('Counter to ', 'Strong into ', 'Slight edge into '):
            if short.startswith(prefix):
                return f'Strong into your {short[len(prefix):]}'
        if rec['reasonType'] == 'synergy_pick':
            return 'Would synergize with their picks'
        if rec['reasonType'] == 'composition_fit':
            return 'Would complete their comp'
        return f'High-value {rec["role"]} option for the enemy'

    # -- summary ---------------------------------------------------------------- #
    def flex_pick_risks(self) -> List[str]:
        """Enemy picks that can flex to multiple roles (draft uncertainty)."""
        risks = []
        for champ in self.enemy_team().picks:
            roles = champ.get('roles', [])
            if len(roles) >= 2:
                risks.append(f"{champ['name']} can flex: {', '.join(roles)}")
        return risks

    def final_summary(self) -> Dict:
        my_snapshot = self.sim.draft.team_snapshot(self.my_side)
        enemy_snapshot = self.sim.draft.team_snapshot(self.enemy_side)
        archetype = self.archetype_analyzer.analyze(
            self.my_team().picks, self.enemy_team().picks,
        )
        return {
            'mySide': self.my_side,
            'myTeam': my_snapshot,
            'enemyTeam': enemy_snapshot,
            'archetype': archetype,
        }
