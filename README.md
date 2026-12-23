# League Draft Assistant

A premium, local-first League of Legends draft coach. It runs as a desktop window with a dark
dashboard UI, a deterministic 0–100 scoring engine, an optional local AI coach (Ollama), a full
pick/ban draft simulator, and SQLite-backed history, settings, and champion pool storage.

The app works completely offline and with no AI installed. Ollama only ever **explains** what the
deterministic engine already decided — it never invents champions, stats, or counters.

## Architecture

```
Data Dragon API ─▶ Champion Data ─▶ Deterministic Engine ─▶ Recommendations ─▶ NiceGUI Dashboard
                                          │                          │
                                          ▼                          ▼
                              Matchup Evidence Providers     Ollama (explains results)
                              (imported / local cache /            (optional, GPU-only
                               Riot computed / none)                 by default)

SQLite (data/league_draft_assistant.db)
  ├─ settings           user preferences (UI mode, comfort weight, coach personality, ...)
  ├─ champion_pool      personal comfort pool per role
  ├─ pick_counts        comfort/usage tracking
  ├─ drafts             saved draft history
  ├─ matchup_records    imported/computed counter-pick evidence
  ├─ champion_profiles  champion identity overrides
  └─ ai_responses       optional AI response cache
```

Key modules under `src/`:

| Module | Responsibility |
|---|---|
| `config.py` | All settings, env vars, coach personalities, model presets, evidence thresholds |
| `db.py` | SQLite storage layer — self-healing, never crashes on a missing/corrupt DB |
| `ddragon.py` | Data Dragon patch + champion data, with offline cache fallback |
| `knowledge.py` | Champion trait/profile data (roles, damage type, engage/peel/CC/etc.) |
| `draft.py` | In-memory draft state (picks/bans per side) |
| `matchups.py` | Provider-based matchup evidence + strict counter-evidence labeling |
| `archetype.py` | Detects draft identity, weaknesses, and enemy threats from team composition |
| `recommender.py` | Deterministic scoring engine — produces structured recommendation objects |
| `profiles.py` | Champion identity profiles (strengths/weaknesses/needs), heuristic, not matchup evidence |
| `services.py` | `SettingsService` and `ChampionPoolService` |
| `history.py` | Draft history + comfort/favorite tracking (SQLite-backed) |
| `simulator.py` | Tournament-order pick/ban draft simulator |
| `summoner.py` | Optional Riot ID import (most-played champions → suggested pool) |
| `ollama_client.py` | Local AI coach client: personalities, model presets, GPU enforcement |
| `report.py` | Draft report export (Markdown + JSON) |
| `web_ui.py` / `styles.py` | NiceGUI dashboard (pages, components, CSS) |

## How recommendations work

Every eligible champion is scored 0–100 from independent factors: role fit, team-need fill,
counter evidence, synergy with allies, answers to the enemy draft/lane opponent, damage balance,
CC/utility, blind-pick safety, intent fit, pick-phase fit, and comfort-pool bonus. The full
breakdown is visible in **Advanced mode**.

### Recommendation labels

| Label | Meaning |
|---|---|
| Confirmed Counter | Real matchup evidence: win-rate delta ≥ 4% over ≥ 5,000 games |
| Strong Draft Answer | Real matchup evidence: delta ≥ 2% over ≥ 1,000 games |
| Possible Answer | Real matchup evidence: delta ≥ 1.5% over ≥ 500 games |
| Composition Fit | Fills a team need (frontline, CC, damage balance, archetype gap) |
| Synergy Pick | Strong ally pair synergy |
| Safe Blind | Broadly stable pick with no specific edge detected |
| Data Unavailable | No matchup data exists for this matchup |

**"Confirmed Counter" is evidence-gated, never inferred from score math alone.** Without real
matchup data meeting the sample-size + win-rate-delta thresholds, nothing is ever labeled a
counter — the engine falls back to composition/synergy/safe-blind reasoning instead. Thresholds
are configurable in `src/config.py` / `.env` (`MIN_MATCHUP_SAMPLE_SIZE`).

### Matchup data

The matchup layer aggregates from multiple providers so the app never depends on a manually
populated file:

- **Imported** — any `data/matchups/matchups_*.json` file
- **Local cache** — computed matchups saved to SQLite over time
- **Riot computed** — placeholder hook for a future background Match-V5 collection pipeline
- **None** — recommendations still work, just labeled by composition logic instead of counters

To import matchup data, drop a JSON file into `data/matchups/`:

```json
{
  "patch": "16.21",
  "source": "imported",
  "matchups": [
    {
      "champion": "Lissandra",
      "enemy": "Ahri",
      "role": "MID",
      "games": 6200,
      "championWinRate": 56.1,
      "enemyWinRate": 50.0,
      "delta": 6.1,
      "source": "manual_import",
      "lastUpdated": "2026-05-30"
    }
  ]
}
```

## Champion pool & comfort weighting

Settings → General lets you enable/disable **comfort weighting** and tune its strength (0–1). When
enabled, champions in your personal pool (Champion Pool tab) get a small score bonus (capped at 8
points) plus a history-based "favorite" bonus from how often you've picked them before. This never
overrides correctness — it only nudges among already-reasonable picks. The Draft tab's Advanced
mode shows three explicit picks side by side: **Best Pick** (raw score, no comfort), **With
Comfort** (comfort-weighted), and **Comfort Pick** (best score among only your pool champions).

You can also import a starting pool from your Riot ID's match history (Champion Pool tab → Import
from Riot ID), if `RIOT_API_KEY` is configured — this is fully optional and never blocks the app.

## Draft simulator

The Simulator tab walks through the standard competitive draft order (6 bans, B1/R1-R2/B2-B3/R3,
4 more bans, R4/B4-B5/R5), tracks whose turn it is, flags counter-pick windows versus blind-pick
windows, warns about enemy flex picks, and shows live pick/ban suggestions for whoever is on the
clock. Undo/redo and reset are supported.

## AI Coach (optional, local, GPU-enforced by default)

The AI coach (Ollama) only explains the deterministic engine's output — it's explicitly instructed
to never invent champions, stats, counters, or patch data, and never change a recommendation
label. If Ollama is unavailable, disabled, or blocked, a deterministic fallback explanation is
shown instead — **the app never blocks on Ollama being online.**

- **Personalities** (Settings → AI Coach): Pro Coach, Solo Queue Coach, Clash/Tournament Coach,
  Beginner Friendly, High Elo Analyst, Content Creator Mode. These only change explanation tone.
- **Model presets**: Fast (`llama3.2:3b`), Balanced (`qwen2.5:7b-instruct-q4_K_M`), Quality
  (`llama3.1:8b-instruct-q4_K_M`). You can also pick any locally installed model directly.
- **GPU enforcement**: with `OLLAMA_REQUIRE_GPU=true` (default), the app polls `ollama ps` after
  warm-loading the model and requires GPU offload ≥ `OLLAMA_MIN_GPU_PERCENT` (default 95%) before
  it will run analysis. If the model is running on CPU/hybrid, or GPU status can't be verified, the
  AI Coach panel shows a clear "paused — not running on GPU" message instead of silently using CPU.
  Switch the toggle to "Best effort" (Settings → AI Coach) to allow CPU/hybrid, or "AI off" to
  disable entirely.

## Setup

### Requirements

- Python 3.10+
- Ollama (optional, only for AI explanations)

### Install

```bash
pip install -r requirements.txt
```

For running tests, install dev dependencies instead:

```bash
pip install -r requirements-dev.txt
```

### Configure

```bash
cp .env.example .env
```

Edit `.env` as needed. Nothing is required to run the app — `RIOT_API_KEY` and Ollama are both
optional. `.env` is gitignored; never commit real API keys.

### Run Ollama (optional)

```bash
ollama pull llama3.1:8b
```

Set `OLLAMA_MODEL` in `.env`, or pick a model/preset later from Settings → AI Coach.

### Start the app

```bash
python app.py
```

Opens as a native desktop window (via pywebview) by default. Set `LDA_NATIVE=false` to run as a
plain browser app at `http://localhost:8080` (port configurable via `LDA_PORT`) instead.

## Interface

- **Topbar** — patch badge, AI status, matchup evidence status, Simple/Advanced toggle, refresh
- **Draft tab** — role/side selection, champion browser (add as ally / enemy / ban), draft board,
  draft identity card, recommendations with score breakdowns (Advanced), AI Coach panel, Save and
  Report (Markdown/JSON export) actions
- **Simulator tab** — full pick/ban order, timeline, flex-pick risk warnings, live suggestions
- **Champion Pool tab** — manage your comfort pool per role, optional Riot ID import
- **History tab** — saved drafts with restore/delete
- **Data Status tab** — champion/patch counts, matchup evidence sources, AI runtime telemetry
- **Settings tab** — UI mode, comfort weighting, AI coach personality/model/GPU mode, help text

**Simple mode** shows clean recommendation cards only. **Advanced mode** additionally shows score
breakdowns, theoretical/realistic/comfort best-pick tiles, and draft-strategy controls (intent,
pick phase, lane opponent).

## Configuration reference

| Variable | Default | Description |
|---|---|---|
| `RIOT_API_KEY` | (empty) | Optional, enables Riot ID summoner import |
| `RIOT_REGION` | `euw1` | Platform region, used for both Data Dragon defaults and Riot API routing |
| `TARGET_PATCH` | `16.21` | Preferred patch version; falls back to the latest available if not published yet |
| `DD_URL` | `https://ddragon.leagueoflegends.com` | Data Dragon base URL |
| `OLLAMA_ENABLED` | `true` | Enable/disable the AI coach entirely |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server address |
| `OLLAMA_MODEL` | `llama3.1:8b` | Model used for analysis |
| `OLLAMA_REQUIRE_GPU` | `true` | Require verified GPU offload before running AI analysis |
| `OLLAMA_MIN_GPU_PERCENT` | `95` | Minimum GPU offload percent required when GPU-only is enabled |
| `OLLAMA_KEEP_ALIVE` | `-1` | Keep the model loaded in memory between requests |
| `OLLAMA_NUM_GPU` | `999` | Requested GPU layer offload (actual result verified via `ollama ps`) |
| `OLLAMA_MAIN_GPU` | `0` | Preferred GPU device index |
| `OLLAMA_TIMEOUT_SECONDS` | `25` | Request timeout |
| `OLLAMA_TEMPERATURE` | `0.35` | LLM sampling temperature |
| `MIN_MATCHUP_SAMPLE_SIZE` | `500` | Minimum games required for any matchup evidence to count |
| `COMFORT_WEIGHT` | `0.5` | Default comfort-pool weighting strength (0–1) |
| `LDA_NATIVE` | `true` | `false` runs as a browser app instead of a native window |
| `LDA_PORT` | `8080` | Local server port |

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

Tests cover draft state, the recommendation engine (including the evidence-gated "Confirmed
Counter" rule), matchup evidence thresholds, archetype detection, SQLite storage (including
corrupt-file recovery), settings/pool services, the draft simulator, history, and report export.
Every test uses an isolated temporary SQLite file — none of them touch your real `data/` directory.

To sanity-check the whole project compiles:

```bash
python -m compileall src app.py tests
```

## Manual test checklist

- [ ] App launches with no Ollama running — recommendations and the rest of the UI still work
- [ ] Add/remove picks and bans on both sides; duplicates are rejected
- [ ] Switch role/side — recommendations and draft identity update immediately
- [ ] Toggle Simple ⇄ Advanced — score breakdowns and best-pick tiles appear/disappear
- [ ] Enable comfort weighting, add a champion to your pool, confirm its score/badge change
- [ ] Click "Ask AI Coach" with Ollama running on GPU — get a written explanation
- [ ] Force GPU-only mode with Ollama on CPU — see the "paused, not on GPU" banner, not a crash
- [ ] Save a draft, see it in History, restore it, delete it
- [ ] Open a draft Report, copy Markdown and JSON
- [ ] Step through the Simulator from ban phase to a completed draft, then Undo and Reset
- [ ] Refresh data — patch/champion counts update, no errors if offline

## What still requires real data

- **Matchup evidence** ships empty by default — without imported or computed matchup records, all
  recommendations are composition/synergy-based and explicitly labeled as such (never faked).
- **Riot summoner import** requires a personal `RIOT_API_KEY` — without one, the Champion Pool tab
  shows a note and you manage your pool manually.
- **Champion identity profiles** (`src/profiles.py`) are heuristics derived from role/tag data, not
  real win-rate evidence — they inform archetype detection and explanations, never "Confirmed
  Counter" labels.

## Known limitations

- No bundled matchup dataset; you must import or compute your own for counter-evidence labels.
- The Riot Match-V5 "computed matchup" provider is an architectural placeholder (Phase 9/future
  background collection) and currently returns no records on its own.
- PDF/image draft export was intentionally left out in favor of Markdown/JSON to avoid heavy
  dependencies; both are easy to convert externally if needed.

## Stack

- Python 3 / NiceGUI (desktop window via pywebview, or plain browser)
- SQLite (stdlib `sqlite3`) for all persistent storage
- Riot Data Dragon CDN (champion data + icons), optional Riot Account-V1/Match-V5 APIs
- Ollama (optional local LLM) via `requests`
- `python-dotenv` for `.env` loading
- `pytest` for tests (dev-only)
