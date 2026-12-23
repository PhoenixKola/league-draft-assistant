from src.report import build_report, report_to_json, report_to_markdown


def _sample_recs():
    return [
        {
            'champion': 'Syndra', 'score': 78, 'confidence': 'High',
            'reasonLabel': 'Confirmed Counter', 'reasonType': 'confirmed_counter',
            'shortReason': 'Counter to Zed', 'reasons': ['Counter to Zed (Confirmed Counter)'],
            'warnings': [], 'evidence': ['Syndra vs Zed (mid): 56.0% WR over 6,000 games'],
            'scoreBreakdown': {'roleFit': 12}, 'matchupCount': 1,
        },
        {'champion': 'Orianna', 'score': 60, 'confidence': 'Medium', 'reasonLabel': 'Composition Fit'},
    ]


def test_build_report_picks_top_recommendation_as_best_pick():
    report = build_report(
        patch='16.21', side='blue', role='mid',
        ally_picks=['Ahri'], enemy_picks=['Zed'], bans=['Yasuo'],
        recommendations=_sample_recs(), archetype={'allyArchetypes': ['Standard comp']},
        model_used='deterministic',
    )
    assert report['bestPick']['champion'] == 'Syndra'
    assert report['backupPicks'][0]['champion'] == 'Orianna'
    assert report['evidenceAvailable'] is True


def test_build_report_handles_no_recommendations():
    report = build_report(
        patch='16.21', side='blue', role='mid',
        ally_picks=[], enemy_picks=[], bans=[],
        recommendations=[], archetype={}, model_used='deterministic',
    )
    assert report['bestPick']['champion'] == ''
    assert report['evidenceAvailable'] is False


def test_report_to_json_round_trips():
    report = build_report(
        patch='16.21', side='blue', role='mid',
        ally_picks=['Ahri'], enemy_picks=[], bans=[],
        recommendations=_sample_recs(), archetype={}, model_used='deterministic',
    )
    import json
    parsed = json.loads(report_to_json(report))
    assert parsed['bestPick']['champion'] == 'Syndra'


def test_report_to_markdown_mentions_no_evidence_when_absent():
    report = build_report(
        patch='16.21', side='blue', role='mid',
        ally_picks=[], enemy_picks=[], bans=[],
        recommendations=[{'champion': 'Orianna', 'score': 50, 'confidence': 'Medium', 'reasonLabel': 'Composition Fit'}],
        archetype={}, model_used='deterministic',
    )
    md = report_to_markdown(report)
    assert 'No confirmed matchup data' in md
    assert 'Orianna' in md
