"""Deterministic recommendation engine (Phases 6, 7, 8).

Returns fully structured recommendations. AI never creates or upgrades a label -
it only explains what this engine produces.

Each recommendation:
{
  'champion', 'championData', 'role', 'score', 'confidence',
  'reasonType', 'reasonLabel', 'shortReason',
  'scoreBreakdown' {...}, 'reasons' [], 'evidence' [], 'warnings' [],
  'matchupCount', 'isComfort', 'intent', 'pickPhase', 'laneOpponent'
}
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .config import COMFORT_MAX_BONUS
from .draft import DraftState
from .history import HistoryStore
from .knowledge import (
    ALLY_PAIR_BONUSES,
    PROFILE_KEYS,
    ROLE_HINTS,
    ally_pair_bonus,
    draft_warnings,
    missing_needs,
    team_totals,
)
from .matchups import CounterEvidence, MatchupDatabase
from .utils import clamp, slugify

REASON_LABELS = {
    'confirmed_counter': 'Confirmed Counter',
    'strong_draft_answer': 'Strong Draft Answer',
    'possible_answer': 'Possible Answer',
    'good_into': 'Good Into Enemy Draft',
    'composition_fit': 'Composition Fit',
    'synergy_pick': 'Synergy Pick',
    'safe_blind': 'Safe Blind',
    'data_unavailable': 'Data Unavailable',
}

INTENT_PROFILES = {
    'balanced': {'label': 'Balanced', 'weights': {}, 'reason': 'Keeps the draft balanced'},
    'blind': {'label': 'Safe Blind', 'weights': {'cc': 0.5, 'peel': 0.5, 'frontline': 0.4, 'scaling': 0.4, 'early': 0.3}, 'reason': 'Fits a lower-risk blind pick plan'},
    'counter': {'label': 'Counter Lane', 'weights': {}, 'reason': 'Prioritizes answering the lane opponent'},
    'early': {'label': 'Early Snowball', 'weights': {'early': 1.2, 'engage': 0.7, 'dive': 0.7, 'cc': 0.4}, 'reason': 'Supports an early snowball plan'},
    'scaling': {'label': 'Scaling', 'weights': {'scaling': 1.2, 'peel': 0.8, 'frontline': 0.5, 'cc': 0.4}, 'reason': 'Supports a scaling win condition'},
    'engage': {'label': 'Hard Engage', 'weights': {'engage': 1.3, 'frontline': 0.8, 'cc': 0.8, 'early': 0.2}, 'reason': 'Adds reliable engage'},
    'poke': {'label': 'Poke', 'weights': {'poke': 1.3, 'magic': 0.4, 'physical': 0.3, 'cc': 0.3}, 'reason': 'Supports a poke and siege plan'},
    'protect': {'label': 'Protect Carry', 'weights': {'peel': 1.4, 'cc': 0.8, 'frontline': 0.7, 'scaling': 0.5}, 'reason': 'Protects a carry win condition'},
}

PICK_PHASE_LABELS = {
    'early': 'Early / blind',
    'middle': 'Mid draft',
    'counter': 'Counter pick',
    'final': 'Final comp lock',
}


class DraftRecommender:
    def __init__(self, history: Optional[HistoryStore] = None, matchups: Optional[MatchupDatabase] = None):
        self.history = history or HistoryStore()
        self.matchups = matchups

    def recommend(
        self,
        draft: DraftState,
        side: str,
        role: str,
        limit: int = 5,
        intent: str = 'balanced',
        pick_phase: str = 'middle',
        lane_opponent: str = '',
        needs_boost: Optional[List[str]] = None,
        pool_keys: Optional[set] = None,
        comfort_weight: float = 0.0,
    ) -> List[Dict]:
        own_team = draft.blue if side == 'blue' else draft.red
        enemy_team = draft.red if side == 'blue' else draft.blue

        own_profile = team_totals(own_team.picks)
        needs = missing_needs(own_profile)
        taken = {slugify(name) for name in draft.all_taken_or_banned()}
        ally_names = [champ['name'] for champ in own_team.picks]
        enemy_names = [champ['name'] for champ in enemy_team.picks]
        lane_opponent_data = draft.get_champion(lane_opponent) if lane_opponent else None

        enemy_profile_sources = list(enemy_team.picks)
        if lane_opponent_data and slugify(lane_opponent_data['name']) not in {slugify(n) for n in enemy_names}:
            enemy_profile_sources.append(lane_opponent_data)
            enemy_names.append(lane_opponent_data['name'])
        enemy_profile = team_totals(enemy_profile_sources)

        candidates = []
        for champ in draft.champions:
            if slugify(champ['name']) in taken:
                continue
            if role not in champ['roles']:
                continue
            result = self._score_candidate(
                champ, role, needs, own_profile, enemy_profile,
                ally_names, enemy_names, intent, pick_phase, lane_opponent_data,
                needs_boost or [], pool_keys or set(), comfort_weight,
            )
            candidates.append(result)

        candidates.sort(key=lambda r: r['score'], reverse=True)
        return candidates[:limit]

    def best_picks(self, **kwargs) -> Dict[str, Optional[Dict]]:
        """Phase 8: best theoretical / realistic / comfort picks.

        - theoretical: best raw score ignoring comfort
        - realistic: best score with comfort weighting applied
        - comfort: highest-scoring champion that is in the user's pool
        """
        pool_keys = kwargs.get('pool_keys') or set()
        theoretical_list = self.recommend(**{**kwargs, 'comfort_weight': 0.0, 'limit': 15})
        realistic_list = self.recommend(**{**kwargs, 'limit': 15})

        theoretical = theoretical_list[0] if theoretical_list else None
        realistic = realistic_list[0] if realistic_list else None
        comfort = next((r for r in realistic_list if r['isComfort']), None)
        if comfort is None and pool_keys:
            comfort = next((r for r in theoretical_list if r['isComfort']), None)
        return {'theoretical': theoretical, 'realistic': realistic, 'comfort': comfort}

    def _score_candidate(
        self, champion, role, needs, own_profile, enemy_profile,
        ally_names, enemy_names, intent, pick_phase, lane_opponent_data,
        needs_boost, pool_keys, comfort_weight,
    ) -> Dict:
        profile = champion['profile']
        breakdown = {
            'roleFit': 0, 'needsFill': 0, 'counterEvidence': 0, 'teamSynergy': 0,
            'enemyDraftAnswer': 0, 'laneAnswer': 0, 'intentFit': 0, 'phaseFit': 0,
            'damageBalance': 0, 'ccUtility': 0, 'blindPickSafety': 0, 'comfortBonus': 0,
        }
        reasons: List[str] = []
        evidence_summaries: List[str] = []
        warnings: List[str] = []
        evidence_objects: List[CounterEvidence] = []

        role_index = champion['roles'].index(role) if role in champion['roles'] else 99
        breakdown['roleFit'] = max(0, 12 - role_index * 4)
        if role_index == 0:
            reasons.append(f'Primary {role} pick')
        elif role_index <= 1:
            reasons.append(f'Secondary {role} pick')

        role_hint_bonus = 0.0
        for key, bonus in ROLE_HINTS.get(role, {}).items():
            role_hint_bonus += profile.get(key, 0.0) * bonus
        breakdown['roleFit'] = min(12, breakdown['roleFit'] + round(role_hint_bonus))

        need_weights = {
            'frontline': 1.6, 'engage': 1.4, 'magic': 1.3, 'physical': 1.0,
            'peel': 1.2, 'cc': 1.3, 'poke': 0.7, 'dive': 0.8, 'scaling': 0.9, 'early': 0.7,
        }
        # Archetype-driven boost: emphasize traits the analyzer flagged.
        for trait in needs_boost:
            need_weights[trait] = need_weights.get(trait, 1.0) + 0.8

        fill_score = 0.0
        for key in PROFILE_KEYS:
            fill = min(profile.get(key, 0.0), needs.get(key, 0.0))
            fill_score += fill * need_weights.get(key, 1.0)
        breakdown['needsFill'] = min(25, round(fill_score * 1.5))

        biggest_needs = sorted(needs.items(), key=lambda x: x[1], reverse=True)[:3]
        for need_key, missing_amount in biggest_needs:
            if missing_amount > 1.0 and profile.get(need_key, 0.0) >= 1.5:
                reasons.append(f'Adds {need_key}')

        # -- counter evidence (strict) ------------------------------------- #
        has_confirmed = False
        has_strong = False
        if self.matchups and enemy_names:
            evidence_objects = self.matchups.get_all_evidence_for(champion['name'], enemy_names, role)
            for ev in evidence_objects:
                evidence_summaries.append(ev.summary())
                if ev.is_confirmed_counter:
                    has_confirmed = True
                    breakdown['counterEvidence'] += min(14, round(ev.delta * 2.5))
                    reasons.append(f'Counter to {ev.enemy} ({ev.label})')
                elif ev.label == 'Strong Draft Answer':
                    has_strong = True
                    breakdown['counterEvidence'] += min(10, round(ev.delta * 2.2))
                    reasons.append(f'Strong into {ev.enemy}')
                elif ev.delta >= 1.5:
                    breakdown['counterEvidence'] += min(6, round(ev.delta * 2))
                    reasons.append(f'Slight edge into {ev.enemy}')
        breakdown['counterEvidence'] = min(20, breakdown['counterEvidence'])

        if enemy_names and not evidence_objects:
            warnings.append('No matchup data for enemy champions')

        if lane_opponent_data:
            lane_score, lane_reasons = self._lane_answer_score(profile, lane_opponent_data['profile'])
            breakdown['laneAnswer'] = min(12, round(lane_score))
            if breakdown['laneAnswer'] >= 4:
                reasons.append(f'Answers {lane_opponent_data["name"]}')
            reasons.extend(lane_reasons[:2])

        synergy_score = ally_pair_bonus(champion['name'], ally_names)
        breakdown['teamSynergy'] = min(13, round(synergy_score * 3))
        if synergy_score > 0:
            matched = self._matched_allies(champion['name'], ally_names)
            if matched:
                reasons.append(f'Pairs with {", ".join(matched[:2])}')

        answer_score = 0.0
        if enemy_profile.get('dive', 0.0) >= 4.0:
            anti_dive = profile.get('peel', 0.0) * 0.8 + profile.get('cc', 0.0) * 0.5 + profile.get('frontline', 0.0) * 0.4
            answer_score += anti_dive
            if anti_dive >= 2.0:
                reasons.append('Answers enemy dive')
        if enemy_profile.get('poke', 0.0) >= 4.0:
            anti_poke = profile.get('engage', 0.0) * 0.7 + profile.get('dive', 0.0) * 0.4
            answer_score += anti_poke
            if anti_poke >= 1.8:
                reasons.append('Punishes enemy poke')
        if enemy_profile.get('frontline', 0.0) >= 4.0:
            anti_tank = profile.get('scaling', 0.0) * 0.4 + max(profile.get('magic', 0.0), profile.get('physical', 0.0)) * 0.3
            answer_score += anti_tank
            if anti_tank >= 1.5:
                reasons.append('Handles frontline')
        if enemy_profile.get('frontline', 0.0) < 3.0 and sum(enemy_profile.values()) > 0:
            squishy_punish = profile.get('dive', 0.0) * 0.5 + profile.get('engage', 0.0) * 0.3
            answer_score += squishy_punish
            if squishy_punish >= 1.5:
                reasons.append('Punishes squishy comp')
        breakdown['enemyDraftAnswer'] = min(12, round(answer_score))

        team_magic = own_profile.get('magic', 0.0)
        team_physical = own_profile.get('physical', 0.0)
        champ_magic = profile.get('magic', 0.0)
        champ_physical = profile.get('physical', 0.0)

        if team_physical > team_magic + 3.0 and champ_magic > champ_physical + 0.5:
            breakdown['damageBalance'] = min(8, round((champ_magic - champ_physical) * 2))
            reasons.append('Balances damage (adds AP)')
        elif team_magic > team_physical + 3.0 and champ_physical > champ_magic + 0.5:
            breakdown['damageBalance'] = min(8, round((champ_physical - champ_magic) * 2))
            reasons.append('Balances damage (adds AD)')
        elif abs(team_magic - team_physical) <= 3.0:
            breakdown['damageBalance'] = 2

        projected = {key: own_profile.get(key, 0.0) + profile.get(key, 0.0) for key in PROFILE_KEYS}
        proj_warnings = draft_warnings(projected)
        if 'Too AD-heavy' in proj_warnings and champ_physical > champ_magic + 1.0:
            breakdown['damageBalance'] = max(0, breakdown['damageBalance'] - 4)
            warnings.append('Would make team more AD-heavy')
        if 'Too AP-heavy' in proj_warnings and champ_magic > champ_physical + 1.0:
            breakdown['damageBalance'] = max(0, breakdown['damageBalance'] - 4)
            warnings.append('Would make team more AP-heavy')

        cc_need = needs.get('cc', 0.0)
        if cc_need > 2.0:
            breakdown['ccUtility'] = min(5, round(profile.get('cc', 0.0) * 1.2))

        positive_stats = [v for v in profile.values() if v >= 1.5]
        breakdown['blindPickSafety'] = min(5, len(positive_stats))

        breakdown['intentFit'] = self._intent_fit_score(profile, intent)
        if intent == 'counter' and lane_opponent_data:
            breakdown['intentFit'] = max(4, min(10, breakdown['laneAnswer']))
        if breakdown['intentFit'] >= 5:
            reasons.append(INTENT_PROFILES.get(intent, INTENT_PROFILES['balanced'])['reason'])

        breakdown['phaseFit'] = self._phase_fit_score(
            breakdown, pick_phase, role_index, len(warnings), bool(lane_opponent_data)
        )
        if breakdown['phaseFit'] >= 5:
            reasons.append(self._phase_reason(pick_phase))

        # -- comfort (Phase 8) --------------------------------------------- #
        is_comfort = slugify(champion['name']) in pool_keys
        favorite = self.history.favorite_bonus(champion['name'])
        comfort_points = 0.0
        if comfort_weight > 0:
            if is_comfort:
                comfort_points += COMFORT_MAX_BONUS * comfort_weight
            comfort_points += favorite * comfort_weight
        breakdown['comfortBonus'] = int(round(min(COMFORT_MAX_BONUS, comfort_points)))
        if is_comfort and breakdown['comfortBonus'] > 0:
            reasons.append('In your champion pool')

        total = sum(breakdown.values())
        total = int(clamp(total, 0, 100))

        reason_type = self._determine_reason_type(breakdown, evidence_objects, has_confirmed, has_strong)

        if total >= 65 or has_confirmed:
            confidence = 'High'
        elif total >= 40:
            confidence = 'Medium'
        else:
            confidence = 'Low'

        reasons = self._dedupe(reasons)[:6]
        priority_prefixes = ('Answers ', 'Counter to ', 'Strong into ', 'Slight edge into ',
                             'Has tools ', 'Can punish ', 'Can pressure ')
        priority_reasons = [r for r in reasons if r.startswith(priority_prefixes)]
        strategic_reasons = [
            r for r in reasons
            if not r.startswith('Primary ') and not r.startswith('Secondary ')
        ]
        short_reason = (
            priority_reasons[0] if priority_reasons
            else strategic_reasons[0] if strategic_reasons
            else (reasons[0] if reasons else 'Fits role requirements')
        )

        return {
            'champion': champion['name'],
            'championData': champion,
            'role': role,
            'score': total,
            'confidence': confidence,
            'reasonType': reason_type,
            'reasonLabel': REASON_LABELS.get(reason_type, 'Draft Suggestion'),
            'shortReason': short_reason,
            'scoreBreakdown': breakdown,
            'reasons': reasons,
            'evidence': evidence_summaries,
            'warnings': warnings,
            'matchupCount': len(evidence_objects),
            'isComfort': is_comfort,
            'intent': intent,
            'pickPhase': pick_phase,
            'laneOpponent': lane_opponent_data['name'] if lane_opponent_data else '',
        }

    def _determine_reason_type(self, breakdown, evidence, has_confirmed, has_strong) -> str:
        # Phase 7: labels gated on real evidence, not just score math.
        if has_confirmed:
            return 'confirmed_counter'
        if has_strong:
            return 'strong_draft_answer'
        if evidence and breakdown['counterEvidence'] >= 4:
            return 'possible_answer'
        if breakdown['teamSynergy'] >= 8:
            return 'synergy_pick'
        if breakdown.get('laneAnswer', 0) >= 8:
            return 'strong_draft_answer'
        if breakdown.get('intentFit', 0) >= 8:
            return 'composition_fit'
        if breakdown['needsFill'] >= 10:
            return 'composition_fit'
        if breakdown['enemyDraftAnswer'] >= 6:
            return 'composition_fit'
        return 'safe_blind'

    def _intent_fit_score(self, profile, intent) -> int:
        intent_data = INTENT_PROFILES.get(intent, INTENT_PROFILES['balanced'])
        weights = intent_data.get('weights', {})
        if not weights:
            return 3
        score = 0.0
        for key, weight in weights.items():
            score += profile.get(key, 0.0) * weight
        return min(10, round(score))

    def _phase_fit_score(self, breakdown, pick_phase, role_index, warning_count, has_lane_opponent) -> int:
        primary_role_bonus = 2 if role_index == 0 else 0
        if pick_phase == 'early':
            raw = breakdown['blindPickSafety'] + primary_role_bonus + min(3, breakdown['roleFit'] // 4)
            return max(0, min(10, raw - warning_count))
        if pick_phase == 'middle':
            raw = breakdown['needsFill'] * 0.22 + breakdown['teamSynergy'] * 0.28 + primary_role_bonus
            return min(10, round(raw))
        if pick_phase == 'counter':
            raw = breakdown['laneAnswer'] * 0.55 + breakdown['counterEvidence'] * 0.25
            if has_lane_opponent:
                raw += 2
            return min(10, round(raw))
        if pick_phase == 'final':
            raw = breakdown['needsFill'] * 0.20 + breakdown['damageBalance'] * 0.45 + breakdown['ccUtility'] * 0.45
            return min(10, round(raw))
        return 3

    def _phase_reason(self, pick_phase) -> str:
        return {
            'early': 'Works as an early blind pick',
            'middle': 'Fits the current rotation',
            'counter': 'Fits a counter-pick window',
            'final': 'Completes the composition',
        }.get(pick_phase, 'Fits the draft phase')

    def _lane_answer_score(self, profile, enemy_profile):
        score = 0.0
        reasons: List[str] = []
        if enemy_profile.get('dive', 0.0) >= 1.5:
            value = profile.get('peel', 0.0) * 1.0 + profile.get('cc', 0.0) * 0.8 + profile.get('frontline', 0.0) * 0.4
            score += value
            if value >= 3.0:
                reasons.append('Has tools into dive pressure')
        if enemy_profile.get('poke', 0.0) >= 2.0:
            value = profile.get('engage', 0.0) * 0.9 + profile.get('dive', 0.0) * 0.6
            score += value
            if value >= 2.5:
                reasons.append('Can punish poke windows')
        if enemy_profile.get('scaling', 0.0) >= 2.5:
            value = profile.get('early', 0.0) * 0.8 + profile.get('engage', 0.0) * 0.4
            score += value
            if value >= 2.2:
                reasons.append('Can pressure before scaling')
        if enemy_profile.get('frontline', 0.0) >= 2.5:
            value = max(profile.get('magic', 0.0), profile.get('physical', 0.0)) * 0.5 + profile.get('scaling', 0.0) * 0.5
            score += value
            if value >= 2.4:
                reasons.append('Has damage profile into frontline')
        if enemy_profile.get('cc', 0.0) >= 1.5:
            value = profile.get('poke', 0.0) * 0.5 + profile.get('frontline', 0.0) * 0.3 + profile.get('scaling', 0.0) * 0.2
            score += value
            if value >= 2.0:
                reasons.append('Can play around enemy CC threat')
        if max(enemy_profile.get('magic', 0.0), enemy_profile.get('physical', 0.0)) >= 2.5:
            value = profile.get('early', 0.0) * 0.4 + profile.get('cc', 0.0) * 0.4 + profile.get('poke', 0.0) * 0.3
            score += value
        return min(12.0, score), reasons

    def _matched_allies(self, champion_name, ally_names) -> List[str]:
        matched = []
        c_key = slugify(champion_name)
        for ally in ally_names:
            a_key = slugify(ally)
            if ALLY_PAIR_BONUSES.get((c_key, a_key), 0) or ALLY_PAIR_BONUSES.get((a_key, c_key), 0):
                matched.append(ally)
        return matched

    def _dedupe(self, items) -> List[str]:
        seen = set()
        result = []
        for item in items:
            key = item.lower()
            if key not in seen:
                seen.add(key)
                result.append(item)
        return result
