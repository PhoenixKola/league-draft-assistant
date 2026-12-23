"""Local HTTP API and static file server. Binds to this computer only."""

from __future__ import annotations

import json
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .champions import Catalog
from .coach import PERSONALITIES, Coach, describe, written_summary
from .collector import TIERS, Collector
from .config import DB_FILE, STATS_FILE, WEB_DIR
from .db import Database
from .engine import INTENTS, MIN_DATA, DraftInput, Engine, Pick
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
        self.stats = StatsStore(Path(stats_path))
        self.engine = Engine(self.catalog)
        self.images = ImageCache(self.catalog)
        self.collector = Collector(self.stats, on_update=self.publish)
        self.live = LiveClient()
        self.coach = Coach()
        self.key_state = 'unchecked'
        self.version = 0

    def publish(self) -> None:
        self.engine.set_model(self.stats.model)
        self.version += 1

    def start_background(self) -> None:
        def boot():
            self.stats.rebuild()
            self.publish()
            if self.catalog.refresh():
                self.publish()
            self.images.prefetch(('icon', 'loading', 'splash'))
        threading.Thread(target=boot, daemon=True, name='boot').start()

    def riot(self) -> RiotApi:
        key = current_key()
        if not key:
            raise HTTPException(400, 'Add a Riot API key first.')
        return RiotApi(key)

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
        return {**self.stats.summary(), 'collector': self.collector.status(), 'keyState': 'none' if not current_key() else self.key_state,
                'minimum': MIN_DATA, 'version': self.version}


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
        return s.live.poll()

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
        s.key_state = 'unchecked'
        return check_key()

    @app.post('/api/riot/check')
    def check_key() -> dict:
        s.riot().get(s.library.settings()['riot_region'], '/lol/status/v4/platform-data', max_wait=10)
        s.key_state = 'ok'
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
        return image(s.images.champion(kind, key))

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
