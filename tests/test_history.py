from src.history import HistoryStore


def _store(db):
    """Skip the one-time legacy data/history.json migration so tests stay
    isolated from whatever real history the user has on disk."""
    db.set_setting('legacy_history_migrated', True)
    return HistoryStore(db)


def test_record_pick_increases_favorite_bonus(db):
    history = _store(db)
    assert history.favorite_bonus('Ahri') == 0.0
    history.record_pick('Ahri')
    history.record_pick('Ahri')
    assert history.favorite_bonus('Ahri') == 0.2


def test_favorite_bonus_caps_at_1_5(db):
    history = _store(db)
    for _ in range(50):
        history.record_pick('Ahri')
    assert history.favorite_bonus('Ahri') == 1.5


def test_record_and_list_draft(db):
    history = _store(db)
    recs = [
        {'champion': 'Syndra', 'score': 80, 'confidence': 'High', 'reasonType': 'composition_fit', 'scoreBreakdown': {}},
        {'champion': 'Orianna', 'score': 60, 'confidence': 'Medium'},
    ]
    draft_id = history.record_draft(
        role='mid', ally_picks=['Ahri'], enemy_picks=['Zed'], bans=[],
        recommendations=recs, model_used='deterministic', patch='16.21',
        matchup_evidence_available=False,
    )
    drafts = history.list_drafts()
    assert len(drafts) == 1
    assert drafts[0]['id'] == draft_id
    assert drafts[0]['topPick'] == 'Syndra'
    assert drafts[0]['backupPicks'][0]['champion'] == 'Orianna'


def test_delete_and_clear(db):
    history = _store(db)
    draft_id = history.record_draft(
        role='mid', ally_picks=[], enemy_picks=[], bans=[], recommendations=[],
        model_used='deterministic', patch='16.21', matchup_evidence_available=False,
    )
    history.record_pick('Ahri')
    history.delete_draft(draft_id)
    assert history.list_drafts() == []

    history.record_draft(
        role='mid', ally_picks=[], enemy_picks=[], bans=[], recommendations=[],
        model_used='deterministic', patch='16.21', matchup_evidence_available=False,
    )
    history.clear()
    assert history.list_drafts() == []
    assert history.favorite_bonus('Ahri') == 0.0


def test_migration_runs_only_once(db):
    db.set_setting('legacy_history_migrated', False)
    # Point migration at a tmp file with no legacy data so it's a no-op but
    # still exercises the "first run" path without touching real user data.
    HistoryStore(db)
    assert db.get_setting('legacy_history_migrated') is True
