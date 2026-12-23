"""Premium NiceGUI interface for League Draft Assistant.

Multi-page dashboard (Draft, Champ Select, Champion Pool, History, Data Status,
Settings) with a Simple/Advanced mode toggle. Business logic lives in the
service layer; this module only renders state and dispatches actions.

Design goals: dark esports dashboard, card-based layout, clear empty/loading/
error states, fast deterministic recommendations that update live, and AI
explanations that run off the UI thread.
"""

from __future__ import annotations

import os
import threading
from typing import Dict, List, Optional

from nicegui import ui

from .archetype import DraftArchetypeAnalyzer
from .champselect import ChampSelectSession
from .config import (
    COACH_PERSONALITIES,
    OLLAMA_MODEL_PRESETS,
    ROLES,
    TARGET_PATCH,
)
from .db import get_db
from .ddragon import DataDragonClient
from .draft import DraftState
from .history import HistoryStore
from .matchups import MatchupDatabase
from .ollama_client import OllamaClient
from .profiles import ChampionProfileService
from .recommender import DraftRecommender, INTENT_PROFILES, PICK_PHASE_LABELS
from .report import build_report, report_to_json, report_to_markdown
from .services import ChampionPoolService, SettingsService
from .summoner import SummonerImporter
from .utils import slugify

from .styles import CSS, badge_class_for, score_color, suggestion_badge_class


# --------------------------------------------------------------------------- #
# Application state
# --------------------------------------------------------------------------- #
class AppState:
    def __init__(self):
        self.db = get_db()
        self.settings = SettingsService(self.db)
        self.client = DataDragonClient()
        self.history = HistoryStore(self.db)
        self.matchups = MatchupDatabase(self.db)
        self.ollama = OllamaClient()
        self.profiles = ChampionProfileService(self.db)
        self.pool = ChampionPoolService(self.db, self.settings)
        self.recommender = DraftRecommender(self.history, self.matchups)
        self.archetype_analyzer = DraftArchetypeAnalyzer()
        self.summoner = SummonerImporter()

        self.champions: List[Dict] = []
        self.draft: Optional[DraftState] = None
        self.champselect: Optional[ChampSelectSession] = None

        # UI preferences (persisted)
        self.ui_mode = self.settings.get('ui_mode', 'simple')
        self.comfort_enabled = self.settings.get('comfort_enabled', True)
        self.comfort_weight = float(self.settings.get('comfort_weight', 0.5))
        self.coach_personality = self.settings.get('coach_personality', 'pro')
        self.ai_mode = self.settings.get('ollama_mode', 'gpu' if self.ollama.require_gpu else 'best')

        # Draft selections
        self.selected_role = 'mid'
        self.selected_side = 'blue'
        self.search_query = ''
        self.draft_intent = 'balanced'
        self.pick_phase = 'middle'
        self.lane_opponent = ''

        # Results
        self.recommendations: List[Dict] = []
        self.best_picks: Dict[str, Optional[Dict]] = {}
        self.archetype: Dict = {}
        self.ai_response = ''
        self.ai_loading = False
        self.ai_used = False
        self.summoner_result: Dict = {}
        self.last_report_md = ''

        self.ollama.set_personality(self.coach_personality)
        self.ollama.set_gpu_required(self.ai_mode == 'gpu')
        self.ollama.enabled = self.ai_mode != 'off'

        self._load_data()
        self.ollama.check_available()
        self.run_recommendations()

    # -- data --------------------------------------------------------------- #
    def _load_data(self):
        self.champions = self.client.load_champions()
        self.draft = DraftState(self.champions)
        self.champselect = ChampSelectSession(self.champions, self.recommender, self.archetype_analyzer)
        self.profiles.seed_all(self.champions)

    def refresh_data(self):
        self.champions = self.client.load_champions(force_refresh=True)
        self.draft = DraftState(self.champions)
        side = self.champselect.my_side if self.champselect else None
        self.champselect = ChampSelectSession(self.champions, self.recommender, self.archetype_analyzer)
        if side:
            self.champselect.choose_side(side)
        self.matchups.reload()
        self.ollama.refresh_runtime_status()
        self.recommendations = []
        self.ai_response = ''
        self.run_recommendations()

    @property
    def patch(self) -> str:
        return self.client.version

    @property
    def champion_count(self) -> int:
        return len(self.champions)

    # -- champion queries --------------------------------------------------- #
    def _taken(self) -> set:
        return {slugify(n) for n in self.draft.all_taken_or_banned()} if self.draft else set()

    def eligible_champions(self, role: str) -> List[Dict]:
        taken = self._taken()
        return [c for c in self.champions if role in c['roles'] and slugify(c['name']) not in taken]

    def filtered_champions(self) -> List[Dict]:
        taken = self._taken()
        query = self.search_query.lower().strip()
        results = []
        for c in self.champions:
            if slugify(c['name']) in taken:
                continue
            if self.selected_role != 'all' and self.selected_role not in c['roles']:
                continue
            if query and query not in c['name'].lower():
                continue
            results.append(c)
        return results

    def pool_keys_for_role(self, role: str) -> set:
        return self.pool.role_keys(role)

    # -- mutations ---------------------------------------------------------- #
    def add_champion(self, name: str, action: str = 'pick') -> bool:
        if self.draft and self.draft.add(self.selected_side, action, name):
            if action == 'pick':
                self.history.record_pick(name)
            self.run_recommendations()
            return True
        return False

    def remove_champion(self, side: str, action: str, name: str):
        if self.draft:
            self.draft.remove(side, action, name)
            self.run_recommendations()

    def clear_draft(self):
        self.draft = DraftState(self.champions)
        self.recommendations = []
        self.best_picks = {}
        self.archetype = {}
        self.ai_response = ''
        self.ai_used = False
        self.run_recommendations()

    # -- recommendations (fast, deterministic, live) ------------------------ #
    def run_recommendations(self):
        if not self.draft:
            return
        own = self.draft.blue if self.selected_side == 'blue' else self.draft.red
        enemy = self.draft.red if self.selected_side == 'blue' else self.draft.blue
        self.archetype = self.archetype_analyzer.analyze(own.picks, enemy.picks, self.selected_role)

        comfort_weight = self.comfort_weight if self.comfort_enabled else 0.0
        pool_keys = self.pool_keys_for_role(self.selected_role)
        kwargs = dict(
            draft=self.draft,
            side=self.selected_side,
            role=self.selected_role,
            intent=self.draft_intent,
            pick_phase=self.pick_phase,
            lane_opponent=self.lane_opponent,
            needs_boost=self.archetype.get('recommendedNeeds', []),
            pool_keys=pool_keys,
            comfort_weight=comfort_weight,
        )
        self.recommendations = self.recommender.recommend(limit=6, **kwargs)
        self.best_picks = self.recommender.best_picks(**kwargs)
        # AI explanation no longer matches the new state.
        self.ai_response = ''
        self.ai_used = False

    def ban_suggestions(self, limit: int = 3) -> List[Dict]:
        """Suggest bans = strongest enemy-role picks available (heuristic)."""
        if not self.draft:
            return []
        enemy_side = 'red' if self.selected_side == 'blue' else 'blue'
        recs = self.recommender.recommend(
            self.draft, enemy_side, self.selected_role, limit=limit,
            intent='balanced', pick_phase='middle',
        )
        return recs

    # -- AI ----------------------------------------------------------------- #
    def _ai_context(self) -> Dict:
        snapshot = self.draft.team_snapshot(self.selected_side)
        enemy_side = 'red' if self.selected_side == 'blue' else 'blue'
        enemy_snapshot = self.draft.team_snapshot(enemy_side)
        return {
            'patch': self.patch,
            'role': self.selected_role,
            'draft_intent': INTENT_PROFILES.get(self.draft_intent, INTENT_PROFILES['balanced'])['label'],
            'pick_phase': PICK_PHASE_LABELS.get(self.pick_phase, self.pick_phase),
            'lane_opponent': self.lane_opponent or 'none',
            'ally_picks': snapshot['picks'],
            'enemy_picks': enemy_snapshot['picks'],
            'bans': snapshot['bans'] + enemy_snapshot['bans'],
            'archetype': self.archetype,
            'recommendations': [
                {
                    'champion': r['champion'], 'role': r['role'], 'score': r['score'],
                    'confidence': r['confidence'], 'reasonType': r['reasonType'],
                    'scoreBreakdown': r['scoreBreakdown'], 'evidence': r['evidence'],
                    'warnings': r['warnings'],
                }
                for r in self.recommendations
            ],
        }

    def run_ai_analysis(self, callback):
        if not self.recommendations:
            self.ai_response = 'Add picks and generate recommendations first.'
            callback()
            return
        self.ai_loading = True
        callback()
        context = self._ai_context()

        def generate():
            self.ai_response = self.ollama.generate_draft_analysis(context)
            self.ai_used = self.ollama.status == 'connected' and not self.ollama.last_block_reason
            self.ai_loading = False
            callback()

        threading.Thread(target=generate, daemon=True).start()

    # -- persistence -------------------------------------------------------- #
    def save_draft(self) -> int:
        snapshot = self.draft.team_snapshot(self.selected_side)
        enemy_side = 'red' if self.selected_side == 'blue' else 'blue'
        enemy_snapshot = self.draft.team_snapshot(enemy_side)
        has_evidence = any(r.get('matchupCount', 0) > 0 for r in self.recommendations)
        return self.history.record_draft(
            role=self.selected_role,
            ally_picks=snapshot['picks'],
            enemy_picks=enemy_snapshot['picks'],
            bans=snapshot['bans'] + enemy_snapshot['bans'],
            recommendations=self.recommendations,
            model_used='ollama' if self.ai_used else 'deterministic',
            patch=self.patch,
            matchup_evidence_available=has_evidence,
            side=self.selected_side,
            archetype=self.archetype,
            coach_personality=self.coach_personality,
            ollama_used=self.ai_used,
            pool_active=self.comfort_enabled,
        )

    def build_report_payload(self) -> Dict:
        snapshot = self.draft.team_snapshot(self.selected_side)
        enemy_side = 'red' if self.selected_side == 'blue' else 'blue'
        enemy_snapshot = self.draft.team_snapshot(enemy_side)
        return build_report(
            patch=self.patch, side=self.selected_side, role=self.selected_role,
            ally_picks=snapshot['picks'], enemy_picks=enemy_snapshot['picks'],
            bans=snapshot['bans'] + enemy_snapshot['bans'],
            recommendations=self.recommendations, archetype=self.archetype,
            model_used='ollama' if self.ai_used else 'deterministic',
            coach_personality=self.coach_personality, ollama_used=self.ai_used,
            ai_text=self.ai_response,
        )

    def restore_draft(self, draft_id: int) -> bool:
        record = self.history.get_draft(draft_id)
        if not record:
            return False
        self.clear_draft()
        self.selected_side = record.get('side', 'blue')
        self.selected_role = record.get('role', 'mid')
        enemy_side = 'red' if self.selected_side == 'blue' else 'blue'
        for name in record.get('allyPicks', []):
            self.draft.add(self.selected_side, 'pick', name)
        for name in record.get('enemyPicks', []):
            self.draft.add(enemy_side, 'pick', name)
        for name in record.get('bans', []):
            self.draft.add(self.selected_side, 'ban', name)
        self.run_recommendations()
        return True

    # -- settings setters --------------------------------------------------- #
    def set_ui_mode(self, mode: str):
        self.ui_mode = mode
        self.settings.set('ui_mode', mode)

    def set_comfort(self, enabled: Optional[bool] = None, weight: Optional[float] = None):
        if enabled is not None:
            self.comfort_enabled = enabled
            self.settings.set('comfort_enabled', enabled)
        if weight is not None:
            self.comfort_weight = weight
            self.settings.set('comfort_weight', weight)
        self.run_recommendations()

    def set_personality(self, personality: str):
        self.coach_personality = personality
        self.ollama.set_personality(personality)
        self.settings.set('coach_personality', personality)

    def set_ai_mode(self, mode: str):
        self.ai_mode = mode
        self.ollama.enabled = mode != 'off'
        self.ollama.set_gpu_required(mode == 'gpu')
        self.settings.set('ollama_mode', mode)
        self.ollama.refresh_runtime_status()

    def set_ollama_model(self, model: str):
        self.ollama.set_model(model)
        self.settings.set('ollama_model', model)
        self.ollama.refresh_runtime_status()

    def set_strategy(self, intent=None, phase=None, opponent=None):
        if intent is not None:
            self.draft_intent = intent
        if phase is not None:
            self.pick_phase = phase
        if opponent is not None:
            self.lane_opponent = opponent or ''
        self.run_recommendations()


state = AppState()


# --------------------------------------------------------------------------- #
# Reusable components
# --------------------------------------------------------------------------- #
def empty_state(icon: str, title: str, subtitle: str = ''):
    with ui.element('div').classes('lda-empty'):
        ui.icon(icon, size='42px').classes('lda-empty-icon')
        ui.label(title).classes('lda-empty-title')
        if subtitle:
            ui.label(subtitle).classes('lda-empty-sub')


def stat_tile(value: str, caption: str, icon: str):
    with ui.element('div').classes('stat-chip'):
        with ui.row().classes('items-center gap-2'):
            ui.icon(icon, size='17px').classes('text-gray-500')
            ui.label(str(value)).classes('stat-value truncate')
        ui.label(caption).classes('stat-caption')


def champion_icon(champ: Dict, css_class: str = 'champion-icon'):
    ui.html(
        f'<img class="{css_class}" src="{state.client.champion_icon_url(champ["id"])}" '
        f'loading="lazy" draggable="false" alt="{champ["name"]}">'
    )


def recommendation_card(rec: Dict, is_top: bool = False, compact: bool = False):
    champ = rec['championData']
    border = 'rgba(47,140,255,0.5)' if is_top else 'var(--line)'
    bg = 'rgba(47,140,255,0.07)' if is_top else 'var(--panel-2)'
    with ui.element('div').style(
        f'background:{bg};border:1px solid {border};border-radius:10px;padding:14px;margin-bottom:8px'
    ):
        with ui.row().classes('items-center gap-3 w-full no-wrap'):
            champion_icon(champ, 'rec-icon')
            with ui.column().classes('gap-0 flex-grow min-w-0'):
                with ui.row().classes('items-center gap-2'):
                    ui.label(rec['champion']).classes('rec-name')
                    if is_top:
                        ui.badge('Best Pick', color='blue').props('dense')
                    if rec.get('isComfort'):
                        ui.badge('Pool', color='amber').props('dense outline')
                ui.label(rec['shortReason']).classes('rec-reason')
            with ui.column().classes('items-end gap-0'):
                ui.label(f'{rec["score"]}').style(
                    f'color:{score_color(rec["score"])};font-size:1.4em;font-weight:800;line-height:1'
                )
                ui.label(rec['confidence']).classes('text-xs text-gray-500')

        with ui.row().classes('mt-2 gap-2 flex-wrap items-center'):
            ui.badge(rec['reasonLabel']).classes(badge_class_for(rec['reasonType'])).props('dense')
            ui.badge(rec['role'].upper(), color='grey-7').props('dense outline')
            if rec['matchupCount'] > 0:
                ui.badge(f'{rec["matchupCount"]} matchup(s)', color='green').props('dense outline')
            elif rec.get('warnings'):
                ui.badge('No counter data', color='orange').props('dense outline')

        if not compact and state.ui_mode == 'advanced':
            with ui.expansion('Score breakdown & evidence').classes('w-full text-xs mt-2').props('dense'):
                _score_breakdown(rec)


def _score_breakdown(rec: Dict):
    breakdown = rec['scoreBreakdown']
    labels = {
        'roleFit': ('Role Fit', 12), 'needsFill': ('Comp Needs', 25),
        'counterEvidence': ('Counter Data', 20), 'teamSynergy': ('Synergy', 13),
        'enemyDraftAnswer': ('Draft Answer', 12), 'laneAnswer': ('Lane Answer', 12),
        'intentFit': ('Intent Fit', 10), 'phaseFit': ('Phase Fit', 10),
        'damageBalance': ('Dmg Balance', 8), 'ccUtility': ('CC/Utility', 5),
        'blindPickSafety': ('Blind Safety', 5), 'comfortBonus': ('Comfort', 8),
    }
    for key, (label, mx) in labels.items():
        val = breakdown.get(key, 0)
        pct = int((val / mx) * 100) if mx > 0 else 0
        with ui.row().classes('items-center gap-2 w-full mb-1 no-wrap'):
            ui.label(label).classes('text-xs text-gray-500').style('width:92px')
            with ui.element('div').classes('score-bar flex-grow'):
                color = '#10b981' if pct >= 60 else ('#f59e0b' if pct >= 30 else '#4b5563')
                ui.element('div').classes('score-bar-fill').style(f'width:{pct}%;background:{color}')
            ui.label(f'{val}').classes('text-xs text-gray-500').style('width:22px;text-align:right')
    if rec.get('evidence'):
        ui.separator().classes('my-2')
        for ev in rec['evidence']:
            ui.label(f'✓ {ev}').classes('text-xs text-green-400')
    if rec.get('warnings'):
        for w in rec['warnings']:
            ui.label(f'⚠ {w}').classes('text-xs text-amber-400')


# --------------------------------------------------------------------------- #
# Top bar + shell
# --------------------------------------------------------------------------- #
@ui.refreshable
def build_topbar():
    with ui.row().classes('w-full items-center top-bar gap-3 no-wrap'):
        ui.icon('shield', size='24px').classes('text-blue-400')
        ui.label('League Draft Assistant').classes('text-lg font-bold text-white')
        ui.badge(f'Patch {state.patch}', color='blue').props('outline')

        o_status = state.ollama.status
        o_color = 'green' if o_status == 'connected' else ('orange' if o_status == 'unavailable' else 'grey')
        ui.badge(f'AI: {o_status.title()}', color=o_color).props('outline')

        m_color = 'green' if state.matchups.has_data else 'orange'
        m_text = state.matchups.status_label if state.matchups.has_data else 'Draft logic'
        ui.badge(m_text, color=m_color).props('outline')

        ui.space()
        ui.toggle(
            {'simple': 'Simple', 'advanced': 'Advanced'},
            value=state.ui_mode,
            on_change=lambda e: _set_mode(e.value),
        ).props('dense unelevated')
        ui.button('Refresh', icon='refresh', on_click=_refresh_all).props('flat dense color=blue-4')


def _set_mode(mode: str):
    state.set_ui_mode(mode)
    refresh_all_pages()


def _refresh_all():
    state.refresh_data()
    refresh_all_pages()
    ui.notify(f'Data refreshed - patch {state.patch}', type='positive')


def refresh_all_pages():
    build_topbar.refresh()
    build_draft_page.refresh()
    build_champselect_page.refresh()
    build_pool_page.refresh()
    build_history_page.refresh()
    build_data_page.refresh()
    build_settings_page.refresh()


def _refresh_draft():
    build_draft_page.refresh()


# --------------------------------------------------------------------------- #
# Draft page
# --------------------------------------------------------------------------- #
@ui.refreshable
def build_draft_page():
    with ui.element('div').classes('app-shell'):
        _draft_left()
        _draft_center()
        _draft_right()


def _draft_left():
    with ui.column().classes('gap-4 panel-stack'):
        with ui.element('div').classes('lda-card'):
            ui.label('1. Your Role').classes('muted-label mb-2')
            with ui.row().classes('gap-2 flex-wrap'):
                for role in ROLES:
                    color = 'blue' if state.selected_role == role else 'grey-8'
                    ui.button(role.upper(), on_click=lambda r=role: _select_role(r)) \
                        .props(f'dense color={color} size=sm').classes('role-btn')

            ui.label('Your Team Side').classes('muted-label mt-4 mb-2')
            with ui.row().classes('gap-2'):
                b = 'blue' if state.selected_side == 'blue' else 'grey-8'
                r = 'red' if state.selected_side == 'red' else 'grey-8'
                ui.button('BLUE', on_click=lambda: _select_side('blue')).props(f'dense color={b} size=sm')
                ui.button('RED', on_click=lambda: _select_side('red')).props(f'dense color={r} size=sm')

        with ui.element('div').classes('lda-card'):
            ui.label('2. Add Champions').classes('section-title mb-1')
            ui.label('Pick for your team, or mark as enemy / ban using the buttons.') \
                .classes('text-xs text-gray-500 mb-2')
            # Built once; typing refreshes only _draft_champion_list so focus is kept.
            search = ui.input(value=state.search_query, placeholder='Search champion...') \
                .props('dense outlined dark clearable').classes('w-full mb-2')
            search.on('update:model-value', lambda e: _update_search(e.args))
            _draft_champion_list()


@ui.refreshable
def _draft_champion_list():
    eligible = state.eligible_champions(state.selected_role)
    filtered = state.filtered_champions()
    ui.label(f'{len(eligible)} eligible for {state.selected_role.upper()} · showing {len(filtered)}') \
        .classes('text-xs text-gray-500 mb-2')
    with ui.scroll_area().style('height: calc(100vh - 380px); min-height: 320px'):
        if not filtered:
            empty_state('search_off', 'No champions match', 'Try a different search or role.')
        for champ in filtered:
            enemy_side = 'red' if state.selected_side == 'blue' else 'blue'
            with ui.element('div').classes('champion-card mb-2'):
                champion_icon(champ)
                with ui.column().classes('gap-0 min-w-0'):
                    ui.label(champ['name']).classes('champion-name')
                    ui.label(', '.join(champ['roles'])).classes('champion-roles')
                ui.button(icon='add', on_click=lambda c=champ: _add(c['name'], 'pick')) \
                    .props('flat dense round size=sm color=blue-4').tooltip('Add to your team')
                ui.button(icon='person_add_disabled',
                          on_click=lambda c=champ, s=enemy_side: _add_to(s, c['name'], 'pick')) \
                    .props('flat dense round size=sm color=red-4').tooltip('Add as enemy')
                ui.button(icon='block', on_click=lambda c=champ: _add(c['name'], 'ban')) \
                    .props('flat dense round size=sm color=grey-5').tooltip('Ban')


def _draft_center():
    with ui.column().classes('gap-4 panel-stack'):
        with ui.element('div').classes('lda-card'):
            with ui.row().classes('items-center justify-between mb-3'):
                ui.label('Draft Board').classes('section-title')
                with ui.row().classes('gap-2'):
                    ui.button('Reset', icon='delete_sweep', on_click=_clear_draft) \
                        .props('flat dense color=red-4 size=sm')
                    ui.button('Save', icon='save', on_click=_save_draft).props('flat dense color=blue-4 size=sm')
                    ui.button('Report', icon='description', on_click=_open_report) \
                        .props('flat dense color=blue-4 size=sm')
            with ui.element('div').classes('team-grid'):
                _team_card('blue')
                _team_card('red')

        # Draft identity / archetype
        with ui.element('div').classes('lda-card'):
            ui.label('Draft Identity').classes('muted-label mb-2')
            arch = state.archetype
            if not arch or (not arch.get('allyArchetypes') and not state.draft.blue.picks and not state.draft.red.picks):
                empty_state('insights', 'No picks yet',
                            'Add champions to detect your comp identity and gaps.')
            else:
                ui.label(arch.get('summary', '')).classes('text-sm text-gray-300')
                with ui.row().classes('gap-2 flex-wrap mt-2'):
                    for tag in arch.get('allyArchetypes', []):
                        ui.badge(tag, color='blue').props('outline dense')
                    for weak in arch.get('allyWeaknesses', []):
                        ui.badge(weak, color='orange').props('outline dense')
                    for threat in arch.get('enemyThreats', []):
                        ui.badge(f'Enemy: {threat}', color='red').props('outline dense')

        if state.ui_mode == 'advanced':
            _strategy_card()


def _strategy_card():
    with ui.element('div').classes('lda-card'):
        ui.label('Draft Strategy').classes('section-title mb-3')
        with ui.row().classes('gap-3 flex-wrap'):
            ui.select({k: v['label'] for k, v in INTENT_PROFILES.items()},
                      value=state.draft_intent, label='Intent',
                      on_change=lambda e: _set_strategy(intent=e.value)) \
                .props('dense outlined dark').classes('flex-grow')
            ui.select(PICK_PHASE_LABELS, value=state.pick_phase, label='Pick phase',
                      on_change=lambda e: _set_strategy(phase=e.value)) \
                .props('dense outlined dark').classes('flex-grow')
            opp = {'': 'No lane opponent'}
            for c in state.champions:
                if state.selected_role in c['roles']:
                    opp[c['name']] = c['name']
            ui.select(opp, value=state.lane_opponent, label='Lane opponent',
                      on_change=lambda e: _set_strategy(opponent=e.value)) \
                .props('dense outlined dark clearable use-input input-debounce=0').classes('flex-grow')


def _team_card(side: str):
    snapshot = state.draft.team_snapshot(side)
    team = state.draft.blue if side == 'blue' else state.draft.red
    is_ally = side == state.selected_side
    label_color = '#2f8cff' if side == 'blue' else '#ff5d6c'
    card_class = 'team-card team-blue' if side == 'blue' else 'team-card team-red'
    with ui.element('div').classes(card_class):
        with ui.row().classes('items-center justify-between mb-3'):
            with ui.row().classes('items-center gap-2'):
                ui.label(f'{side.upper()} TEAM').style(f'color:{label_color};font-size:0.75rem;font-weight:800')
                if is_ally:
                    ui.badge('You', color='blue' if side == 'blue' else 'red').props('dense')
            ui.label(f'{len(team.picks)}/5 picks · {len(team.bans)}/5 bans').classes('text-xs text-gray-500')
        with ui.element('div').classes('slot-grid'):
            with ui.column().classes('gap-2 min-w-0'):
                ui.label('Picks').classes('text-xs text-gray-500')
                for i in range(5):
                    if i < len(team.picks):
                        _slot_row(side, 'pick', team.picks[i])
                    else:
                        ui.label(f'Pick {i+1}').classes('empty-slot')
            with ui.column().classes('gap-2 min-w-0'):
                ui.label('Bans').classes('text-xs text-gray-500')
                for i in range(5):
                    if i < len(team.bans):
                        _slot_row(side, 'ban', team.bans[i])
                    else:
                        ui.label(f'Ban {i+1}').classes('empty-slot')


def _slot_row(side: str, action: str, champ: Dict):
    with ui.element('div').classes('slot-row'):
        if action == 'pick':
            champion_icon(champ)
            ui.label(champ['name']).classes('text-sm font-semibold truncate')
        else:
            ui.icon('block', size='18px').classes('text-red-300')
            ui.label(champ['name']).classes('text-sm text-red-300 line-through truncate')
        ui.space()
        ui.button(icon='close', on_click=lambda: _remove(side, action, champ['name'])) \
            .props('flat dense round size=xs color=grey-6')


def _draft_right():
    with ui.column().classes('gap-4 panel-stack right-panel'):
        with ui.element('div').classes('lda-card'):
            with ui.row().classes('items-center justify-between mb-3'):
                ui.label('Recommendations').classes('section-title')
                ui.button('Ask AI Coach', icon='psychology', on_click=_run_ai) \
                    .props('dense color=blue size=sm')

            if not state.recommendations:
                empty_state('sports_esports', 'No recommendations',
                            'Pick a role and add enemy champions to get targeted picks.')
            else:
                if state.ui_mode == 'advanced' and state.best_picks:
                    _best_picks_row()
                for idx, rec in enumerate(state.recommendations[:5]):
                    recommendation_card(rec, is_top=(idx == 0))

        # AI coach output
        with ui.element('div').classes('lda-card'):
            with ui.row().classes('items-center gap-2 mb-2'):
                ui.icon('smart_toy', size='18px').classes('text-blue-400')
                ui.label('AI Coach').classes('muted-label')
                ui.space()
                ui.badge(COACH_PERSONALITIES.get(state.coach_personality, {}).get('label', ''),
                         color='blue').props('outline dense')
            block_reason = state.ollama.last_block_reason
            if state.ai_loading:
                with ui.row().classes('items-center gap-2'):
                    ui.spinner('dots', size='sm').classes('text-blue-400')
                    ui.label('Analyzing draft...').classes('text-xs text-gray-500')
            elif state.ai_response:
                ui.label(state.ai_response).classes('text-sm text-gray-300 whitespace-pre-wrap')
            elif block_reason and state.ai_mode == 'gpu':
                with ui.element('div').classes('error-banner'):
                    ui.label(block_reason).classes('text-xs text-red-300')
            else:
                empty_state('chat', 'No analysis yet',
                            'Click "Ask AI Coach" for a written explanation. Works offline with a deterministic fallback.')


def _best_picks_row():
    labels = {'theoretical': 'Best Pick', 'realistic': 'With Comfort', 'comfort': 'Comfort Pick'}
    with ui.row().classes('gap-2 w-full mb-3 no-wrap'):
        for key, label in labels.items():
            rec = state.best_picks.get(key)
            with ui.element('div').classes('best-tile flex-grow'):
                ui.label(label).classes('text-xs text-gray-500')
                if rec:
                    ui.label(rec['champion']).classes('text-sm font-bold text-white truncate')
                    ui.label(f'{rec["score"]}/100').style(f'color:{score_color(rec["score"])};font-size:0.8rem;font-weight:700')
                else:
                    ui.label('—').classes('text-sm text-gray-600')


# -- draft actions ---------------------------------------------------------- #
def _select_role(role: str):
    state.selected_role = role
    opp = state.draft.get_champion(state.lane_opponent) if state.lane_opponent else None
    if opp and role not in opp['roles']:
        state.lane_opponent = ''
    state.run_recommendations()
    _refresh_draft()


def _select_side(side: str):
    state.selected_side = side
    state.run_recommendations()
    _refresh_draft()


def _update_search(value):
    # Refresh only the list so the search box keeps focus while typing.
    state.search_query = value or ''
    _draft_champion_list.refresh()


def _add(name: str, action: str):
    if not state.add_champion(name, action):
        ui.notify('Already used or section full', type='warning')
    _refresh_draft()


def _add_to(side: str, name: str, action: str):
    if state.draft and state.draft.add(side, action, name):
        state.run_recommendations()
    else:
        ui.notify('Already used or section full', type='warning')
    _refresh_draft()


def _remove(side: str, action: str, name: str):
    state.remove_champion(side, action, name)
    _refresh_draft()


def _clear_draft():
    state.clear_draft()
    _refresh_draft()
    ui.notify('Draft reset', type='info')


def _set_strategy(intent=None, phase=None, opponent=None):
    state.set_strategy(intent=intent, phase=phase, opponent=opponent)
    _refresh_draft()


def _run_ai():
    state.ollama.refresh_runtime_status()
    _refresh_draft()
    state.run_ai_analysis(lambda: (_refresh_draft(), build_topbar.refresh()))


def _save_draft():
    if not state.recommendations:
        ui.notify('Nothing to save yet', type='warning')
        return
    state.save_draft()
    build_history_page.refresh()
    ui.notify('Draft saved to history', type='positive')


def _open_report():
    report = state.build_report_payload()
    md = report_to_markdown(report)
    state.last_report_md = md
    with ui.dialog() as dialog, ui.card().classes('report-dialog'):
        with ui.row().classes('items-center justify-between w-full'):
            ui.label('Draft Report').classes('text-lg font-bold')
            ui.button(icon='close', on_click=dialog.close).props('flat dense round')
        with ui.scroll_area().classes('report-scroll'):
            ui.markdown(md)
        with ui.row().classes('gap-2'):
            ui.button('Copy Markdown', icon='content_copy',
                      on_click=lambda: (ui.clipboard.write(md), ui.notify('Markdown copied', type='positive'))) \
                .props('flat color=blue-4')
            ui.button('Copy JSON', icon='data_object',
                      on_click=lambda: (ui.clipboard.write(report_to_json(report)), ui.notify('JSON copied', type='positive'))) \
                .props('flat color=blue-4')
    dialog.open()


# --------------------------------------------------------------------------- #
# Champ Select page (tournament draft, Phase 10)
# --------------------------------------------------------------------------- #
@ui.refreshable
def build_champselect_page():
    cs = state.champselect
    with ui.element('div').classes('page-pad'):
        if not cs.started:
            _cs_side_select()
            return

        with ui.element('div').classes('lda-card mb-4'):
            with ui.row().classes('items-center justify-between'):
                with ui.column().classes('gap-0'):
                    with ui.row().classes('items-center gap-2'):
                        ui.label('Champ Select').classes('section-title')
                        side_color = 'blue' if cs.my_side == 'blue' else 'red'
                        ui.badge(f'You: {cs.my_side.upper()} side', color=side_color).props('dense')
                    ui.label('Tournament pick/ban order — suggestions appear on your turns.') \
                        .classes('text-xs text-gray-500')
                with ui.row().classes('gap-2'):
                    ui.button('Undo', icon='undo', on_click=_cs_undo).props('flat dense color=blue-4 size=sm')
                    ui.button('Reset', icon='restart_alt', on_click=_cs_reset).props('flat dense color=red-4 size=sm')
                    ui.button('Change side', icon='swap_horiz', on_click=_cs_change_side) \
                        .props('flat dense color=grey-5 size=sm')

        with ui.element('div').classes('sim-grid'):
            # Current action + champion selector
            with ui.column().classes('gap-4 panel-stack'):
                _cs_action_card()
                if not cs.complete:
                    _cs_selector_card()

            # Board + timeline
            with ui.column().classes('gap-4 panel-stack'):
                with ui.element('div').classes('lda-card'):
                    ui.label('Draft Board').classes('muted-label mb-2')
                    with ui.element('div').classes('team-grid'):
                        _cs_team(mine=True)
                        _cs_team(mine=False)
                _cs_timeline()

            # Suggestions / final summary
            with ui.column().classes('gap-4 panel-stack'):
                _cs_right_panel()


def _cs_side_select():
    with ui.column().classes('items-center w-full'):
        ui.label('Tournament Champ Select').classes('text-xl font-bold text-white mt-8')
        ui.label('Choose your side to start the pro-order draft (6 bans, 6 picks, 4 bans, 4 picks).') \
            .classes('text-sm text-gray-500')
    with ui.element('div').classes('side-select'):
        with ui.element('div').classes('side-card side-card-blue').on('click', lambda: _cs_choose_side('blue')):
            ui.icon('shield', size='40px').style('color:#2f8cff')
            ui.label('BLUE SIDE').style('color:#2f8cff;font-size:1.2rem;font-weight:800')
            ui.label('First pick priority — you lock B1 before the enemy picks.') \
                .classes('text-xs text-gray-500 mt-1')
        with ui.element('div').classes('side-card side-card-red').on('click', lambda: _cs_choose_side('red')):
            ui.icon('shield', size='40px').style('color:#ff5d6c')
            ui.label('RED SIDE').style('color:#ff5d6c;font-size:1.2rem;font-weight:800')
            ui.label('Counter-pick priority — you get the last pick of the draft.') \
                .classes('text-xs text-gray-500 mt-1')


def _cs_action_card():
    cs = state.champselect
    with ui.element('div').classes('lda-card'):
        if cs.complete:
            with ui.element('div').classes('current-action done'):
                ui.icon('check_circle', size='22px').classes('text-green-400')
                ui.label('Draft complete').classes('text-base font-bold text-white')
        else:
            step = cs.current_step
            accent = '#2f8cff' if step.side == 'blue' else '#ff5d6c'
            with ui.element('div').classes('current-action').style(f'border-left-color:{accent}'):
                with ui.column().classes('gap-1'):
                    ui.label(cs.action_label().upper()).style(
                        f'color:{accent};font-size:1.1rem;font-weight:800;line-height:1')
                    with ui.row().classes('gap-2 items-center'):
                        with ui.element('div').classes('step-chip'):
                            ui.label(f'Step {step.index + 1} / {len(cs.sim.order)}')
                        with ui.element('div').classes('step-chip'):
                            ui.label(cs.current_phase())
                        if step.action == 'pick' and cs.is_my_turn:
                            window = 'Counter-pick window' if cs.sim.is_counter_pick_window() else 'Blind pick'
                            with ui.element('div').classes('step-chip'):
                                ui.label(window)
        risks = cs.flex_pick_risks()
        if risks:
            ui.separator().classes('my-2')
            ui.label('Enemy flex-pick risks').classes('text-xs text-gray-500')
            for risk in risks:
                ui.label(f'• {risk}').classes('text-xs text-amber-300')


def _cs_selector_card():
    cs = state.champselect
    with ui.element('div').classes('lda-card cs-selector'):
        step = cs.current_step
        verb = 'ban' if step.action == 'ban' else 'pick'
        who = 'your' if cs.is_my_turn else "the enemy's"
        ui.label(f'Select {who} {verb}').classes('muted-label mb-2')
        # The search input is built once here and NOT rebuilt while typing, so it
        # keeps focus. Only the results list below (_cs_champion_list) refreshes.
        search = ui.input(value=getattr(state, '_cs_query', ''), placeholder='Search champion...') \
            .props('dense outlined dark clearable autofocus').classes('w-full mb-2')
        search.on('update:model-value', lambda e: _cs_search(e.args))
        _cs_champion_list()


@ui.refreshable
def _cs_champion_list():
    cs = state.champselect
    if cs.complete or cs.current_step is None:
        return
    verb = 'ban' if cs.current_step.action == 'ban' else 'pick'
    filtered = _cs_filtered()
    ui.label(f'{len(filtered)} champions available').classes('text-xs text-gray-500 mb-2')
    with ui.scroll_area().classes('cs-scroll'):
        if not filtered:
            empty_state('search_off', 'No champions match', 'Try a different search.')
        for champ in filtered:
            with ui.element('div').classes('champion-card mb-2'):
                champion_icon(champ)
                with ui.column().classes('gap-0 min-w-0'):
                    ui.label(champ['name']).classes('champion-name')
                    ui.label(', '.join(champ.get('roles', []))).classes('champion-roles')
                ui.space()
                ui.button(icon='check', on_click=lambda c=champ: _cs_submit(c['name'])) \
                    .props('flat dense round size=sm color=blue-4').tooltip(f'Lock {verb}')


def _cs_team(mine: bool):
    cs = state.champselect
    side = cs.my_side if mine else cs.enemy_side
    team = cs.my_team() if mine else cs.enemy_team()
    label_color = '#2f8cff' if side == 'blue' else '#ff5d6c'
    card_class = 'team-card team-blue' if side == 'blue' else 'team-card team-red'
    with ui.element('div').classes(card_class):
        with ui.row().classes('items-center gap-2'):
            ui.label('MY TEAM' if mine else 'ENEMY TEAM') \
                .style(f'color:{label_color};font-size:0.75rem;font-weight:800')
            ui.label(f'({side})').classes('text-xs text-gray-500')
        with ui.element('div').classes('slot-grid mt-2'):
            with ui.column().classes('gap-2 min-w-0'):
                ui.label('Picks').classes('text-xs text-gray-500')
                for i in range(5):
                    if i < len(team.picks):
                        with ui.element('div').classes('slot-row'):
                            champion_icon(team.picks[i])
                            ui.label(team.picks[i]['name']).classes('text-sm truncate')
                    else:
                        ui.label(f'Pick {i+1}').classes('empty-slot')
            with ui.column().classes('gap-2 min-w-0'):
                ui.label('Bans').classes('text-xs text-gray-500')
                for i in range(5):
                    if i < len(team.bans):
                        with ui.element('div').classes('slot-row'):
                            ui.icon('block', size='16px').classes('text-red-300')
                            ui.label(team.bans[i]['name']).classes('text-sm text-red-300 line-through truncate')
                    else:
                        ui.label(f'Ban {i+1}').classes('empty-slot')


def _cs_timeline():
    cs = state.champselect
    sim = cs.sim
    with ui.element('div').classes('lda-card'):
        ui.label('Draft Timeline').classes('muted-label mb-2')
        with ui.element('div').classes('timeline'):
            for st in sim.steps():
                done = st.index < sim.cursor
                current = st.index == sim.cursor
                cls = 'tl-step'
                if done:
                    cls += ' tl-done'
                elif current:
                    cls += ' tl-current'
                side_cls = 'tl-blue' if st.side == 'blue' else 'tl-red'
                entry = next((h for h in sim.history if h['step'] == st.index), None)
                pending = 'ME' if st.side == cs.my_side else 'ENEMY'
                with ui.element('div').classes(f'{cls} {side_cls}'):
                    ui.label(st.action[0].upper()).classes('tl-kind')
                    ui.label(entry['champion'] if entry else pending).classes('tl-name')


def _cs_right_panel():
    cs = state.champselect
    if cs.complete:
        _cs_summary_card()
        return
    with ui.element('div').classes('lda-card'):
        if cs.is_my_turn:
            title = 'Ban Suggestions' if cs.current_step.action == 'ban' else 'Pick Suggestions'
            ui.label(title).classes('section-title mb-2')
            comfort = state.comfort_weight if state.comfort_enabled else 0.0
            suggestions = cs.suggestions(
                limit=5, pool_keys_for_role=state.pool.role_keys, comfort_weight=comfort,
            )
            if not suggestions:
                empty_state('sports_esports', 'No suggestions', 'No eligible champions found for this step.')
            for sugg in suggestions:
                _cs_suggestion_card(sugg)
        else:
            ui.label('Suggestions').classes('section-title mb-2')
            with ui.element('div').classes('waiting-note'):
                ui.icon('hourglass_empty', size='20px').classes('text-gray-500')
                ui.label('Enemy team is on the clock. Suggestions return on your turn.')


def _cs_suggestion_card(sugg: Dict):
    with ui.element('div').classes('sugg-card'):
        with ui.row().classes('items-center gap-3 w-full no-wrap'):
            champion_icon(sugg['championData'])
            with ui.column().classes('gap-0 flex-grow min-w-0'):
                with ui.row().classes('items-center gap-2'):
                    ui.label(sugg['champion']).classes('sugg-name')
                    ui.badge(sugg['type']).classes(suggestion_badge_class(sugg['type'])).props('dense')
                    ui.badge(sugg['role'].upper(), color='grey-7').props('dense outline')
                ui.label(sugg['reason']).classes('sugg-reason')
            with ui.column().classes('items-end gap-0'):
                ui.label(str(sugg['score'])).style(
                    f'color:{score_color(sugg["score"])};font-size:1.1rem;font-weight:800;line-height:1')
                ui.button(icon='check', on_click=lambda c=sugg['champion']: _cs_submit(c)) \
                    .props('flat dense round size=sm color=blue-4').tooltip('Lock in')


def _cs_summary_card():
    cs = state.champselect
    summary = cs.final_summary()
    with ui.element('div').classes('lda-card'):
        ui.label('Final Draft Summary').classes('section-title mb-2')
        ui.label(f"My team ({summary['mySide']}): {', '.join(summary['myTeam']['picks'])}") \
            .classes('text-sm text-gray-300')
        ui.label(f"Enemy team: {', '.join(summary['enemyTeam']['picks'])}") \
            .classes('text-sm text-gray-300 mt-1')
        arch = summary['archetype']
        if arch.get('summary'):
            ui.separator().classes('my-2')
            ui.label(arch['summary']).classes('text-sm text-gray-300')
        with ui.row().classes('gap-2 flex-wrap mt-2'):
            for tag in arch.get('allyArchetypes', []):
                ui.badge(tag, color='blue').props('outline dense')
            for weak in arch.get('allyWeaknesses', []):
                ui.badge(weak, color='orange').props('outline dense')
            for threat in arch.get('enemyThreats', []):
                ui.badge(f'Enemy: {threat}', color='red').props('outline dense')


def _cs_filtered() -> List[Dict]:
    cs = state.champselect
    taken = {slugify(n) for n in cs.sim.draft.all_taken_or_banned()}
    q = getattr(state, '_cs_query', '').lower().strip()
    out = []
    for c in state.champions:
        if slugify(c['name']) in taken:
            continue
        if q and q not in c['name'].lower():
            continue
        out.append(c)
    return out


def _cs_choose_side(side: str):
    state.champselect.choose_side(side)
    build_champselect_page.refresh()


def _cs_change_side():
    state.champselect.change_side()
    build_champselect_page.refresh()
    ui.notify('Draft cleared - pick your side', type='info')


def _cs_search(value):
    # Only refresh the results list so the search box keeps focus while typing.
    state._cs_query = value or ''
    _cs_champion_list.refresh()


def _cs_submit(name: str):
    result = state.champselect.submit(name)
    if not result['ok']:
        ui.notify(result['error'], type='warning')
    state._cs_query = ''
    build_champselect_page.refresh()


def _cs_undo():
    state.champselect.undo()
    build_champselect_page.refresh()


def _cs_reset():
    state.champselect.reset()
    build_champselect_page.refresh()
    ui.notify('Draft reset', type='info')


# --------------------------------------------------------------------------- #
# Champion Pool page (Phase 8/9)
# --------------------------------------------------------------------------- #
@ui.refreshable
def build_pool_page():
    with ui.element('div').classes('page-pad'):
        with ui.element('div').classes('lda-card mb-4'):
            with ui.row().classes('items-center justify-between'):
                with ui.column().classes('gap-0'):
                    ui.label('Champion Pool').classes('section-title')
                    ui.label('Your comfort picks influence recommendations when comfort weighting is on.') \
                        .classes('text-xs text-gray-500')
                with ui.row().classes('gap-2'):
                    ui.button('Reset to default', icon='restart_alt', on_click=_pool_reset) \
                        .props('flat dense color=blue-4 size=sm')
                    ui.button('Clear all', icon='delete', on_click=_pool_clear) \
                        .props('flat dense color=red-4 size=sm')

        pool = state.pool.all()
        with ui.element('div').classes('pool-grid'):
            for role in ROLES:
                with ui.element('div').classes('lda-card'):
                    ui.label(role.upper()).classes('section-title mb-2')
                    champs = pool.get(role, [])
                    if not champs:
                        empty_state('add_circle_outline', 'Empty', 'Add a champion below.')
                    with ui.row().classes('gap-2 flex-wrap'):
                        for champ in champs:
                            with ui.element('div').classes('pool-chip'):
                                ui.label(champ).classes('text-xs text-white')
                                ui.button(icon='close', on_click=lambda r=role, c=champ: _pool_remove(r, c)) \
                                    .props('flat dense round size=xs color=grey-5')
                    names = [c['name'] for c in state.champions if role in c['roles']
                             and slugify(c['name']) not in {slugify(x) for x in champs}]
                    add_sel = ui.select(sorted(names), label=f'Add {role}', with_input=True) \
                        .props('dense outlined dark').classes('w-full mt-2')
                    add_sel.on_value_change(lambda e, r=role: _pool_add(r, e.value))

        _summoner_section()


def _summoner_section():
    with ui.element('div').classes('lda-card mt-4'):
        ui.label('Import from Riot ID (optional)').classes('section-title mb-1')
        if not state.summoner.configured:
            with ui.element('div').classes('note-box'):
                ui.label('No Riot API key configured. Add RIOT_API_KEY to your .env to import most-played '
                         'champions. You can still manage your pool manually above.') \
                    .classes('text-xs text-amber-200')
            return
        with ui.row().classes('gap-2 items-end'):
            name_in = ui.input(label='Game name').props('dense outlined dark').classes('flex-grow')
            tag_in = ui.input(label='Tagline', value='EUW').props('dense outlined dark').style('width:110px')
            ui.button('Import', icon='download', on_click=lambda: _summoner_import(name_in.value, tag_in.value)) \
                .props('dense color=blue size=sm')
        result = state.summoner_result
        if result:
            status = result.get('status')
            if status == 'ok':
                ui.label(f'{result["riotId"]} · {result.get("matchesScanned", 0)} matches scanned') \
                    .classes('text-xs text-green-400 mt-2')
                for role, champs in result.get('comfortByRole', {}).items():
                    with ui.row().classes('items-center gap-2 mt-1 flex-wrap'):
                        ui.label(role.upper()).classes('text-xs text-gray-500').style('width:70px')
                        for c in champs:
                            ui.badge(c, color='blue').props('outline dense')
                ui.button('Add these to my pool', icon='playlist_add',
                          on_click=lambda: _summoner_apply(result)).props('dense color=blue size=sm').classes('mt-2')
            else:
                with ui.element('div').classes('error-banner mt-2'):
                    ui.label(result.get('message', 'Import failed.')).classes('text-xs text-red-300')


def _pool_add(role: str, champ):
    if champ:
        state.pool.add(role, champ)
        state.run_recommendations()
        build_pool_page.refresh()


def _pool_remove(role: str, champ: str):
    state.pool.remove(role, champ)
    state.run_recommendations()
    build_pool_page.refresh()


def _pool_reset():
    state.pool.reset()
    state.run_recommendations()
    build_pool_page.refresh()
    ui.notify('Pool reset to default', type='info')


def _pool_clear():
    state.pool.clear()
    state.run_recommendations()
    build_pool_page.refresh()
    ui.notify('Pool cleared', type='info')


def _summoner_import(name: str, tag: str):
    state.summoner_result = {'status': 'loading'}
    build_pool_page.refresh()

    def run():
        state.summoner_result = state.summoner.fetch_profile(name, tag)
        build_pool_page.refresh()

    threading.Thread(target=run, daemon=True).start()
    ui.notify('Importing...', type='ongoing')


def _summoner_apply(result: Dict):
    state.pool.import_pool(result.get('comfortByRole', {}), replace=False)
    state.run_recommendations()
    build_pool_page.refresh()
    ui.notify('Added to your champion pool', type='positive')


# --------------------------------------------------------------------------- #
# History page (Phase 15)
# --------------------------------------------------------------------------- #
@ui.refreshable
def build_history_page():
    with ui.element('div').classes('page-pad'):
        with ui.element('div').classes('lda-card mb-4'):
            with ui.row().classes('items-center justify-between'):
                ui.label('Draft History').classes('section-title')
                ui.button('Clear history', icon='delete', on_click=_history_clear) \
                    .props('flat dense color=red-4 size=sm')
        drafts = state.history.list_drafts(50)
        if not drafts:
            with ui.element('div').classes('lda-card'):
                empty_state('history', 'No saved drafts', 'Save a draft from the Draft tab to see it here.')
            return
        for draft in drafts:
            _history_card(draft)


def _history_card(draft: Dict):
    with ui.element('div').classes('lda-card mb-3'):
        with ui.row().classes('items-center justify-between'):
            with ui.column().classes('gap-0'):
                ui.label(f"{draft.get('topPick', '—')} · {draft.get('role', '').upper()}") \
                    .classes('text-base font-bold text-white')
                ui.label(f"{draft.get('timestamp', '')[:16].replace('T', ' ')} · Patch {draft.get('patch', '?')}") \
                    .classes('text-xs text-gray-500')
            with ui.row().classes('gap-2'):
                ui.button('Restore', icon='restore', on_click=lambda d=draft: _history_restore(d['id'])) \
                    .props('flat dense color=blue-4 size=sm')
                ui.button(icon='delete', on_click=lambda d=draft: _history_delete(d['id'])) \
                    .props('flat dense round color=grey-6 size=sm')
        with ui.row().classes('gap-2 flex-wrap mt-2'):
            if draft.get('topConfidence'):
                ui.badge(f"{draft.get('topConfidence')} · {draft.get('topScore', 0)}", color='blue').props('outline dense')
            ui.badge('Ollama' if draft.get('ollamaUsed') else 'Deterministic', color='grey-7').props('outline dense')
            if draft.get('matchupEvidenceAvailable'):
                ui.badge('Evidence', color='green').props('outline dense')
            for tag in (draft.get('archetype', {}) or {}).get('allyArchetypes', [])[:2]:
                ui.badge(tag, color='violet').props('outline dense')
        ui.label(f"Allies: {', '.join(draft.get('allyPicks', [])) or 'none'}").classes('text-xs text-gray-400 mt-2')
        ui.label(f"Enemies: {', '.join(draft.get('enemyPicks', [])) or 'none'}").classes('text-xs text-gray-400')


def _history_restore(draft_id: int):
    if state.restore_draft(draft_id):
        build_draft_page.refresh()
        ui.notify('Draft restored - see the Draft tab', type='positive')
    else:
        ui.notify('Could not restore draft', type='warning')


def _history_delete(draft_id: int):
    state.history.delete_draft(draft_id)
    build_history_page.refresh()


def _history_clear():
    state.history.clear()
    build_history_page.refresh()
    ui.notify('History cleared', type='info')


# --------------------------------------------------------------------------- #
# Data Status page
# --------------------------------------------------------------------------- #
@ui.refreshable
def build_data_page():
    with ui.element('div').classes('page-pad'):
        with ui.element('div').classes('lda-card mb-4'):
            with ui.row().classes('items-center justify-between'):
                ui.label('Data Status').classes('section-title')
                ui.button('Refresh data', icon='refresh', on_click=_refresh_all).props('dense color=blue size=sm')
            with ui.element('div').classes('status-grid mt-3'):
                stat_tile(str(state.champion_count), 'Champions', 'people')
                stat_tile(state.patch, 'Active patch', 'update')
                stat_tile(TARGET_PATCH or 'latest', 'Target patch', 'flag')
                stat_tile('Offline' if state.client.offline else 'Online', 'Data Dragon', 'cloud')

        with ui.element('div').classes('lda-card mb-4'):
            ui.label('Matchup Evidence').classes('muted-label mb-2')
            ui.label(state.matchups.status_label).classes('text-sm text-white')
            ui.label(state.matchups.status_detail).classes('text-xs text-gray-500 mt-1')
            if state.client.patch_warning:
                with ui.element('div').classes('note-box mt-3'):
                    ui.label(state.client.patch_warning).classes('text-xs text-amber-200')

        with ui.element('div').classes('lda-card'):
            ui.label('AI Runtime').classes('muted-label mb-2')
            runtime = state.ollama.runtime_status
            gpu = runtime['gpu_percent']
            with ui.element('div').classes('runtime-grid'):
                stat_tile(runtime['ollama_status'].title(), 'Ollama', 'memory')
                stat_tile(runtime['processor_mode'], 'Processor', 'developer_board')
                stat_tile(f'{gpu}%' if gpu is not None else 'n/a',
                          'GPU-only ' + ('on' if runtime['gpu_only_enabled'] else 'off'), 'security')
            if runtime['blocked_reason']:
                with ui.element('div').classes('error-banner mt-3'):
                    ui.label(runtime['blocked_reason']).classes('text-xs text-red-300')


# --------------------------------------------------------------------------- #
# Settings page (Phases 11, 14)
# --------------------------------------------------------------------------- #
@ui.refreshable
def build_settings_page():
    with ui.element('div').classes('page-pad'):
        with ui.element('div').classes('settings-grid'):
            # General
            with ui.element('div').classes('lda-card'):
                ui.label('General').classes('section-title mb-3')
                ui.select({'simple': 'Simple Draft Mode', 'advanced': 'Advanced Analyst Mode'},
                          value=state.ui_mode, label='Interface mode',
                          on_change=lambda e: _settings_mode(e.value)) \
                    .props('dense outlined dark').classes('w-full mb-3')
                ui.switch('Comfort weighting (champion pool boost)', value=state.comfort_enabled,
                          on_change=lambda e: _settings_comfort_toggle(e.value))
                ui.label('Comfort strength').classes('text-xs text-gray-500 mt-2')
                ui.slider(min=0, max=1, step=0.1, value=state.comfort_weight,
                          on_change=lambda e: _settings_comfort_weight(e.value)).props('label')

            # AI coach
            with ui.element('div').classes('lda-card'):
                ui.label('AI Coach').classes('section-title mb-3')
                ui.select({k: v['label'] for k, v in COACH_PERSONALITIES.items()},
                          value=state.coach_personality, label='Coach personality',
                          on_change=lambda e: _settings_personality(e.value)) \
                    .props('dense outlined dark').classes('w-full mb-3')
                ui.toggle({'gpu': 'GPU required', 'best': 'Best effort', 'off': 'AI off'},
                          value=state.ai_mode, on_change=lambda e: _settings_ai_mode(e.value)) \
                    .props('dense unelevated').classes('mb-3')
                runtime = state.ollama.runtime_status
                installed = runtime.get('installed_models', [])
                if installed:
                    ui.select(installed,
                              value=runtime['model'] if runtime['model'] in installed else installed[0],
                              label='Model', on_change=lambda e: _settings_model(e.value)) \
                        .props('dense outlined dark').classes('w-full mb-2')
                else:
                    ui.input(value=runtime['model'], label='Model (not verified)') \
                        .props('dense outlined dark readonly').classes('w-full mb-2')
                ui.label('Model presets').classes('text-xs text-gray-500')
                with ui.row().classes('gap-2 flex-wrap'):
                    for key, preset in OLLAMA_MODEL_PRESETS.items():
                        ui.button(preset['label'], on_click=lambda k=key: _settings_preset(k)) \
                            .props('flat dense color=blue-4 size=sm').tooltip(f"{preset['model']} — {preset['hint']}")
                ui.button('Check runtime', icon='speed', on_click=_settings_check_runtime) \
                    .props('flat dense color=blue-4 size=sm').classes('mt-2')

        # Help
        with ui.element('div').classes('lda-card mt-4'):
            ui.label('Help & How It Works').classes('section-title mb-2')
            ui.markdown(
                '- **Simple mode** shows clean recommendation cards. **Advanced mode** adds score '
                'breakdowns, best/comfort picks, and the strategy controls.\n'
                '- Recommendations come from a **deterministic engine**. The AI coach only *explains* '
                'them — it never invents counters, win rates, or champions.\n'
                '- **Confirmed Counter** labels require real matchup evidence (sample size + win-rate '
                'delta). Without data, picks are labelled Composition Fit / Synergy / Safe Blind.\n'
                '- The app works fully **offline** and **without Ollama** (deterministic fallback).'
            ).classes('text-sm text-gray-300')


def _settings_mode(mode: str):
    state.set_ui_mode(mode)
    refresh_all_pages()


def _settings_comfort_toggle(value: bool):
    state.set_comfort(enabled=value)
    build_draft_page.refresh()


def _settings_comfort_weight(value: float):
    state.set_comfort(weight=float(value))
    build_draft_page.refresh()


def _settings_personality(value: str):
    state.set_personality(value)
    build_draft_page.refresh()


def _settings_ai_mode(value: str):
    state.set_ai_mode(value)
    build_topbar.refresh()
    build_settings_page.refresh()


def _settings_model(value: str):
    state.set_ollama_model(value)
    build_settings_page.refresh()


def _settings_preset(key: str):
    state.ollama.set_model_preset(key)
    state.settings.set('ollama_model', state.ollama.model)
    state.ollama.refresh_runtime_status()
    build_settings_page.refresh()
    ui.notify(f'Model set to {state.ollama.model}', type='info')


def _settings_check_runtime():
    state.ollama.refresh_runtime_status()
    build_settings_page.refresh()
    build_topbar.refresh()


# --------------------------------------------------------------------------- #
# App shell
# --------------------------------------------------------------------------- #
def build_ui():
    ui.add_head_html(f'<style>{CSS}</style>')
    ui.add_head_html('<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">')

    build_topbar()

    with ui.tabs().classes('lda-tabs') as tabs:
        t_draft = ui.tab('Draft', icon='dashboard')
        t_sim = ui.tab('Champ Select', icon='sports_esports')
        t_pool = ui.tab('Champion Pool', icon='groups')
        t_history = ui.tab('History', icon='history')
        t_data = ui.tab('Data Status', icon='storage')
        t_settings = ui.tab('Settings', icon='settings')

    with ui.tab_panels(tabs, value=t_draft).classes('lda-panels'):
        with ui.tab_panel(t_draft):
            build_draft_page()
        with ui.tab_panel(t_sim):
            build_champselect_page()
        with ui.tab_panel(t_pool):
            build_pool_page()
        with ui.tab_panel(t_history):
            build_history_page()
        with ui.tab_panel(t_data):
            build_data_page()
        with ui.tab_panel(t_settings):
            build_settings_page()


def run_app():
    build_ui()
    native = os.getenv('LDA_NATIVE', 'true').strip().lower() != 'false'
    if native:
        # Open the desktop window maximized so the draft board uses the full screen.
        try:
            from nicegui import app
            app.native.window_args['maximized'] = True
        except Exception:
            pass
    ui.run(
        title='League Draft Assistant',
        port=int(os.getenv('LDA_PORT', '8080')),
        dark=True,
        reload=False,
        show=not native,
        native=native,
        window_size=(1600, 1000) if native else None,
        binding_refresh_interval=0.5,
        show_welcome_message=False,
    )
