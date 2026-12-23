"""Draft archetype detection (Phase 5).

Analyzes ally + enemy picks and the chosen role to label team identities and
expose structured weaknesses/threats/needs for the recommender and AI coach.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .knowledge import PROFILE_KEYS, team_totals


def _detect_archetypes(profile: Dict[str, float], pick_count: int) -> List[str]:
    tags: List[str] = []
    if pick_count == 0:
        return tags

    poke = profile.get('poke', 0.0)
    dive = profile.get('dive', 0.0)
    pick = profile.get('pick', 0.0)
    engage = profile.get('engage', 0.0)
    frontline = profile.get('frontline', 0.0)
    peel = profile.get('peel', 0.0)
    scaling = profile.get('scaling', 0.0)
    early = profile.get('early', 0.0)
    cc = profile.get('cc', 0.0)

    if poke >= 6.0:
        tags.append('Poke comp')
    if dive >= 6.0 and engage >= 4.0:
        tags.append('Dive comp')
    if pick >= 5.0 and cc >= 5.0:
        tags.append('Pick comp')
    if frontline >= 6.0 and peel >= 4.0:
        tags.append('Front-to-back teamfight')
    if scaling >= 7.0:
        tags.append('Scaling comp')
    if early >= 6.0 and engage >= 4.0:
        tags.append('Early snowball comp')
    if peel >= 6.0 and engage <= 4.0:
        tags.append('Protect the carry')
    return tags or ['Standard comp']


def _detect_weaknesses(profile: Dict[str, float], pick_count: int) -> List[str]:
    if pick_count == 0:
        return []
    weaknesses: List[str] = []
    magic = profile.get('magic', 0.0)
    physical = profile.get('physical', 0.0)

    if physical >= 8.0 and magic <= 3.0:
        weaknesses.append('Too much AD')
    if magic >= 8.0 and physical <= 3.0:
        weaknesses.append('Too much AP')
    if profile.get('frontline', 0.0) < 4.0:
        weaknesses.append('No frontline')
    if profile.get('engage', 0.0) < 4.0:
        weaknesses.append('Weak engage')
    if profile.get('peel', 0.0) < 3.0:
        weaknesses.append('Weak peel')
    if profile.get('cc', 0.0) < 4.0:
        weaknesses.append('Low CC')
    if pick_count >= 3 and physical > 3.0 and magic > 3.0 and abs(physical - magic) <= 2.0:
        pass  # balanced damage, no warning
    return weaknesses


class DraftArchetypeAnalyzer:
    def analyze(
        self,
        ally_champions: List[Dict[str, Any]],
        enemy_champions: List[Dict[str, Any]],
        role: str = '',
    ) -> Dict[str, Any]:
        ally_profile = team_totals(ally_champions)
        enemy_profile = team_totals(enemy_champions)

        ally_archetypes = _detect_archetypes(ally_profile, len(ally_champions))
        enemy_archetypes = _detect_archetypes(enemy_profile, len(enemy_champions))
        ally_weaknesses = _detect_weaknesses(ally_profile, len(ally_champions))

        enemy_threats: List[str] = []
        if enemy_champions:
            if enemy_profile.get('dive', 0.0) >= 5.0:
                enemy_threats.append('Heavy dive threat')
            if enemy_profile.get('poke', 0.0) >= 5.0:
                enemy_threats.append('Strong poke / siege')
            if enemy_profile.get('pick', 0.0) >= 4.0:
                enemy_threats.append('Pick potential')
            if enemy_profile.get('engage', 0.0) >= 6.0:
                enemy_threats.append('Hard engage')
            if enemy_profile.get('scaling', 0.0) >= 7.0:
                enemy_threats.append('Scales hard late')

        # Translate weaknesses + threats into concrete needs.
        recommended_needs: List[str] = []
        need_map = {
            'No frontline': 'frontline',
            'Weak engage': 'engage',
            'Weak peel': 'peel',
            'Low CC': 'cc',
            'Too much AD': 'magic',
            'Too much AP': 'physical',
        }
        for weakness in ally_weaknesses:
            need = need_map.get(weakness)
            if need and need not in recommended_needs:
                recommended_needs.append(need)
        if 'Heavy dive threat' in enemy_threats:
            for need in ('peel', 'cc'):
                if need not in recommended_needs:
                    recommended_needs.append(need)
        if 'Strong poke / siege' in enemy_threats and 'engage' not in recommended_needs:
            recommended_needs.append('engage')

        summary = self._summarize(ally_archetypes, ally_weaknesses, enemy_threats, recommended_needs)

        return {
            'allyArchetypes': ally_archetypes,
            'enemyArchetypes': enemy_archetypes,
            'allyWeaknesses': ally_weaknesses,
            'enemyThreats': enemy_threats,
            'recommendedNeeds': recommended_needs,
            'allyProfile': ally_profile,
            'enemyProfile': enemy_profile,
            'summary': summary,
        }

    def _summarize(self, archetypes, weaknesses, threats, needs) -> str:
        parts = []
        if archetypes:
            parts.append(f"Your draft looks like a {', '.join(archetypes).lower()}.")
        if weaknesses:
            parts.append(f"Current gaps: {', '.join(w.lower() for w in weaknesses)}.")
        if threats:
            parts.append(f"Enemy threats: {', '.join(t.lower() for t in threats)}.")
        if needs:
            parts.append(f"Prioritize: {', '.join(needs)}.")
        return ' '.join(parts) or 'Add picks to detect a draft identity.'
