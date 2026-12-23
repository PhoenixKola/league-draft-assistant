from src.db import Database
from src.draft import DraftState
from src.history import HistoryStore
from src.matchups import MatchupDatabase
from src.recommender import DraftRecommender


def _build(champions, db):
    history = HistoryStore(db)
    matchups = MatchupDatabase(db)
    return DraftRecommender(history, matchups)


def test_recommend_returns_structured_results(champions, db):
    draft = DraftState(champions)
    recommender = _build(champions, db)
    results = recommender.recommend(draft, 'blue', 'mid', limit=5)
    assert results
    top = results[0]
    for key in (
        'champion', 'championData', 'role', 'score', 'confidence',
        'reasonType', 'reasonLabel', 'shortReason', 'scoreBreakdown',
        'reasons', 'evidence', 'warnings', 'matchupCount', 'isComfort',
    ):
        assert key in top
    assert 0 <= top['score'] <= 100
    assert results == sorted(results, key=lambda r: r['score'], reverse=True)


def test_recommend_excludes_taken_or_banned(champions, db):
    draft = DraftState(champions)
    draft.add('blue', 'pick', 'Ahri')
    draft.add('red', 'ban', 'Syndra')
    recommender = _build(champions, db)
    results = recommender.recommend(draft, 'blue', 'mid', limit=20)
    names = {r['champion'] for r in results}
    assert 'Ahri' not in names
    assert 'Syndra' not in names


def test_recommend_only_returns_role_eligible_champions(champions, db):
    draft = DraftState(champions)
    recommender = _build(champions, db)
    results = recommender.recommend(draft, 'blue', 'support', limit=20)
    for r in results:
        assert 'support' in r['championData']['roles']


def test_comfort_weighting_promotes_pool_champion(champions, db):
    draft = DraftState(champions)
    recommender = _build(champions, db)
    pool_keys = {'syndra'}

    without_comfort = recommender.recommend(draft, 'blue', 'mid', limit=20, pool_keys=pool_keys, comfort_weight=0.0)
    with_comfort = recommender.recommend(draft, 'blue', 'mid', limit=20, pool_keys=pool_keys, comfort_weight=1.0)

    syndra_before = next(r for r in without_comfort if r['champion'] == 'Syndra')
    syndra_after = next(r for r in with_comfort if r['champion'] == 'Syndra')
    assert syndra_after['score'] >= syndra_before['score']
    assert syndra_after['isComfort'] is True


def test_best_picks_returns_theoretical_realistic_comfort(champions, db):
    draft = DraftState(champions)
    recommender = _build(champions, db)
    best = recommender.best_picks(draft=draft, side='blue', role='mid', pool_keys={'syndra'}, comfort_weight=1.0)
    assert set(best.keys()) == {'theoretical', 'realistic', 'comfort'}
    assert best['theoretical'] is not None
    assert best['realistic'] is not None


def test_confirmed_counter_requires_real_evidence(champions, db):
    """No matchup data exists for this fixture roster, so nothing may ever be
    labelled 'confirmed_counter' - that label must be evidence-gated, never
    inferred purely from score math."""
    draft = DraftState(champions)
    draft.add('red', 'pick', 'Zed')
    recommender = _build(champions, db)
    results = recommender.recommend(draft, 'blue', 'mid', limit=20)
    assert all(r['reasonType'] != 'confirmed_counter' for r in results)


def test_confirmed_counter_label_appears_with_strong_evidence(champions, db):
    db.add_matchup({
        'champion': 'Syndra', 'enemy': 'Zed', 'role': 'MID',
        'games': 6000, 'championWinRate': 56.0, 'enemyWinRate': 50.0,
        'delta': 6.0, 'source': 'test', 'patch': '16.21', 'lastUpdated': 'now',
    })
    draft = DraftState(champions)
    draft.add('red', 'pick', 'Zed')
    recommender = _build(champions, db)
    results = recommender.recommend(draft, 'blue', 'mid', limit=20)
    syndra = next(r for r in results if r['champion'] == 'Syndra')
    assert syndra['reasonType'] == 'confirmed_counter'
    assert syndra['confidence'] == 'High'
