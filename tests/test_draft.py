from src.draft import DraftState


def test_add_pick_and_ban(champions):
    draft = DraftState(champions)
    assert draft.add('blue', 'pick', 'Ornn')
    assert draft.add('red', 'ban', 'Ahri')
    assert [c['name'] for c in draft.blue.picks] == ['Ornn']
    assert [c['name'] for c in draft.red.bans] == ['Ahri']


def test_cannot_duplicate_pick(champions):
    draft = DraftState(champions)
    assert draft.add('blue', 'pick', 'Ornn')
    assert not draft.add('red', 'pick', 'Ornn')
    assert not draft.add('blue', 'ban', 'Ornn')


def test_cannot_add_unknown_champion(champions):
    draft = DraftState(champions)
    assert not draft.add('blue', 'pick', 'Not A Champion')


def test_pick_slots_capped_at_five(champions):
    draft = DraftState(champions)
    pickable = [c['name'] for c in champions][:6]
    added = [draft.add('blue', 'pick', name) for name in pickable]
    assert added[:5] == [True] * 5
    assert added[5] is False


def test_remove_frees_the_slot(champions):
    draft = DraftState(champions)
    draft.add('blue', 'pick', 'Ornn')
    assert draft.remove('blue', 'pick', 'Ornn')
    assert draft.can_add('Ornn')


def test_team_snapshot_shape(champions):
    draft = DraftState(champions)
    draft.add('blue', 'pick', 'Ornn')
    snapshot = draft.team_snapshot('blue')
    assert snapshot['picks'] == ['Ornn']
    assert 'profile' in snapshot and 'warnings' in snapshot and 'summary' in snapshot
