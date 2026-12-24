"""Local HTTP API and static file server. Binds to this computer only."""

from __future__ import annotations

import json
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .advice import Advisor
from .champions import Catalog
from .coach import PERSONALITIES, Coach, describe, written_summary
from .collector import TIERS, Collector
from .config import BUNDLED_MATCHES, DB_FILE, ROLES, STATS_FILE, WEB_DIR
from .db import Database
from .engine import INTENTS, MIN_DATA, DraftInput, Engine, Pick
from .gear import Gear
from .images import ImageCache
from .library import Library
from .live import LiveClient
from .riot_account import current_key, import_record, save_key
from .riot_api import REGIONS, RiotApi, RiotError
from .stats import StatsStore, backtest

Side = Literal['blue', 'red']
Role = Literal['top', 'jungle', 'mid', 'adc', 'support']
LOCAL_HOSTS = {'127.0.0.1', 'localhost', 'testserver'}


class SlotIn(BaseModel):
    champion: int
    role: Optional[Role] = None


class DraftIn(BaseModel):
    mode: Literal['soloq', 'tournament'] = 'soloq'
    side: Side = 'blue'
    role: Role = 'mid'
    intent: str = 'balanced'
    blue: list[Optional[SlotIn]] = Field(default_factory=list, max_length=5)
    red: list[Optional[SlotIn]] = Field(default_factory=list, max_length=5)
    bans: dict[Side, list[Optional[int]]] = Field(default_factory=dict)
    unavailable: list[int] = Field(default_factory=list, max_length=60)
    acting: Optional[Side] = None


class BuildIn(DraftIn):
    champion: int
    championRole: Optional[Role] = None


class RunesIn(BaseModel):
    champion: int
    primary: int
    sub: int
    perks: list[int] = Field(min_length=9, max_length=9)


class SaveIn(DraftIn):
    edge: Optional[float] = None
    result: Optional[Literal['win', 'loss']] = None
    note: str = Field('', max_length=500)


class AnnotateIn(BaseModel):
    result: Optional[Literal['win', 'loss']] = None
    note: str = Field('', max_length=500)


class PoolIn(BaseModel):
    champions: list[int] = Field(max_length=60)


class KeyIn(BaseModel):
    key: str = Field(max_length=80)


class ImportIn(BaseModel):
    riotId: str = Field(max_length=40)
    region: str = Field(max_length=6)


class CollectIn(BaseModel):
    regions: list[str] = Field(default_factory=lambda: list(REGIONS))
    tier: str = 'MASTER+'


class Services:
    def __init__(self, db_path: Path = DB_FILE, stats_path: Path = STATS_FILE, catalog: Optional[Catalog] = None):
        for p in (db_path, stats_path):
            Path(p).parent.mkdir(parents=True, exist_ok=True)
        self.catalog = catalog or Catalog()
        self.db = Database(Path(db_path))
        self.library = Library(self.db, self.catalog)
        self.stats = StatsStore(Path(stats_path), enough=MIN_DATA)
        self.engine = Engine(self.catalog)
        self.gear = Gear()
        self.advisor = Advisor(self.catalog, self.stats, self.engine, self.gear)
        self.images = ImageCache(self.catalog, self.gear)
        self.collector = Collector(self.stats, on_update=self.publish)
        self.live = LiveClient()
        self.coach = Coach()
        self._key = ('', 'unchecked')
        self._key_watch = 0
        self._settle_at = 0.0
        self.settled: dict = {'count': 0}
        self.version = 0

    def publish(self) -> None:
        self.engine.set_model(self.stats.model)
        self.advisor.clear()
        self.version += 1

    def start_background(self) -> None:
        def boot():
            self.stats.import_bundle(BUNDLED_MATCHES)
            self.stats.rebuild()
            self.publish()
            if self.catalog.refresh():
                self.publish()
            if self.gear.refresh(self.catalog.version):
                self.publish()
            if current_key():
                try:
                    self.check_key()
                except (RiotError, HTTPException):
                    pass
            self.images.prefetch(('icon', 'loading', 'splash'))
            self.images.prefetch_gear()
        threading.Thread(target=boot, daemon=True, name='boot').start()

    def riot(self) -> RiotApi:
        key = current_key()
        if not key:
            raise HTTPException(400, 'Add a Riot API key first.')
        return RiotApi(key)

    # -- Riot key ------------------------------------------------------------ #
    @property
    def key_state(self) -> str:
        key = current_key()
        return 'none' if not key else self._key[1] if self._key[0] == key else 'unchecked'

    @key_state.setter
    def key_state(self, state: str) -> None:
        self._key = (current_key(), state)

    def check_key(self) -> None:
        try:
            self.riot().get(self.library.settings()['riot_region'], '/lol/status/v4/platform-data', max_wait=10)
        except RiotError as exc:
            if exc.status in (401, 403):
                self.key_state = 'rejected'
            raise
        self.key_state = 'ok'

    def accept_key(self, every: float = 15.0, tries: int = 40) -> None:
        """Riot can take several minutes to activate a new key, so a refusal is not final at first."""
        try:
            return self.check_key()
        except RiotError as exc:
            if exc.status not in (401, 403):
                raise
        self.key_state = 'waiting'
        self._key_watch += 1
        turn, key = self._key_watch, current_key()

        def watch():
            for _ in range(tries):
                time.sleep(every)
                if turn != self._key_watch or current_key() != key or self._key[1] == 'ok':
                    return
                try:
                    return self.check_key()
                except RiotError:
                    self.key_state = 'waiting'
            self.key_state = 'rejected'
        threading.Thread(target=watch, daemon=True, name='key-watch').start()

    # -- results ------------------------------------------------------------- #
    def settle_soon(self) -> None:
        if time.monotonic() >= self._settle_at:
            self._settle_at = time.monotonic() + 20
            threading.Thread(target=self.settle_results, daemon=True, name='results').start()

    def settle_results(self) -> None:
        """Fills in win or loss for drafts followed from the client, once per draft."""
        done = set(self.db.get_setting('settled', []))
        now, open_drafts = datetime.now().timestamp(), []
        for d in self.library.drafts(10):
            slot = d[d['side']][ROLES.index(d['role'])] if d['mode'] == 'soloq' else None
            try:
                at = datetime.fromisoformat(d['timestamp']).timestamp()
            except ValueError:
                continue
            if slot and not d['result'] and d['id'] not in done and now - at < 86400:
                open_drafts.append((d['id'], slot['champion'], at))
        if not open_drafts:
            return
        try:
            games = self.live.recent_games()
        except ValueError:
            return
        for draft_id, champion, at in open_drafts:
            game = next((g for g in games if g['champion'] == champion and -900 <= g['started'] - at <= 1200), None)
            if game:
                result = 'win' if game['win'] else 'loss'
                self.library.annotate(draft_id, {'result': result})
                done.add(draft_id)
                self.db.set_setting('settled', sorted(done)[-200:])
                self.settled = {'count': self.settled['count'] + 1, 'champion': champion, 'result': result}

    def build(self, d: BuildIn) -> dict:
        def team(slots):
            picks = [Pick(s.champion, s.role) for s in slots if s and s.champion in self.catalog.by_key]
            return dict(zip(self.engine.assign(picks), (p.champion for p in picks)))
        teams = {'blue': team(d.blue), 'red': team(d.red)}
        side = next((x for x in ('blue', 'red') if d.champion in teams[x].values()), d.side)
        role = d.championRole or next((r for r, k in teams[side].items() if k == d.champion), None) or self.engine.roles(d.champion)[0]
        return self.advisor.build(d.champion, role, teams['red' if side == 'blue' else 'blue'])

    def analyze(self, d: DraftIn) -> dict:
        def picks(slots):
            return [Pick(s.champion, s.role) for s in slots if s]
        return self.engine.analyze(DraftInput(
            side=d.side, role=d.role, blue=picks(d.blue), red=picks(d.red),
            bans=[b for bans in d.bans.values() for b in bans if b], unavailable=d.unavailable,
            intent=d.intent if d.intent in INTENTS else 'balanced',
            open_roles=d.mode == 'tournament', acting=d.acting,
        ), self.library.player())

    def data_status(self) -> dict:
        summary = self.stats.summary()
        return {**summary, 'collector': self.collector.status(), 'keyState': self.key_state, 'minimum': MIN_DATA,
                'version': self.version, 'patch': self.catalog.patch, 'outdated': self.outdated_patches(summary)}

    def outdated_patches(self, summary: dict) -> list[str]:
        """Old patches the advice still rests on, or nothing when most matches in use are recent."""
        counts = {p['patch']: p['matches'] for p in summary['patches']}
        active, recent = summary['activePatches'], self.catalog.recent_patches()
        old = [p for p in active if p not in recent]
        return old if sum(counts.get(p, 0) for p in old) * 2 > sum(counts.get(p, 0) for p in active) else []


def create_app(services: Optional[Services] = None, web_dir: Path = WEB_DIR, background: bool = True) -> FastAPI:
    s = services or Services()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if background:
            s.start_background()
        yield
        s.collector.stop()

    app = FastAPI(title='League Draft Assistant', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.services = s

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        """Blocks other websites from reaching this server through the browser."""
        origin = request.headers.get('origin')
        if (urlsplit(f"//{request.headers.get('host', '')}").hostname not in LOCAL_HOSTS
                or (origin and urlsplit(origin).hostname not in LOCAL_HOSTS)):
            return JSONResponse({'detail': 'Only available on this computer.'}, 403)
        return await call_next(request)

    @app.exception_handler(ValueError)
    async def bad_value(_: Request, exc: ValueError):
        return JSONResponse({'detail': str(exc)}, 400)

    @app.exception_handler(RiotError)
    async def riot_error(_: Request, exc: RiotError):
        if exc.status in (401, 403):
            s.key_state = 'rejected'
        return JSONResponse({'detail': exc.message}, 502)

    # -- app data ------------------------------------------------------------ #
    @app.get('/api/bootstrap')
    def bootstrap() -> dict:
        champs = [{
            'key': c['key'], 'name': c['name'], 'title': c['title'], 'tags': c['tags'], 'damage': c['damage'],
            'difficulty': c['difficulty'], 'ranged': c['ranged'], 'traits': c['traits'], 'roles': s.engine.roles(c['key']),
            'spells': c['spells'], 'tips': c['tips'], 'against': c['against'],
        } for c in sorted(s.catalog.by_key.values(), key=lambda c: c['name'])]
        return {
            'patch': s.catalog.patch, 'online': s.catalog.online, 'champions': champs, 'settings': s.library.settings(),
            'pool': s.library.pool(), 'personal': s.db.personal_all(), 'session': s.db.get_setting('session'),
            'intents': [{'id': k, 'label': v[0]} for k, v in INTENTS.items()],
            'personalities': [{'id': k, 'label': v[0], 'text': v[1]} for k, v in PERSONALITIES.items()],
            'regions': list(REGIONS), 'platforms': sorted(p for ps in REGIONS.values() for p in ps), 'tiers': TIERS,
            'data': s.data_status(),
        }

    @app.put('/api/session')
    def save_session(session: dict[str, Any]) -> dict:
        if len(json.dumps(session)) > 40_000:
            raise HTTPException(413, 'Session is too large.')
        s.db.set_setting('session', session)
        return {'ok': True}

    @app.patch('/api/settings')
    def settings(changes: dict[str, Any]) -> dict:
        return s.library.update_settings(changes)

    @app.put('/api/pool/{role}')
    def pool(role: Role, body: PoolIn) -> dict:
        return s.library.set_pool(role, body.champions)

    # -- drafting ------------------------------------------------------------ #
    @app.post('/api/analyze')
    def analyze(d: DraftIn) -> dict:
        return s.analyze(d)

    @app.get('/api/champion/{key}')
    def champion(key: int, role: Optional[Role] = None) -> dict:
        if key not in s.catalog.by_key:
            raise HTTPException(404, 'Unknown champion.')
        return s.engine.champion_detail(key, role)

    @app.get('/api/tiers')
    def tiers() -> dict:
        return s.engine.tier_list()

    @app.get('/api/live')
    def live() -> dict:
        found = s.live.poll()
        if found['state'] == 'idle':
            s.settle_soon()
        return {**found, 'settled': s.settled}

    @app.get('/api/gear')
    def gear() -> dict:
        return {'items': s.gear.items, 'trees': s.gear.trees, 'shards': s.gear.shards, 'spells': s.gear.spells}

    @app.post('/api/build')
    def build(d: BuildIn) -> dict:
        if d.champion not in s.catalog.by_key:
            raise HTTPException(404, 'Unknown champion.')
        return s.build(d)

    @app.post('/api/client/runes')
    def import_runes(body: RunesIn) -> dict:
        if body.champion not in s.catalog.by_key or not s.gear.valid_page(body.primary, body.sub, body.perks):
            raise HTTPException(400, 'That rune page is not valid.')
        s.live.import_runes(s.catalog.name(body.champion), body.primary, body.sub, body.perks)
        return {'ok': True}

    # -- coach --------------------------------------------------------------- #
    @app.get('/api/coach')
    async def coach_status() -> dict:
        return await s.coach.status()

    @app.post('/api/coach')
    async def coach(d: DraftIn) -> StreamingResponse:
        analysis, draft, prefs = s.analyze(d), d.model_dump(), s.library.settings()
        facts, fallback = describe(analysis, draft, s.catalog), written_summary(analysis, draft, s.catalog)

        async def events():
            async for e in s.coach.stream(facts, fallback, prefs['ollama_model'], prefs['ollama_mode'], prefs['coach_personality']):
                yield json.dumps(e, ensure_ascii=False) + '\n'
        return StreamingResponse(events(), media_type='application/x-ndjson')

    # -- saved drafts -------------------------------------------------------- #
    @app.get('/api/drafts')
    def drafts() -> list[dict]:
        return s.library.drafts()

    @app.post('/api/drafts')
    def save_draft(d: SaveIn) -> dict:
        if not any(d.blue) and not any(d.red):
            raise HTTPException(400, 'Add at least one pick before saving.')
        return s.library.draft(s.library.save_draft(d.model_dump(exclude={'acting'})))

    @app.patch('/api/drafts/{draft_id}')
    def annotate(draft_id: int, body: AnnotateIn) -> dict:
        found = s.library.annotate(draft_id, body.model_dump(exclude_unset=True))
        if not found:
            raise HTTPException(404, 'Draft not found.')
        return found

    @app.delete('/api/drafts/{draft_id}')
    def delete(draft_id: int) -> dict:
        s.db.delete_draft(draft_id)
        return {'ok': True}

    # -- Riot data ----------------------------------------------------------- #
    @app.get('/api/data')
    def data() -> dict:
        return s.data_status()

    @app.put('/api/riot/key')
    def set_riot_key(body: KeyIn) -> dict:
        save_key(body.key)
        s.accept_key()
        return s.data_status()

    @app.post('/api/riot/check')
    def check_key() -> dict:
        s.check_key()
        return s.data_status()

    @app.post('/api/riot/import')
    def import_me(body: ImportIn) -> dict:
        if body.region not in {p for ps in REGIONS.values() for p in ps}:
            raise HTTPException(400, 'Unknown region.')
        found = import_record(s.riot(), body.riotId, body.region)
        s.key_state = 'ok'
        s.db.personal_replace(found['rows'])
        s.library.update_settings({'riot_id': found['riotId'], 'riot_region': body.region})
        return {'riotId': found['riotId'], 'matches': found['matches'], 'personal': s.db.personal_all()}

    @app.post('/api/collect')
    def collect(body: CollectIn) -> dict:
        if body.tier not in TIERS or not set(body.regions) & set(REGIONS):
            raise HTTPException(400, 'Choose a rank and at least one region.')
        check_key()
        s.collector.start(s.riot(), s.catalog.recent_patches(), body.regions, body.tier)
        return s.data_status()

    @app.delete('/api/collect')
    def stop_collect() -> dict:
        s.collector.stop()
        return s.data_status()

    @app.post('/api/data/backtest')
    def run_backtest() -> dict:
        return backtest(s.stats.load())

    # -- files --------------------------------------------------------------- #
    def image(path: Optional[Path]) -> FileResponse:
        if not path:
            raise HTTPException(404, 'Image not available offline yet.')
        return FileResponse(path, headers={'Cache-Control': 'public, max-age=604800'})

    @app.get('/img/ability/{slot}/{filename}')
    def ability(slot: str, filename: str):
        return image(s.images.ability(slot, filename))

    @app.get('/img/{kind}/{key}')
    def champion_image(kind: str, key: int):
        return image(s.images.item(kind, key) if kind in ('item', 'rune', 'spell') else s.images.champion(kind, key))

    root = Path(web_dir).resolve()

    @app.get('/{path:path}')
    def web(path: str):
        target = (root / path).resolve()
        if path and target.is_relative_to(root) and target.is_file():
            hashed = path.startswith('assets/')
            return FileResponse(target, headers={'Cache-Control': 'public, max-age=31536000, immutable' if hashed else 'no-cache'})
        if path.startswith(('api/', 'img/', 'assets/')) or not (root / 'index.html').is_file():
            raise HTTPException(404, 'Not found. Build the interface with: npm run build (in the web folder).')
        return FileResponse(root / 'index.html', headers={'Cache-Control': 'no-cache'})

    return app
