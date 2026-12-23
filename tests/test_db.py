from src.db import Database


def test_settings_round_trip(db):
    assert db.get_setting('missing', 'fallback') == 'fallback'
    db.set_setting('ui_mode', 'advanced')
    assert db.get_setting('ui_mode') == 'advanced'


def test_pool_add_remove_dedupe(db):
    db.pool_add('mid', 'Ahri')
    db.pool_add('mid', 'Ahri')  # duplicate, should be ignored
    assert db.pool_all() == {'mid': ['Ahri']}
    db.pool_remove('mid', 'Ahri')
    assert db.pool_all() == {}


def test_pick_counts_increment(db):
    db.increment_pick('ahri')
    db.increment_pick('ahri')
    db.increment_pick('syndra')
    assert db.pick_counts() == {'ahri': 2, 'syndra': 1}


def test_drafts_crud(db):
    draft_id = db.add_draft({'timestamp': 'now', 'topPick': 'Ahri'})
    assert db.get_draft(draft_id)['topPick'] == 'Ahri'
    assert len(db.list_drafts()) == 1
    db.delete_draft(draft_id)
    assert db.get_draft(draft_id) is None


def test_corrupt_db_file_recovers(tmp_path):
    path = tmp_path / 'broken.db'
    path.write_bytes(b'not a sqlite file at all')
    db = Database(path=path)
    # Should have recreated a working DB rather than raising.
    db.set_setting('x', 1)
    assert db.get_setting('x') == 1
    assert path.with_suffix('.corrupt').exists()
