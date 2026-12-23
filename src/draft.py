from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .knowledge import draft_warnings, profile_summary, team_totals
from .utils import slugify


@dataclass
class TeamState:
    picks: List[dict] = field(default_factory=list)
    bans: List[dict] = field(default_factory=list)

    def has_champion(self, champion_name: str) -> bool:
        name_key = slugify(champion_name)
        return any(slugify(champ['name']) == name_key for champ in self.picks + self.bans)


class DraftState:
    def __init__(self, champions: List[Dict]):
        self.champions = champions
        self.blue = TeamState()
        self.red = TeamState()
        self.by_name = {slugify(champ['name']): champ for champ in champions}

    def get_champion(self, champion_name: str) -> Optional[dict]:
        return self.by_name.get(slugify(champion_name))

    def all_taken_or_banned(self) -> List[str]:
        return [
            champ['name']
            for champ in self.blue.picks
            + self.blue.bans
            + self.red.picks
            + self.red.bans
        ]

    def can_add(self, champion_name: str) -> bool:
        champ = self.get_champion(champion_name)
        if not champ:
            return False
        taken = {slugify(name) for name in self.all_taken_or_banned()}
        return slugify(champion_name) not in taken

    def add(self, side: str, action: str, champion_name: str) -> bool:
        if not self.can_add(champion_name):
            return False
        team = self.blue if side == 'blue' else self.red
        champ = self.get_champion(champion_name)
        if not champ:
            return False
        if action == 'pick':
            if len(team.picks) >= 5:
                return False
            team.picks.append(champ)
        else:
            if len(team.bans) >= 5:
                return False
            team.bans.append(champ)
        return True

    def remove(self, side: str, action: str, champion_name: str) -> bool:
        team = self.blue if side == 'blue' else self.red
        target = team.picks if action == 'pick' else team.bans
        key = slugify(champion_name)
        for index, champ in enumerate(target):
            if slugify(champ['name']) == key:
                target.pop(index)
                return True
        return False

    def team_snapshot(self, side: str) -> Dict:
        team = self.blue if side == 'blue' else self.red
        profile = team_totals(team.picks)
        return {
            'picks': [champ['name'] for champ in team.picks],
            'bans': [champ['name'] for champ in team.bans],
            'profile': profile,
            'warnings': draft_warnings(profile),
            'summary': profile_summary(profile),
        }