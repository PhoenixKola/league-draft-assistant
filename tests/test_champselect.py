import pytest

from src.champselect import ChampSelectSession, phase_name
from src.history import HistoryStore
from src.matchups import MatchupDatabase
from src.recommender import DraftRecommender


def _session(champions, db):
    db.set_setting('legacy_history_migrated', True)
    history = HistoryStore(db)
    matchups = MatchupDatabase(db)
    recommender = DraftRecommender(history, matchups)
    return ChampSelectSession(champions, recommender)


def test_phase_names_cover_all_20_steps():
    assert phase_name(0) == 'Ban Phase 1'
    assert phase_name(5) == 'Ban Phase 1'
    assert phase_name(6) == 'Pick Phase 1'
    assert phase_name(11) == 'Pick Phase 1'
    assert phase_name(12) == 'Ban Phase 2'
    assert phase_name(15) == 'Ban Phase 2'
    assert phase_name(16) == 'Pick Phase 2'
    assert phase_name(19) == 'Pick Phase 2'


def test_requires_side_before_starting(champions, db):
    session = _session(champions, db)
    assert session.started is False
    with pytest.raises(ValueError):
        session.choose_side('purple')
    session.choose_side('blue')
    assert session.started is True
    assert session.enemy_side == 'red'


def test_my_enemy_mapping_blue_side(champions, db):
    session = _session(champions, db)
    session.choose_side('blue')
    # Step 1 is a blue ban -> my ban.
    assert session.is_my_turn is True
    assert session.action_label() == 'My Ban'
    session.submit(champions[0]['name'])
    # Step 2 is a red ban -> enemy ban.
    assert session.is_my_turn is False
    assert session.action_label() == 'Enemy Ban'


def test_my_enemy_mapping_red_side(champions, db):
    session = _session(champions, db)
    session.choose_side('red')
    assert session.is_my_turn is False
    assert session.action_label() == 'Enemy Ban'
    session.submit(champions[0]['name'])
    assert session.is_my_turn is True
    assert session.action_label() == 'My Ban'


def test_suggestions_empty_on_enemy_turn(champions, db):
    session = _session(champions, db)
    session.choose_side('red')
    # Blue (enemy) bans first -> no suggestions for me.
    assert session.suggestions() == []


def test_ban_suggestions_labelled_ban_threat(champions, db):
    session = _session(champions, db)
    session.choose_side('blue')
    suggestions = session.suggestions(limit=5)
    assert suggestions, 'expected ban suggestions on my first ban'
    assert all(s['type'] == 'Ban Threat' for s in suggestions)
    assert all(s['reason'] for s in suggestions)
    scores = [s['score'] for s in suggestions]
    assert scores == sorted(scores, reverse=True)


def test_pick_suggestions_use_open_roles(champions, db):
    session = _session(champions, db)
    session.choose_side('blue')
    # Play through all 6 first-phase bans to reach B1 (my pick).
    for _ in range(6):
        champ = next(c for c in champions if session.legal(c['name']))
        session.submit(champ['name'])
    assert session.action_label() == 'My Pick'
    suggestions = session.suggestions(limit=5)
    assert suggestions
    open_roles = set(session.open_roles('blue'))
    for s in suggestions:
        assert s['role'] in open_roles
        assert s['type'] in ('Counter', 'Synergy', 'Comp Fit', 'Safe Pick')


def test_open_roles_shrink_as_picks_lock(champions, db):
    session = _session(champions, db)
    session.choose_side('blue')
    assert len(session.open_roles('blue')) == 5
    ornn = next(c for c in champions if c['name'] == 'Ornn')
    session.sim.draft.add('blue', 'pick', ornn['name'])
    remaining = session.open_roles('blue')
    assert 'top' not in remaining
    assert len(remaining) == 4


def test_undo_and_reset_keep_side(champions, db):
    session = _session(champions, db)
    session.choose_side('red')
    session.submit(champions[0]['name'])
    assert session.undo() is True
    assert session.sim.cursor == 0
    assert session.my_side == 'red'
    session.submit(champions[0]['name'])
    session.reset()
    assert session.sim.cursor == 0
    assert session.my_side == 'red'
    session.change_side()
    assert session.started is False


def test_full_draft_reaches_summary(champions, db):
    session = _session(champions, db)
    session.choose_side('blue')
    for _ in range(len(session.sim.order)):
        champ = next(c for c in champions if session.legal(c['name']))
        session.submit(champ['name'])
    assert session.complete is True
    assert session.action_label() == 'Draft complete'
    summary = session.final_summary()
    assert summary['mySide'] == 'blue'
    assert len(summary['myTeam']['picks']) == 5
    assert len(summary['enemyTeam']['picks']) == 5
    assert summary['archetype'].get('allyArchetypes')


def test_flex_pick_risks_only_report_enemy(champions, db):
    session = _session(champions, db)
    session.choose_side('blue')
    flex = next(c for c in champions if len(c['roles']) >= 2)
    session.sim.draft.add('red', 'pick', flex['name'])
    risks = session.flex_pick_risks()
    assert any(flex['name'] in r for r in risks)
    # My own flex picks are not a risk to me.
    session.reset()
    session.sim.draft.add('blue', 'pick', flex['name'])
    assert session.flex_pick_risks() == []


def test_suggestions_survive_missing_champion_metadata(champions, db):
    # A champion with no roles/profile must not crash suggestion generation.
    broken = {'id': 'Broken', 'name': 'Broken', 'tags': [], 'roles': [], 'profile': {}}
    session = _session(champions + [broken], db)
    session.choose_side('blue')
    assert isinstance(session.suggestions(limit=5), list)
