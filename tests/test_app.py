"""HTTP API, League client sync, coach and start-up."""

import asyncio
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

import app as desktop
from src import api as api_module
from src.api import Services, create_app
from src.coach import Coach
from src.live import LiveClient, parse_session
from tests.conftest import make_matches


@pytest.fixture
def services(tmp_path, catalog):
    s = Services(tmp_path / 'app.db', tmp_path / 'stats.db', catalog)
    s.live = LiveClient([tmp_path])
    s.coach = Coach('http://127.0.0.1:9', transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    yield s
    s.db.close()
    s.stats.close()


@pytest.fixture
def web(services, tmp_path):
    root = tmp_path / 'web'
    root.mkdir()
    (root / 'index.html').write_text('<html>app</html>')
    (tmp_path / 'secret.txt').write_text('secret')
    return TestClient(create_app(services, root, background=False))


def slots(*keys):
    return [{'champion': k} for k in keys]


def test_bootstrap_has_everything_and_no_key(web, monkeypatch):
    monkeypatch.setattr(api_module, 'current_key', lambda: 'RGAPI-very-secret')
    r = web.get('/api/bootstrap')
    assert len(r.json()['champions']) >= 170 and 'very-secret' not in r.text and r.json()['data']['keyState'] == 'unchecked'


@pytest.mark.parametrize('headers', [{'Origin': 'https://evil.example'}, {'Host': 'evil.example'}])
def test_other_websites_are_blocked(web, headers):
    assert web.get('/api/bootstrap', headers=headers).status_code == 403


@pytest.mark.parametrize('path', ['/..%2fsecret.txt', '/%2e%2e/secret.txt', '/..\\secret.txt'])
def test_files_outside_the_interface_are_not_served(web, path):
    assert 'secret' not in web.get(path).text


def test_draft_round_trip_edit_and_delete(web, key):
    body = {'mode': 'tournament', 'side': 'red', 'blue': slots(key('Ahri')), 'red': slots(key('Vi')), 'bans': {'blue': [key('Zed'), -1], 'red': []}, 'edge': 48.2}
    saved = web.post('/api/drafts', json=body).json()
    assert web.patch(f"/api/drafts/{saved['id']}", json={'result': 'win'}).json()['result'] == 'win'
    listed = web.get('/api/drafts').json()
    assert listed[0]['result'] == 'win' and listed[0]['blue'][0]['champion'] == key('Ahri') and listed[0]['patch']
    web.delete(f"/api/drafts/{saved['id']}")
    assert web.get('/api/drafts').json() == []
    assert web.post('/api/drafts', json={}).status_code == 400
    assert web.patch('/api/drafts/999', json={'result': 'win'}).status_code == 404


def test_session_settings_and_pool_survive_restart(web, services, key):
    web.put('/api/session', json={'mode': 'soloq', 'blue': [None]})
    web.patch('/api/settings', json={'role': 'support'})
    web.put('/api/pool/support', json={'champions': [key('Thresh')]})
    again = TestClient(create_app(services, background=False)).get('/api/bootstrap').json()
    assert again['session']['mode'] == 'soloq' and again['settings']['role'] == 'support' and again['pool']['support'] == [key('Thresh')]


@pytest.mark.parametrize('call', [
    lambda c: c.patch('/api/settings', json={'nope': 1}), lambda c: c.post('/api/analyze', json={'role': 'coach'}),
    lambda c: c.get('/api/champion/424242'), lambda c: c.post('/api/collect', json={'regions': ['mars']}),
    lambda c: c.put('/api/riot/key', json={'key': 'nonsense'}), lambda c: c.post('/api/riot/import', json={'riotId': 'a#b', 'region': 'zz'}),
])
def test_bad_requests_get_a_clear_answer(web, call):
    r = call(web)
    assert 400 <= r.status_code < 500 and r.json()['detail']


def test_unknown_champions_do_not_crash_analysis(web):
    assert web.post('/api/analyze', json={'blue': slots(424242), 'bans': {'red': [-1, None, 999999]}}).status_code == 200


def test_outdated_matches_are_reported(web, services, catalog):
    from dataclasses import replace
    rows = make_matches(catalog, 1300)

    def status(version, *groups):
        services.catalog.version = version
        services.stats.clear()
        for patch, count in groups:
            services.stats.add_many([replace(m, match_id=f'{patch}-{m.match_id}', patch=patch) for m in rows[:count]])
        services.stats.rebuild()
        return web.get('/api/data').json()
    before = catalog.version
    try:
        assert status('17.10.1')['outdated'] == []
        assert status('16.24.1', ('16.23', 300), ('16.24', 900))['outdated'] == []
        assert status('16.25.1', ('16.23', 300), ('16.24', 900))['outdated'] == []
        old = status('17.10.1', ('16.23', 300), ('16.24', 900))
        assert old['outdated'] == ['16.24', '16.23'] and old['patch'] == '17.10' and old['activeMatches'] == 1200
        assert status('17.10.1', ('16.24', 1200), ('17.9', 50), ('17.10', 50))['outdated'] == ['16.24']
        assert status('17.10.1', ('16.24', 1200), ('17.9', 500), ('17.10', 600))['outdated'] == []
    finally:
        catalog.version = before


def test_published_statistics_reach_the_analysis(web, services, catalog):
    services.stats.add_many(make_matches(catalog, 1200))
    services.stats.rebuild()
    services.publish()
    m = services.stats.load()[0]
    a = web.post('/api/analyze', json={'blue': slots(*m.blue), 'red': slots(*m.red)}).json()
    assert a['hasData'] and 5 < a['edge'] < 95 and len(a['lanes']) == 5
    assert web.get('/api/tiers').json()['mid'] and web.get(f'/api/champion/{m.blue[2]}').json()['games'] > 0
    assert web.post('/api/data/backtest').json()['ok']


# -- League client ------------------------------------------------------------ #
def session(team=1):
    def member(cell, champ, pos='', intent=0):
        return {'cellId': cell, 'championId': champ, 'championPickIntent': intent, 'assignedPosition': pos, 'team': team,
                'summonerId': 777, 'gameName': 'HiddenPlayer', 'puuid': 'private-id'}
    return {
        'localPlayerCellId': 2, 'timer': {'phase': 'BAN_PICK', 'adjustedTimeLeftInPhase': 21400},
        'myTeam': [member(0, 266, 'top'), member(1, 0, 'jungle', 64), member(2, 0, 'middle'), member(3, 0, 'bottom'), member(4, 0, 'utility')],
        'theirTeam': [member(5, 103), member(6, 0), member(7, 0), member(8, 0), member(9, 0)],
        'actions': [[{'type': 'ban', 'completed': True, 'championId': 157, 'isAllyAction': True, 'actorCellId': 0},
                     {'type': 'ban', 'completed': True, 'championId': 238, 'isAllyAction': False, 'actorCellId': 5}],
                    [{'type': 'pick', 'completed': True, 'championId': 266, 'isAllyAction': True, 'actorCellId': 0},
                     {'type': 'pick', 'completed': False, 'isInProgress': True, 'championId': 0, 'isAllyAction': True, 'actorCellId': 2}]],
    }


def test_session_is_read_by_role_without_player_identity():
    s = parse_session(session())
    assert s['side'] == 'blue' and s['role'] == 'mid' and s['turn'] == 'pick' and s['timeLeft'] == 21
    assert s['blue'][0]['champion'] == 266 and s['blue'][0]['locked'] and s['blue'][1]['hover'] == 64
    assert s['bans']['blue'][0] == 157 and s['bans']['red'][0] == 238
    text = json.dumps(s)
    assert 'Hidden' not in text and '777' not in text and 'private' not in text


def test_red_side_is_flipped():
    s = parse_session(session(team=2))
    assert s['side'] == 'red' and s['red'][0]['champion'] == 266 and s['blue'][0]['champion'] == 103 and s['bans']['red'][0] == 157


def test_client_is_followed_through_its_lockfile(web, tmp_path):
    state, methods = {'code': 404}, []

    class Lcu(BaseHTTPRequestHandler):
        def do_GET(self):
            methods.append((self.command, self.path))
            self.send_response(state['code'])
            self.end_headers()
            self.wfile.write(json.dumps(session()).encode())

        def log_message(self, *a):
            pass
    server = HTTPServer(('127.0.0.1', 0), Lcu)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert web.get('/api/live').json()['state'] == 'offline'
    (tmp_path / 'lockfile').write_text(f'LeagueClient:1:{server.server_port}:pw:http')
    assert web.get('/api/live').json() ['state'] == 'idle'
    state['code'] = 200
    assert web.get('/api/live').json()['state'] == 'drafting'
    server.shutdown()
    server.server_close()
    assert web.get('/api/live').json()['state'] == 'offline'
    assert {m for m, _ in methods} == {'GET'}


# -- coach -------------------------------------------------------------------- #
def ollama(vram=100, models=('qwen3:8b',), words=('Pick ', '**Ahri**.'), fail=False, seen=None):
    def handle(r):
        if r.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': m} for m in models]})
        if r.url.path == '/api/ps':
            return httpx.Response(200, json={'models': [{'name': models[0], 'size': 100, 'size_vram': vram}]})
        if r.url.path == '/api/chat':
            if seen is not None:
                seen.append(json.loads(r.content))
            return httpx.Response(500) if fail else httpx.Response(200, text='\n'.join(json.dumps({'message': {'content': w}}) for w in words))
        return httpx.Response(200, json={})
    return Coach('http://ollama', transport=httpx.MockTransport(handle))


def ask(coach, mode='gpu', model='qwen3:8b'):
    async def run():
        return [e async for e in coach.stream('FACTS', 'WRITTEN', model, mode, 'pro')]
    events = asyncio.run(run())
    return ''.join(e['text'] for e in events if e['type'] == 'text'), events


def test_coach_streams_and_is_told_to_stay_with_the_facts():
    seen = []
    text, events = ask(ollama(seen=seen))
    assert text == 'Pick **Ahri**.' and events[-1] == {'type': 'done', 'source': 'qwen3:8b'}
    assert seen[0]['stream'] and 'never invent' in seen[0]['messages'][0]['content'] and seen[0]['messages'][1]['content'] == 'FACTS'


def test_coach_falls_back_in_every_failure():
    assert ask(ollama(), mode='off')[0] == 'WRITTEN'
    assert ask(ollama(models=()))[0] == 'WRITTEN'
    assert ask(ollama(fail=True))[0] == 'WRITTEN'
    text, events = ask(ollama(vram=40))
    assert text == 'WRITTEN' and any('40% on GPU' in e.get('text', '') for e in events)
    assert ask(ollama(vram=40), mode='best')[0] == 'Pick **Ahri**.'
    assert ask(ollama(), model='missing')[1][-1]['source'] == 'qwen3:8b'


def test_slow_coach_never_blocks_the_app(services, tmp_path, key):
    """The old app froze for seconds while the AI was thinking."""
    async def slow(request):
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'm'}]})
        await asyncio.sleep(1.5)
        return httpx.Response(500)
    services.coach = Coach('http://ollama', transport=httpx.MockTransport(slow))

    async def run():
        transport = httpx.ASGITransport(create_app(services, background=False))
        async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as c:
            talk = asyncio.create_task(c.post('/api/coach', json={'blue': slots(key('Ahri'))}))
            await asyncio.sleep(0.2)
            t = time.perf_counter()
            assert (await c.post('/api/analyze', json={})).status_code == 200
            waited = time.perf_counter() - t
            assert not talk.done()
            assert (await talk).status_code == 200
            return waited
    assert asyncio.run(run()) < 0.5


def test_coach_summary_covers_a_finished_draft(web, key):
    full = {'mode': 'tournament', 'blue': slots(*(key(n) for n in ('Ornn', 'Vi', 'Ahri', 'Jinx', 'Thresh'))),
            'red': slots(*(key(n) for n in ('Sion', 'Sejuani', 'Azir', 'Ashe', 'Rell')))}
    text = ''.join(e['text'] for e in map(json.loads, web.post('/api/coach', json=full).text.splitlines()) if e['type'] == 'text')
    assert 'nothing' not in text.lower() and len(text) > 40


def test_busy_port_moves_to_a_free_one():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        s.listen()
        busy = s.getsockname()[1]
        assert desktop.free_port(busy) != busy
