"""Full competitive pick/ban draft simulator (Phase 10).

Wraps DraftState with an ordered sequence of draft steps, tracks the current
phase, validates legal actions, prevents duplicates/banned picks, and exposes
whether the current step is a blind-pick or counter-pick window.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from .draft import DraftState
from .utils import slugify

# Standard tournament draft order (fearless-off). Each step: (side, action).
TOURNAMENT_ORDER: List[tuple] = [
    ('blue', 'ban'), ('red', 'ban'),
    ('blue', 'ban'), ('red', 'ban'),
    ('blue', 'ban'), ('red', 'ban'),
    ('blue', 'pick'),                       # B1
    ('red', 'pick'), ('red', 'pick'),       # R1-R2
    ('blue', 'pick'), ('blue', 'pick'),     # B2-B3
    ('red', 'pick'),                        # R3
    ('red', 'ban'), ('blue', 'ban'),
    ('red', 'ban'), ('blue', 'ban'),
    ('red', 'pick'),                        # R4
    ('blue', 'pick'), ('blue', 'pick'),     # B4-B5
    ('red', 'pick'),                        # R5
]


@dataclass
class DraftStep:
    index: int
    side: str
    action: str

    @property
    def label(self) -> str:
        return f'{self.side.upper()} {self.action.upper()}'


class DraftSimulator:
    def __init__(self, champions: List[Dict], order: Optional[List[tuple]] = None):
        self.draft = DraftState(champions)
        self.order = order or TOURNAMENT_ORDER
        self.cursor = 0
        self.history: List[Dict] = []  # log of {step, side, action, champion}

    # -- state -------------------------------------------------------------- #
    @property
    def complete(self) -> bool:
        return self.cursor >= len(self.order)

    @property
    def current_step(self) -> Optional[DraftStep]:
        if self.complete:
            return None
        side, action = self.order[self.cursor]
        return DraftStep(self.cursor, side, action)

    def steps(self) -> List[DraftStep]:
        return [DraftStep(i, s, a) for i, (s, a) in enumerate(self.order)]

    def is_counter_pick_window(self) -> bool:
        """A pick is a counter-pick if the opposing team has already picked the
        same role context this rotation (heuristic: enemy has >= our picks)."""
        step = self.current_step
        if not step or step.action != 'pick':
            return False
        own = self.draft.blue if step.side == 'blue' else self.draft.red
        enemy = self.draft.red if step.side == 'blue' else self.draft.blue
        return len(enemy.picks) > len(own.picks)

    def phase_label(self) -> str:
        step = self.current_step
        if step is None:
            return 'Draft complete'
        window = 'counter-pick' if self.is_counter_pick_window() else 'blind-pick'
        if step.action == 'ban':
            return f'{step.label} - ban phase'
        return f'{step.label} - {window}'

    # -- actions ------------------------------------------------------------ #
    def legal(self, champion_name: str) -> bool:
        if self.complete:
            return False
        return self.draft.can_add(champion_name)

    def submit(self, champion_name: str) -> Dict:
        step = self.current_step
        if step is None:
            return {'ok': False, 'error': 'Draft is already complete.'}
        if not self.draft.can_add(champion_name):
            return {'ok': False, 'error': 'Champion already picked, banned, or invalid.'}
        if not self.draft.add(step.side, step.action, champion_name):
            return {'ok': False, 'error': 'Could not apply that action.'}
        entry = {
            'step': step.index,
            'side': step.side,
            'action': step.action,
            'champion': champion_name,
        }
        self.history.append(entry)
        self.cursor += 1
        return {'ok': True, 'entry': entry}

    def undo(self) -> bool:
        if not self.history:
            return False
        last = self.history.pop()
        self.cursor = max(0, self.cursor - 1)
        self.draft.remove(last['side'], last['action'], last['champion'])
        return True

    def reset(self) -> None:
        champions = self.draft.champions
        self.draft = DraftState(champions)
        self.cursor = 0
        self.history = []

    def flex_pick_risks(self) -> List[str]:
        """Detect enemy picks that can flex to multiple roles (draft uncertainty)."""
        risks = []
        enemy_sides = ['red', 'blue']
        for side in enemy_sides:
            team = self.draft.blue if side == 'blue' else self.draft.red
            for champ in team.picks:
                if len(champ.get('roles', [])) >= 2:
                    risks.append(f"{champ['name']} ({side}) can flex: {', '.join(champ['roles'])}")
        return risks
