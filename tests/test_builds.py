"""Builds, rune import, automatic results and new Riot keys."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src import api as api_module
from src.advice import Advisor
from src.builds import parse_builds
from src.engine import Engine
from src.gear import Gear
from src.live import LiveClient
from src.riot_api import RiotError
from src.stats import StatsStore
from tests.conftest import make_matches
from tests.test_app import services, slots, web  # noqa: F401

FLEET = [8000, 8400, 8021, 9101, 9104, 8017, 8444, 8451, 5005, 5008, 5011]
TEMPO = [8000, 8400, 8008, 9101, 9104, 8014, 8444, 8451, 5005, 5008, 5001]


def match(match_id='EUW1_1'):
    def player(seat):
        r = FLEET
        return {
            'participantId': seat, 'championId': 100 + seat, 'teamId': 100 if seat < 5 else 200, 'win': seat < 5,
            'teamPosition': ['TOP', 'JUNGLE', 'MIDDLE', 'BOTTOM', 'UTILITY'][seat % 5], 'riotIdGameName': 'Hidden', 'puuid': 'secret',
            'summoner1Id': 14, 'summoner2Id': 4, 'item0': 3042, 'item1': 3006, 'roleBoundItem': 1206,
            'perks': {'statPerks': {'offense': r[8], 'flex': r[9], 'defense': r[10]}, 'styles': [
                {'description': 'primaryStyle', 'style': r[0], 'selections': [{'perk': x} for x in r[2:6]]},
                {'description': 'subStyle', 'style': r[1], 'selections': [{'perk': x} for x in r[6:8]]}]}}
    return {'metadata': {'matchId': match_id}, 'info': {'gameVersion': '16.24.1.1', 'participants': [player(i) for i in range(10)]}}


def test_builds_are_read_without_names_and_with_undone_purchases_removed():
    buy = lambda item, t, seat=2: {'type': 'ITEM_PURCHASED', 'itemId': item, 'timestamp': t, 'participantId': seat}
    events = [buy(1055, 1000), buy(2003, 2000), buy(3153, 700_000), buy(3031, 800_000),
              {'type': 'ITEM_UNDO', 'beforeId': 3031, 'afterId': 0, 'timestamp': 801_000, 'participantId': 2},
              {'type': 'SKILL_LEVEL_UP', 'levelUpType': 'NORMAL', 'skillSlot': 1, 'timestamp': 0, 'participantId': 2},
              {'type': 'SKILL_LEVEL_UP', 'levelUpType': 'EVOLVE', 'skillSlot': 2, 'timestamp': 0, 'participantId': 2}]
    rows = parse_builds(match(), {'info': {'frames': [{'events': events}]}})
    row = rows[2]
    assert len(rows) == 10 and row[3:7] == (102, 2, 107, 1)
    assert row[7] == '4,14' and row[8] == ','.join(map(str, FLEET))
    assert row[10] == '1055,2003' and row[11] == '3153:11' and row[12] == 'Q'
    assert 'Hidden' not in str(rows) and 'secret' not in str(rows)
    assert parse_builds(match())[2][10:] == (None, None, None)


def test_catalogue_knows_upgrades_and_real_pages():
    gear = Gear()
    assert gear.root(3042) == 3004 and gear.kind(3153) == 'full' and gear.kind(3006) == 'boots' and gear.kind(1036) == 'part'
    assert gear.valid_page(8000, 8400, FLEET[2:]) and not gear.valid_page(8000, 8000, FLEET[2:])
    assert not gear.valid_page(8000, 8400, FLEET[2:6] + [8444, 8473] + FLEET[8:]), 'two secondary runes from one row'
    assert not gear.valid_page(8000, 8400, FLEET[2:-1])


def fill(store, champion, role, games):
    """games: (foe, win, runes, items in order)"""
    store.add_many(make_matches_cached)
    store.add_builds([(f'M1_{i}', 0, '16.24', champion, role, foe, int(win), '4,12', ','.join(map(str, runes)), ','.join(map(str, items)),
                       '1055,2003', ','.join(f'{x}:{10 + 8 * n}' for n, x in enumerate(items)), 'QEWQQRQEQEREEWW') for i, (foe, win, runes, items) in enumerate(games)])


@pytest.fixture
def advisor(catalog, tmp_path):
    global make_matches_cached
    make_matches_cached = make_matches(catalog, 60)
    store = StatsStore(tmp_path / 'b.db')
    yield Advisor(catalog, store, Engine(catalog), Gear())
    store.close()


def test_build_follows_what_players_do_and_the_opponent(advisor, key):
    yone, ahri, zed = key('Yone'), key('Ahri'), key('Zed')
    usual, other = [3153, 3031, 6673], [3153, 3031, 3156]
    fill(advisor.store, yone, 2, [(ahri, i % 2, FLEET, usual) for i in range(30)] + [(zed, 1, TEMPO, other) for _ in range(14)])
    plain = advisor.build(yone, 'mid', {})
    assert plain['ready'] and plain['games'] == 44 and plain['runes'][0]['perks'] == FLEET[2:] and plain['runes'][0]['share'] == 68
    assert [c['item'] for c in plain['core']] == usual and plain['core'][0]['minute'] == 10
    assert plain['skills']['max'] == 'QEW' and plain['skills']['levels'][5] == 'R' and len(plain['skills']['levels']) == 18
    levels = plain['skills']['levels']
    assert {s: levels.count(s) for s in 'QWER'} == {'Q': 5, 'W': 5, 'E': 5, 'R': 3}
    into = advisor.build(yone, 'mid', {'mid': zed})
    assert into['runes'][0]['perks'] == TEMPO[2:] and into['runes'][0]['foeGames'] == 14 and into['runes'][0]['foeWins'] == 14


def test_flexible_items_answer_the_enemy_team(advisor, key):
    yone = key('Yone')
    core = [3153, 3031, 6673]
    fill(advisor.store, yone, 2, [(1, 1, FLEET, core + [3156 if i < 5 else 6333 if i < 15 else 3036])for i in range(40)])
    first = lambda enemies: advisor.build(yone, 'mid', enemies)['situational'][0]
    magic = first({'mid': key('Ahri'), 'jungle': key('Lillia'), 'support': key('Lux'), 'top': key('Rumble')})
    assert magic['item'] == 3156 and '4 of 4 enemies deal magic damage' in magic['reason']
    assert first({})['reason'] == ''


def test_thin_data_is_admitted_and_other_role_is_named(advisor, key):
    yone = key('Yone')
    assert not advisor.build(yone, 'mid', {})['ready']
    fill(advisor.store, yone, 0, [(1, 1, FLEET, [3153])] * 0 + [(1, 1, FLEET, [3153, 3031, 6673]) for _ in range(12)])
    advisor.clear()
    found = advisor.build(yone, 'mid', {})
    assert found['ready'] and found['role'] == 'mid' and found['dataRole'] == 'top'


def test_bundled_matches_are_imported_once(tmp_path, catalog):
    source = StatsStore(tmp_path / 'bundle.db')
    source.add_many(make_matches(catalog, 30))
    source.add_builds(parse_builds(match('M1_0')))
    source._conn.execute('PRAGMA user_version = 5')
    source.close()
    store = StatsStore(tmp_path / 'mine.db')
    store.add_many(make_matches(catalog, 10))
    assert store.import_bundle(tmp_path / 'bundle.db') == 30 and store.summary()['total'] == 30 and store.summary()['builds'] == 1
    assert store.import_bundle(tmp_path / 'bundle.db') == 0 and store.import_bundle(tmp_path / 'none.db') == 0
    store.add_many(make_matches(catalog, 5, seed=2))
    assert store.summary()['total'] == 35


@pytest.fixture
def client(tmp_path):
    """A stand-in League client with rune pages and match history."""
    state = {'pages': [{'id': 1, 'name': 'My page', 'isDeletable': True}], 'free': True, 'games': [], 'calls': []}

    class Lcu(BaseHTTPRequestHandler):
        def reply(self, body, code=200):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            if self.path.endswith('/pages'):
                return self.reply(state['pages'])
            if self.path.endswith('/inventory'):
                return self.reply({'canAddCustomPage': state['free']})
            if 'match-history' in self.path:
                return self.reply({'games': {'games': state['games']}})
            self.reply({}, 404)

        def do_DELETE(self):
            page = int(self.path.rsplit('/', 1)[1])
            state['calls'].append(('DELETE', page))
            state['pages'] = [p for p in state['pages'] if p['id'] != page]
            self.send_response(204)
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            state['calls'].append(('POST', body))
            state['pages'].append({'id': 90 + len(state['calls']), 'name': body['name'], 'isDeletable': True})
            self.reply(body)

        def log_message(self, *a):
            pass
    server = HTTPServer(('127.0.0.1', 0), Lcu)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (tmp_path / 'lockfile').write_text(f'LeagueClient:1:{server.server_port}:pw:http')
    yield state
    server.shutdown()
    server.server_close()


def test_rune_import_never_touches_the_users_pages(web, client, key):
    body = {'champion': key('Yone'), 'primary': 8000, 'sub': 8400, 'perks': FLEET[2:]}
    assert web.post('/api/client/runes', json=body).status_code == 200
    assert web.post('/api/client/runes', json={**body, 'champion': key('Ahri')}).status_code == 200
    assert [p['name'] for p in client['pages']] == ['My page', 'Draft Assistant: Ahri']
    sent = client['calls'][0][1]
    assert sent['selectedPerkIds'] == FLEET[2:] and sent['primaryStyleId'] == 8000 and sent['current'] is True
    client.update(pages=[{'id': 1, 'name': 'My page', 'isDeletable': True}], free=False, calls=[])
    full = web.post('/api/client/runes', json=body)
    assert full.status_code == 400 and 'Delete one' in full.json()['detail'] and not client['calls']
    assert web.post('/api/client/runes', json={**body, 'perks': [1] * 9}).status_code == 400 and not client['calls']


def test_rune_import_without_a_client_explains_itself(web, key):
    r = web.post('/api/client/runes', json={'champion': key('Yone'), 'primary': 8000, 'sub': 8400, 'perks': FLEET[2:]})
    assert r.status_code == 400 and 'Open the League client' in r.json()['detail']


def test_result_is_filled_in_once_from_the_users_own_game(web, services, client, key):
    blue = [None, None, {'champion': key('Yone'), 'role': 'mid'}, None, None]
    saved = web.post('/api/drafts', json={'side': 'blue', 'role': 'mid', 'blue': blue, 'red': []}).json()
    now = datetime.now(timezone.utc)
    game = lambda champion, at, win: {'gameDuration': 1800, 'gameCreation': at.timestamp() * 1000, 'participants': [{'championId': champion, 'stats': {'win': win}}]}
    client['games'] = [game(key('Yone'), now - timedelta(hours=3), False), game(key('Ahri'), now, False)]
    services.settle_results()
    assert web.get('/api/drafts').json()[0]['result'] is None, 'other games do not count'
    client['games'].append(game(key('Yone'), now + timedelta(minutes=1), True))
    services.settle_results()
    assert web.get('/api/drafts').json()[0]['result'] == 'win' and services.settled['count'] == 1
    web.patch(f"/api/drafts/{saved['id']}", json={'result': None})
    services.settle_results()
    assert web.get('/api/drafts').json()[0]['result'] is None, 'a result the user cleared stays cleared'


def test_a_new_key_is_retried_until_riot_accepts_it(services, monkeypatch):
    replies = [401, 401, 200]

    class Api:
        def get(self, *a, **k):
            code = replies.pop(0)
            if code != 200:
                raise RiotError(code, 'no')
    monkeypatch.setattr(api_module, 'current_key', lambda: 'RGAPI-new')
    monkeypatch.setattr(services, 'riot', Api)
    services.accept_key(every=0.05)
    assert services.key_state == 'waiting'
    deadline = time.time() + 3
    while services.key_state != 'ok' and time.time() < deadline:
        time.sleep(0.02)
    assert services.key_state == 'ok' and not replies
    monkeypatch.setattr(api_module, 'current_key', lambda: 'RGAPI-another')
    assert services.key_state == 'unchecked'


def test_a_dead_key_is_reported_in_the_end(services, monkeypatch):
    class Api:
        def get(self, *a, **k):
            raise RiotError(401, 'no')
    monkeypatch.setattr(api_module, 'current_key', lambda: 'RGAPI-dead')
    monkeypatch.setattr(services, 'riot', Api)
    services.accept_key(every=0.01, tries=3)
    deadline = time.time() + 3
    while services.key_state != 'rejected' and time.time() < deadline:
        time.sleep(0.02)
    assert services.key_state == 'rejected'


def test_build_endpoint_reads_the_draft(web, services, key):
    r = web.post('/api/build', json={'champion': key('Yone'), 'side': 'blue', 'role': 'mid', 'blue': slots(key('Yone')), 'red': slots(key('Malzahar'))}).json()
    assert r['role'] == 'mid' and r['lane']['champion'] == key('Malzahar') and not r['ready']
    assert web.post('/api/build', json={'champion': 999999}).status_code == 404
    gear = web.get('/api/gear').json()
    assert gear['items']['3153']['name'] and len(gear['trees']) == 5 and len(gear['shards']) == 3
