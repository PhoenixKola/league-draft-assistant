from src.simulator import DraftSimulator


def test_steps_through_ban_phase_in_order(champions):
    sim = DraftSimulator(champions)
    assert sim.current_step.side == 'blue'
    assert sim.current_step.action == 'ban'
    result = sim.submit(champions[0]['name'])
    assert result['ok'] is True
    assert sim.cursor == 1
    assert sim.current_step.side == 'red'


def test_illegal_submit_is_rejected(champions):
    sim = DraftSimulator(champions)
    sim.submit(champions[0]['name'])
    result = sim.submit(champions[0]['name'])  # already banned
    assert result['ok'] is False
    assert sim.cursor == 1


def test_undo_reverts_state_and_cursor(champions):
    sim = DraftSimulator(champions)
    name = champions[0]['name']
    sim.submit(name)
    assert sim.cursor == 1
    assert sim.undo() is True
    assert sim.cursor == 0
    assert sim.draft.can_add(name)


def test_undo_on_empty_history_is_noop(champions):
    sim = DraftSimulator(champions)
    assert sim.undo() is False
    assert sim.cursor == 0


def test_draft_completes_after_all_steps(champions):
    # Use a champion roster with no duplicate-name collisions for all 20 steps.
    sim = DraftSimulator(champions)
    available = list(champions)
    for _ in range(len(sim.order)):
        champ = next(c for c in available if sim.legal(c['name']))
        sim.submit(champ['name'])
    assert sim.complete is True
    assert sim.current_step is None


def test_flex_pick_risks_detects_multi_role_champions(champions):
    sim = DraftSimulator(champions)
    flex_champ = next(c for c in champions if len(c['roles']) >= 2)
    sim.draft.add('blue', 'pick', flex_champ['name'])
    risks = sim.flex_pick_risks()
    assert any(flex_champ['name'] in r for r in risks)
