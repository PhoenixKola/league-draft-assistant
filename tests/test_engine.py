from src.engine import DraftInput, Engine, Pick, Player
from src.stats import Match, Model, backtest
from tests.conftest import make_matches


def suggestions(engine, player=None, **kw):
    return {p['champion']: p for p in engine.analyze(DraftInput(**{'side': 'blue', 'role': 'mid', **kw}), player or Player())['picks']}


def score(engine, champion, **kw):
    """Score of one champion, found by blocking everyone who would outrank it."""
    unavailable = set()
    for _ in range(80):
        found = suggestions(engine, unavailable=list(unavailable), **kw)
        if champion in found:
            return found[champion]
        unavailable |= set(found)
    raise AssertionError('never suggested')


def test_winning_matchup_raises_and_losing_matchup_lowers_the_score(trained):
    a, b, _ = trained.planted
    good, bad = score(trained, a, red=[Pick(b, 'mid')]), score(trained, b, red=[Pick(a, 'mid')])
    assert good['score'] > 58 and any('lane' in f['key'] or 'vs' in f['key'] for f in good['factors'] if f['points'] > 0)
    assert bad['score'] < 45 and any(f['points'] < 0 for f in bad['factors'])
    assert bad['risks']


def test_a_losing_matchup_is_worse_than_an_unknown_one(trained):
    a, b, _ = trained.planted
    assert score(trained, b, red=[Pick(a, 'mid')])['score'] < score(trained, b)['score'] - 4


def test_strong_champion_ranks_first_in_its_role(trained):
    assert trained.tier_list()['top'][0]['champion'] == trained.planted[2]


def test_score_is_explained_by_its_factors(trained, key):
    for p in trained.analyze(DraftInput('blue', 'top', red=[Pick(key('Ahri'), 'mid')]), Player())['picks']:
        assert abs(50 + sum(f['points'] for f in p['factors']) - p['score']) <= 2 or p['score'] in (1, 99)
        assert p['reasons']


def test_small_samples_cannot_look_like_strong_matchups():
    model = Model()
    for i in range(6):
        model.add(Match(f'{i}', '16.24', 'e', 't', (1, 2, 3, 4, 5), (6, 7, 8, 9, 10), (), True, 0))
    edge, games, wins = model.vs_edge(3, 2, 8, 2)
    assert (games, wins) == (6, 6) and edge < 0.1


def test_thin_matchups_are_described_as_thin(trained):
    a, b, _ = trained.planted
    trained.model.vs[(a, 2, b, 2)] = [9, 9]
    found = score(trained, a, red=[Pick(b, 'mid')])
    assert any('won 9 of 9' in r for r in found['reasons']) or not any('Beats' in r for r in found['reasons'])


def test_matchups_are_mirrored(trained):
    a, b, _ = trained.planted
    m = trained.model
    assert abs(m.vs_edge(a, 2, b, 2)[0] + m.vs_edge(b, 2, a, 2)[0]) < 1e-9


def test_backtest_finds_planted_signal_and_not_noise(catalog):
    def edge(blue, red):
        return min(0.95, max(0.05, 0.5 + 0.08 * (sum(k % 2 for k in blue) - sum(k % 2 for k in red))))
    matches = make_matches(catalog, 6000, edge=edge)
    real = backtest(matches)
    assert real['accuracy'] - real['margin'] > real['baseline']
    noise = backtest(make_matches(catalog, 6000, seed=9))
    assert abs(noise['accuracy'] - 50) < 5
    assert real['logLoss'] < real['baselineLogLoss'] and noise['scale'] < real['scale']
    assert not backtest(matches[:50])['ok']


def test_used_banned_and_fearless_champions_are_never_suggested(catalog, key):
    engine, blocked = Engine(catalog), [key(n) for n in ('Ahri', 'Syndra', 'Orianna', 'Zed')]
    result = engine.analyze(DraftInput('blue', 'mid', blue=[], red=[Pick(blocked[0])], bans=[blocked[1]], unavailable=blocked[2:]), Player())
    shown = {p['champion'] for p in result['picks']} | {b['champion'] for b in result['bans']}
    assert not shown & set(blocked)


def test_works_without_any_match_data_and_claims_no_win_rates(catalog, key):
    result = Engine(catalog).analyze(DraftInput('blue', 'mid', red=[Pick(key('Zed'), 'mid')]), Player())
    assert len(result['picks']) >= 5 and result['edge'] is None and not result['hasData']
    assert not any('%' in r for p in result['picks'] for r in p['reasons'])


def test_roles_are_assigned_sensibly_and_uniquely(catalog, key):
    picks = [Pick(key(n)) for n in ('Thresh', 'Jinx', 'Lee Sin', 'Ornn', 'Ahri')]
    result = Engine(catalog).analyze(DraftInput('blue', 'mid', blue=picks), Player())
    assert result['roles']['blue'] == ['support', 'adc', 'jungle', 'top', 'mid']


def test_all_physical_team_is_warned_and_steered_to_magic(catalog, key):
    team = [Pick(key('Darius'), 'top'), Pick(key("Kha'Zix"), 'jungle'), Pick(key('Draven'), 'adc'), Pick(key('Pyke'), 'support')]
    result = Engine(catalog).analyze(DraftInput('blue', 'mid', blue=team), Player())
    assert any('physical' in w.lower() for w in result['comp']['blue']['warnings'])
    assert sum(catalog.by_key[p['champion']]['damage'] == 'magic' for p in result['picks'][:3]) >= 2


def test_comfort_raises_pool_champions(catalog, key):
    engine, k = Engine(catalog), key('Annie')
    plain = score(engine, k)['score']
    boosted = suggestions(engine, Player(pool={'mid': {k}}, personal={}, comfort=1.0))
    assert k in boosted and boosted[k]['score'] > plain


def test_plan_changes_the_order(catalog):
    engine = Engine(catalog)
    assert list(suggestions(engine, intent='early')) != list(suggestions(engine, intent='scaling'))


def test_analysis_is_fast(trained, key):
    import time
    d = DraftInput('blue', 'mid', blue=[Pick(key('Vi')), Pick(key('Jinx'))], red=[Pick(key('Ahri')), Pick(key('Ornn')), Pick(key('Leona'))], open_roles=True)
    trained.analyze(d, Player())
    t = time.perf_counter()
    trained.analyze(d, Player())
    assert time.perf_counter() - t < 0.25
