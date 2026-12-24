"""Champion catalogue, storage, migration, Riot API and collection."""

import json
import sqlite3
import threading
import time

import pytest

from src import library as library_module
from src.collector import Collector, parse_match
from src.db import Database
from src.gear import Gear
from src.images import ImageCache
from src.library import Library
from src.riot_account import import_record, save_key
from src.riot_api import RiotApi, RiotError, _Budget
from src.stats import StatsStore
from tests.conftest import make_matches


@pytest.mark.parametrize('name,expected', [('Wukong', 62), ('MonkeyKing', 62), ('Nunu & Willump', 20), ('Nunu', 20), ('Renata Glasc', 888),
                                           ('Renata', 888), ("Kai'Sa", 145), ('Kaisa', 145), ('62', 62), ('nobody', None), (None, None)])
def test_names_resolve(catalog, name, expected):
    assert catalog.resolve(name) == expected


def test_every_champion_has_its_own_profile(catalog):
    profiles = {tuple(c['traits'].values()) for c in catalog.by_key.values()}
    assert len(profiles) == len(catalog.by_key) >= 170


def test_offline_refresh_keeps_bundled_data(catalog):
    assert catalog.refresh() is False and catalog.online is False and len(catalog.by_key) >= 170


def test_new_champion_is_added_from_listing(catalog):
    new = catalog._from_listing({'key': '9999', 'id': 'Newbie', 'name': 'Newbie', 'title': '', 'tags': ['Mage'],
                                 'info': {'magic': 9, 'attack': 1}, 'stats': {'attackrange': 550}})
    assert new['roleShares'] == {'mid': 1.0} and new['damage'] == 'magic'


@pytest.fixture
def library(tmp_path, catalog, monkeypatch):
    monkeypatch.setattr(library_module, 'HISTORY_FILE', tmp_path / 'history.json')
    db = Database(tmp_path / 'app.db')
    yield Library(db, catalog)
    db.close()


def test_version_one_drafts_keep_both_teams_bans(library, key):
    bans = ['Zed', 'Yasuo', 'Yone', 'Ahri', 'Vi', 'Jinx', 'Lux', 'Ashe', 'Sett', 'Ornn']
    library.db.add_draft({'side': 'red', 'allyPicks': ['MonkeyKing'], 'enemyPicks': ['Thresh'], 'bans': bans, 'role': 'top'})
    d = library.drafts()[0]
    assert d['bans']['blue'] + d['bans']['red'] == [key(b) for b in bans]
    assert d['red'][0]['champion'] == 62 and d['blue'][0]['champion'] == key('Thresh')


def test_history_file_is_migrated_once(tmp_path, catalog, monkeypatch):
    path = tmp_path / 'history.json'
    path.write_text(json.dumps({'drafts': [{'side': 'blue', 'allyPicks': ['Ahri']}]}))
    monkeypatch.setattr(library_module, 'HISTORY_FILE', path)
    db = Database(tmp_path / 'app.db')
    Library(db, catalog)
    assert len(Library(db, catalog).drafts()) == 1
    db.close()


def test_settings_are_validated_and_all_or_nothing(library):
    with pytest.raises(ValueError):
        library.update_settings({'role': 'top', 'ollama_mode': 'cloud'})
    assert library.settings()['role'] == 'mid'
    assert library.update_settings({'role': 'top', 'comfort_weight': 1})['role'] == 'top'


def test_pool_ignores_duplicates_and_unknown_champions(library, key):
    assert library.set_pool('mid', [key('Ahri'), key('Ahri'), 424242])['mid'] == [key('Ahri')]
    assert library.player().pool['mid'] == {key('Ahri')}


def test_corrupt_database_is_set_aside_not_fatal(tmp_path):
    path = tmp_path / 'app.db'
    path.write_bytes(b'this is not a database' * 200)
    db = Database(path)
    db.set_setting('role', 'top')
    assert db.get_setting('role') == 'top'
    assert any(p.name != 'app.db' and p.read_bytes().startswith(b'this is not') for p in tmp_path.iterdir() if p.is_file())
    db.close()


def test_stats_store_deduplicates_and_keeps_two_patches(tmp_path, catalog):
    store = StatsStore(tmp_path / 's.db')
    rows = make_matches(catalog, 30)
    assert store.add_many(rows) == 30 and store.add_many(rows) == 0
    from dataclasses import replace
    store.add_many([replace(m, match_id=f'{p}{m.match_id}', patch=p) for p in ('16.9', '16.23') for m in rows[:10]])
    assert store.rebuild().matches == 40 and store.active_patches() == ('16.24', '16.23')
    store.close()


def test_old_matches_stay_in_use_until_there_are_enough_new_ones(tmp_path, catalog):
    store = StatsStore(tmp_path / 's.db', enough=30)
    from dataclasses import replace

    def add(patch, count):
        store.add_many([replace(m, match_id=f'{patch}-{m.match_id}', patch=patch) for m in make_matches(catalog, count)])
    add('16.23', 20), add('16.24', 40)
    assert store.active_patches() == ('16.24', '16.23')
    add('17.9', 5), add('17.10', 5)
    assert store.active_patches() == ('17.10', '17.9', '16.24')
    add('17.10', 30)
    assert store.active_patches() == ('17.10', '17.9')
    store.close()


# -- Riot --------------------------------------------------------------------- #
class Response:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        return self._body


class Session:
    def __init__(self, handler):
        self.handler, self.calls = handler, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        return self.handler(url, params or {})


def payload(match_id='EUW1_1', **over):
    positions = ['TOP', 'JUNGLE', 'MIDDLE', 'BOTTOM', 'UTILITY']
    people = [{'puuid': f'p{t}{i}', 'teamId': t, 'teamPosition': pos, 'championId': t + i, 'win': t == 100, 'gameEndedInEarlySurrender': False}
              for t in (100, 200) for i, pos in enumerate(positions)]
    info = {'queueId': 420, 'gameDuration': 1800, 'gameVersion': '16.24.1.2', 'gameCreation': 1000, 'participants': people,
            'teams': [{'bans': [{'championId': 5}, {'championId': -1}]}], **over}
    return {'metadata': {'matchId': match_id}, 'info': info}


def test_parse_match_rejects_remakes_and_other_queues():
    m = parse_match(payload(), 'europe', 'MASTER+')
    assert m.blue == (100, 101, 102, 103, 104) and m.blue_win and m.patch == '16.24' and m.bans == (5,) and m.minutes == 30
    assert parse_match(payload(queueId=450), 'e', 't') is None
    assert parse_match(payload(gameDuration=200), 'e', 't') is None


def test_rate_limit_answer_is_waited_out():
    replies = [Response(429, headers={'Retry-After': '0.05'}), Response(200, {'ok': 1})]
    assert RiotApi('k', Session(lambda u, p: replies.pop(0))).get('euw1', '/x') == {'ok': 1}


def test_budget_never_exceeds_the_limit():
    b = _Budget(windows=((3, 60.0),))
    assert [b.reserve() > 0 for _ in range(4)] == [False, False, False, True]


@pytest.mark.parametrize('status', [401, 403, 404])
def test_errors_are_readable(status):
    with pytest.raises(RiotError) as e:
        RiotApi('secret', Session(lambda u, p: Response(status))).get('euw1', '/x')
    assert e.value.status == status and 'secret' not in e.value.message


def riot(url, params):
    if '/league/' in url:
        return Response(200, {'entries': [{'puuid': 'a'}] if 'challenger' in url else []})
    if url.endswith('/ids'):
        return Response(200, ['EUW1_1', 'EUW1_2'])
    if '/account/' in url:
        return Response(200, {'puuid': 'p1002', 'gameName': 'Name', 'tagLine': 'EUW'})
    return Response(200, payload(url.rsplit('/', 1)[1]))


def test_collector_stores_matches_and_publishes(tmp_path):
    store, updated = StatsStore(tmp_path / 's.db'), threading.Event()
    c = Collector(store, on_update=updated.set, rebuild_every=1)
    assert c.start(RiotApi('k', Session(riot)), {'16.24'}, ['europe'])
    c.join(10)
    assert updated.wait(5) and c.added == 2 and not c.error
    deadline = time.time() + 5
    while store.model.matches != 2 and time.time() < deadline:
        time.sleep(0.05)
    assert store.model.matches == 2


def test_collector_reports_an_expired_key(tmp_path):
    c = Collector(StatsStore(tmp_path / 's.db'))
    c.start(RiotApi('k', Session(lambda u, p: Response(403))), {'16.24'})
    c.join(5)
    assert 'expired' in c.error and not c.running


def test_import_uses_the_role_actually_played():
    found = import_record(RiotApi('k', Session(riot)), 'Name#EUW', 'euw1')
    assert found['matches'] == 2 and found['rows'] == [(102, 'mid', 2, 2)]
    with pytest.raises(ValueError):
        import_record(RiotApi('k', Session(riot)), 'NoTag', 'euw1')


def test_unknown_player_gets_a_clear_answer():
    with pytest.raises(ValueError, match='No player'):
        import_record(RiotApi('k', Session(lambda u, p: Response(404))), 'Who#EUW', 'euw1')


def test_key_is_validated_and_other_env_lines_survive(tmp_path):
    env = tmp_path / '.env'
    env.write_text('OLLAMA_URL=http://x\nRIOT_API_KEY=old\n')
    with pytest.raises(ValueError):
        save_key('hello\nEVIL=1', env)
    save_key('RGAPI-' + '0' * 8 + '-0000-0000-0000-' + '0' * 12, env)
    assert 'OLLAMA_URL=http://x' in env.read_text() and 'old' not in env.read_text()


def test_images_refuse_paths_and_survive_offline(tmp_path, catalog):
    cache = ImageCache(catalog, Gear(), tmp_path / 'img', tmp_path / 'none')
    assert cache.ability('Q', '../../.env') is None and cache.ability('Q', 'x.png') is None
    assert cache.champion('icon', 103) is None and cache.champion('evil', 103) is None
    (tmp_path / 'none' / 'icon').mkdir(parents=True)
    (tmp_path / 'none' / 'icon' / '103.png').write_bytes(b'x')
    assert cache.champion('icon', 103)
    assert cache.item('item', 3153) is None and cache.item('item', 999999) is None and cache.item('evil', 1) is None


def test_database_file_is_plain_sqlite(tmp_path):
    db = Database(tmp_path / 'app.db')
    db.set_setting('role', 'top')
    db.close()
    assert sqlite3.connect(tmp_path / 'app.db').execute('PRAGMA integrity_check').fetchone() == ('ok',)
