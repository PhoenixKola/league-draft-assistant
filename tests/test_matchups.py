from src.matchups import MatchupDatabase


def test_no_data_means_no_evidence(db):
    matchups = MatchupDatabase(db)
    assert matchups.has_data is False
    assert matchups.get_counter_evidence('Syndra', 'Zed', 'mid') is None


def test_below_min_games_yields_no_evidence(db):
    db.add_matchup({
        'champion': 'Syndra', 'enemy': 'Zed', 'role': 'MID',
        'games': 10, 'championWinRate': 60.0, 'enemyWinRate': 40.0,
        'delta': 20.0, 'source': 'test', 'patch': '16.21', 'lastUpdated': 'now',
    })
    matchups = MatchupDatabase(db)
    assert matchups.get_counter_evidence('Syndra', 'Zed', 'mid') is None


def test_confirmed_counter_thresholds(db):
    db.add_matchup({
        'champion': 'Syndra', 'enemy': 'Zed', 'role': 'MID',
        'games': 6000, 'championWinRate': 56.0, 'enemyWinRate': 50.0,
        'delta': 6.0, 'source': 'test', 'patch': '16.21', 'lastUpdated': 'now',
    })
    matchups = MatchupDatabase(db)
    evidence = matchups.get_counter_evidence('Syndra', 'Zed', 'mid')
    assert evidence is not None
    assert evidence.is_confirmed_counter is True
    assert evidence.label == 'Confirmed Counter'
    assert evidence.confidence == 'High'


def test_strong_answer_below_confirmed_threshold(db):
    db.add_matchup({
        'champion': 'Syndra', 'enemy': 'Zed', 'role': 'MID',
        'games': 1200, 'championWinRate': 52.5, 'enemyWinRate': 50.0,
        'delta': 2.5, 'source': 'test', 'patch': '16.21', 'lastUpdated': 'now',
    })
    matchups = MatchupDatabase(db)
    evidence = matchups.get_counter_evidence('Syndra', 'Zed', 'mid')
    assert evidence.is_confirmed_counter is False
    assert evidence.label == 'Strong Draft Answer'


def test_save_computed_matchup_persists_and_reloads(db):
    matchups = MatchupDatabase(db)
    assert matchups.has_data is False
    matchups.save_computed_matchup({
        'champion': 'Syndra', 'enemy': 'Zed', 'role': 'MID',
        'games': 6000, 'championWinRate': 56.0, 'enemyWinRate': 50.0,
        'delta': 6.0, 'source': 'computed', 'patch': '16.21', 'lastUpdated': 'now',
    })
    assert matchups.has_data is True
    assert matchups.get_counter_evidence('Syndra', 'Zed', 'mid') is not None
