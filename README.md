# League Draft Assistant

A desktop companion for League of Legends drafts, for solo queue and tournament play. It follows your champion select, suggests picks and bans with reasons, and shows how both teams compare, using real ranked matches.

## Start

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
cd web; npm install; npm run build; cd ..
.venv\Scripts\python app.py
```

Add `--browser` to use your browser instead of a window.

To install it as a normal Windows app with a Start menu entry:

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python scripts\build_app.py
powershell -ExecutionPolicy Bypass -File dist\install.ps1
```

`install.ps1 -Uninstall` removes the app and keeps your data.

## What it does

- **Draft.** One board for solo queue and the 20-step tournament order, including Fearless series. Click, drag or type a name and press Enter. Everything can be undone.
- **Live sync.** Champion select in the League client appears by itself, and win or loss is filled in afterwards. The app never reads player names and never picks or bans for you.
- **Builds.** Runes, items, summoner spells and skill order for the champion you hover, pick or plan, taken from high-rank games. Games against your lane opponent count extra, and flexible items are ordered by the enemy team, with the reason shown.
- **Runes in one click.** Sends the page to your client as "Draft Assistant". Pages you made yourself are never changed. It can also happen on lock-in, if you turn that on in Settings.
- **Suggestions.** Every score starts at 50 and is the sum of visible, signed factors: patch strength, lane matchup, synergy, composition, your comfort. A losing matchup lowers the score.
- **Champions.** Tier list, matchups, duos, win rate by game length and abilities.
- **Pool and history.** Import your ranked record with your Riot ID, save drafts, mark results.
- **Coach.** Explains the suggestions in plain words. With [Ollama](https://ollama.com) running it uses a local AI. Without it, it writes a summary from the engine. The AI only explains; it never adds champions, counters or numbers.

## Match data

A Riot API key is only needed to collect matches or import your ranked record. Everything else works without one.

Open **Match data**, paste a Riot API key and press **Collect matches**. The app keeps the two newest patches. Statistics switch on at 1,000 matches, and about 20,000 gives solid coverage of common lanes. Development keys expire after 24 hours, but collected matches stay. When a newer patch makes your matches outdated, the app says so and offers to update them. Older matches stay in use until 1,000 newer ones are in.

Small samples are pulled toward average, so a few lucky games never look like a strong counter. **Run the test** on the same page checks the predictions on matches the model has not seen. Draft decides only a small part of a game, so expect results in the mid 50s.

## Your data

Everything stays on your computer: in `data/` when run from this folder, or in `%LOCALAPPDATA%\League Draft Assistant` when installed. The Riot key is stored in `.env` next to it and is never sent anywhere except Riot.

## Development

```powershell
.venv\Scripts\python -m pytest
cd web; npm test; npm run typecheck
$env:LDA_API = 'http://127.0.0.1:8765'; npm run dev
```

`scripts/build_champion_seed.py` and `scripts/build_gear_seed.py` rebuild the bundled champion and item data after big patches. `scripts/build_app.py` ships your collected matches inside the app, so a new install has statistics from the start. New champions are added automatically when online.

| Path | Purpose |
|---|---|
| `src/engine.py` | Scoring, bans, compositions |
| `src/stats.py` | Match storage, win rate model, prediction test |
| `src/collector.py`, `src/riot_api.py` | Collecting matches within Riot's rate limits |
| `src/builds.py`, `src/advice.py`, `src/gear.py` | Reading builds from matches, build advice, items and runes |
| `src/live.py` | Champion select, rune page and results from the client |
| `src/coach.py` | Coach and its fallback |
| `src/api.py` | Local server |
| `web/` | Interface (React) |

## Legal

League Draft Assistant isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.

A Riot development key is for personal use only. Do not publish this app with a key inside it.
