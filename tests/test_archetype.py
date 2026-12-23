from src.archetype import DraftArchetypeAnalyzer
from src.knowledge import team_totals


def _by_name(champions, *names):
    lookup = {c['name']: c for c in champions}
    return [lookup[n] for n in names]


def test_no_picks_yields_no_archetypes(champions):
    analyzer = DraftArchetypeAnalyzer()
    result = analyzer.analyze([], [], 'mid')
    assert result['allyArchetypes'] == []
    assert result['allyWeaknesses'] == []
    assert result['summary'] == 'Add picks to detect a draft identity.'


def test_engage_frontline_team_has_no_frontline_weakness(champions):
    analyzer = DraftArchetypeAnalyzer()
    ally = _by_name(champions, 'Ornn', 'Malphite', 'Nautilus')
    result = analyzer.analyze(ally, [], 'top')
    assert 'No frontline' not in result['allyWeaknesses']


def test_all_carries_team_flags_no_frontline(champions):
    analyzer = DraftArchetypeAnalyzer()
    ally = _by_name(champions, 'Jhin', 'Kaisa', 'Zed')
    result = analyzer.analyze(ally, [], 'adc')
    assert 'No frontline' in result['allyWeaknesses']
    assert 'frontline' in result['recommendedNeeds']


def test_enemy_dive_threat_recommends_peel_and_cc(champions):
    analyzer = DraftArchetypeAnalyzer()
    ally = _by_name(champions, 'Jhin')
    enemy = _by_name(champions, 'Vi', 'Yasuo', 'Camille')
    enemy_profile = team_totals(enemy)
    assert enemy_profile['dive'] >= 5.0, 'fixture must actually trigger the dive-threat path'

    result = analyzer.analyze(ally, enemy, 'adc')
    assert 'Heavy dive threat' in result['enemyThreats']
    assert 'peel' in result['recommendedNeeds']
    assert 'cc' in result['recommendedNeeds']
