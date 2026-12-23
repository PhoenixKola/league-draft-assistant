"""Premium dark dashboard styling for the NiceGUI front end (Phase 1/13).

Exposes the global CSS string plus two small presentation helpers
(`badge_class_for`, `score_color`) used by web_ui.py to keep visual rules
(colors, thresholds) out of the page-building code.
"""

from __future__ import annotations

CSS = """
:root {
    --bg: #0b0d12;
    --panel: #12151c;
    --panel-2: #161a23;
    --line: #232733;
    --line-soft: #1b1f29;
    --text: #e6e9ef;
    --muted: #8b93a3;
    --blue: #2f8cff;
    --red: #ff5d6c;
    --green: #10b981;
    --amber: #f59e0b;
    --violet: #8b5cf6;
}

body, .q-page, .nicegui-content {
    background: var(--bg) !important;
    color: var(--text);
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
}

* { scrollbar-width: thin; scrollbar-color: #2a2f3b transparent; }
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-thumb { background: #2a2f3b; border-radius: 8px; }

.top-bar {
    background: linear-gradient(180deg, #141821 0%, #11141b 100%);
    border-bottom: 1px solid var(--line);
    padding: 10px 18px;
    position: sticky;
    top: 0;
    z-index: 50;
}

.lda-tabs {
    background: var(--panel) !important;
    border-bottom: 1px solid var(--line);
}

.lda-panels { background: var(--bg) !important; }

.page-pad { padding: 18px; }

.app-shell {
    display: grid;
    grid-template-columns: 360px 1fr 420px;
    gap: 18px;
    padding: 18px;
    align-items: start;
}

@media (max-width: 1400px) {
    .app-shell { grid-template-columns: 320px 1fr 360px; }
}

.panel-stack { min-width: 0; }
.right-panel { min-width: 0; }

.lda-card {
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 16px;
}

.section-title {
    font-size: 0.95rem;
    font-weight: 700;
    color: var(--text);
}

.muted-label {
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--muted);
}

.role-btn { min-width: 56px; }

.champion-card {
    display: flex;
    align-items: center;
    gap: 10px;
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    border-radius: 10px;
    padding: 6px 8px;
    transition: border-color 0.15s ease;
}
.champion-card:hover { border-color: var(--blue); }

.champion-icon {
    width: 34px; height: 34px;
    border-radius: 8px;
    object-fit: cover;
    flex-shrink: 0;
}

.rec-icon { width: 44px; height: 44px; border-radius: 10px; object-fit: cover; flex-shrink: 0; }

.champion-name { font-size: 0.85rem; font-weight: 600; color: var(--text); }
.champion-roles { font-size: 0.68rem; color: var(--muted); text-transform: capitalize; }

.rec-name { font-size: 1rem; font-weight: 700; color: var(--text); }
.rec-reason { font-size: 0.78rem; color: var(--muted); }

.score-bar {
    height: 6px;
    background: #1f2330;
    border-radius: 4px;
    overflow: hidden;
}
.score-bar-fill { height: 100%; border-radius: 4px; transition: width 0.2s ease; }

.team-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
}

.team-card {
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    border-radius: 12px;
    padding: 12px;
    border-top: 3px solid var(--line);
}
.team-blue { border-top-color: var(--blue); }
.team-red { border-top-color: var(--red); }

.slot-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
}

.slot-row {
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--panel);
    border: 1px solid var(--line-soft);
    border-radius: 8px;
    padding: 4px 6px;
}

.empty-slot {
    display: block;
    font-size: 0.72rem;
    color: #4b5266;
    border: 1px dashed var(--line-soft);
    border-radius: 8px;
    padding: 6px 8px;
    text-align: center;
}

.best-tile {
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    border-radius: 10px;
    padding: 10px 12px;
    text-align: center;
}

.lda-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    padding: 32px 12px;
    color: var(--muted);
}
.lda-empty-icon { color: #3a4050; margin-bottom: 8px; }
.lda-empty-title { font-size: 0.9rem; font-weight: 700; color: var(--text); }
.lda-empty-sub { font-size: 0.75rem; color: var(--muted); margin-top: 2px; }

.stat-chip {
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    border-radius: 10px;
    padding: 10px 12px;
}
.stat-value { font-size: 1.1rem; font-weight: 800; color: var(--text); }
.stat-caption { font-size: 0.68rem; color: var(--muted); margin-top: 2px; }

.status-grid, .runtime-grid {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 10px;
}
.runtime-grid { grid-template-columns: repeat(3, 1fr); }

.note-box {
    background: rgba(245, 158, 11, 0.08);
    border: 1px solid rgba(245, 158, 11, 0.3);
    border-radius: 10px;
    padding: 10px 12px;
}

.error-banner {
    background: rgba(255, 93, 108, 0.08);
    border: 1px solid rgba(255, 93, 108, 0.3);
    border-radius: 10px;
    padding: 10px 12px;
}

.settings-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
}
@media (max-width: 1100px) {
    .settings-grid { grid-template-columns: 1fr; }
}

.sim-grid {
    display: grid;
    grid-template-columns: 360px 1fr 380px;
    gap: 18px;
    align-items: start;
}
@media (max-width: 1400px) {
    .sim-grid { grid-template-columns: 320px 1fr 340px; }
}

.current-action {
    display: flex;
    align-items: center;
    gap: 10px;
    border: 1px solid var(--line-soft);
    border-left: 4px solid var(--line);
    border-radius: 10px;
    padding: 12px;
}
.current-action.done { border-left-color: var(--green); }

.timeline {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
}
.tl-step {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    width: 46px;
    height: 46px;
    border-radius: 8px;
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    opacity: 0.55;
}
.tl-done { opacity: 1; }
.tl-current {
    opacity: 1;
    border-color: var(--blue);
    box-shadow: 0 0 0 1px var(--blue);
}
.tl-blue { border-bottom: 3px solid var(--blue); }
.tl-red { border-bottom: 3px solid var(--red); }
.tl-kind { font-size: 0.6rem; color: var(--muted); }
.tl-name { font-size: 0.55rem; color: var(--text); max-width: 42px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.pool-grid {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 14px;
}
@media (max-width: 1400px) {
    .pool-grid { grid-template-columns: repeat(3, 1fr); }
}
@media (max-width: 900px) {
    .pool-grid { grid-template-columns: 1fr 1fr; }
}

.pool-chip {
    display: flex;
    align-items: center;
    gap: 6px;
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    border-radius: 999px;
    padding: 4px 8px;
}

.report-dialog { width: min(720px, 92vw); max-width: 720px; background: var(--panel); }
.report-scroll { height: 60vh; }

/* -- Champ Select (tournament draft) -------------------------------------- */
.side-select {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
    max-width: 760px;
    margin: 48px auto 0;
}
@media (max-width: 800px) {
    .side-select { grid-template-columns: 1fr; }
}

.side-card {
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 28px 22px;
    text-align: center;
    cursor: pointer;
    transition: border-color 0.15s ease, transform 0.15s ease;
}
.side-card:hover { transform: translateY(-2px); }
.side-card-blue { border-top: 4px solid var(--blue); }
.side-card-blue:hover { border-color: var(--blue); }
.side-card-red { border-top: 4px solid var(--red); }
.side-card-red:hover { border-color: var(--red); }

.step-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 0.7rem;
    color: var(--muted);
}

.sugg-card {
    background: var(--panel-2);
    border: 1px solid var(--line-soft);
    border-radius: 10px;
    padding: 10px 12px;
    margin-bottom: 8px;
    transition: border-color 0.15s ease;
}
.sugg-card:hover { border-color: var(--blue); }
.sugg-name { font-size: 0.88rem; font-weight: 700; color: var(--text); }
.sugg-reason { font-size: 0.72rem; color: var(--muted); }

.waiting-note {
    display: flex;
    align-items: center;
    gap: 10px;
    background: var(--panel-2);
    border: 1px dashed var(--line);
    border-radius: 10px;
    padding: 14px;
    color: var(--muted);
    font-size: 0.8rem;
}

/* Champ-select champion picker: fill the available vertical space. */
.cs-scroll {
    height: calc(100vh - 320px);
    min-height: 340px;
}

/* Let the champ-select grid stretch to the full viewport height. */
.sim-grid {
    min-height: calc(100vh - 210px);
}
"""

# Maps engine reasonType -> badge color/utility classes. Kept centralized so a
# new reason type only needs one line here instead of touching every card.
_BADGE_CLASSES = {
    'confirmed_counter': 'bg-green-9 text-white',
    'strong_draft_answer': 'bg-green-8 text-white',
    'possible_answer': 'bg-teal-8 text-white',
    'good_into': 'bg-teal-9 text-white',
    'composition_fit': 'bg-blue-9 text-white',
    'synergy_pick': 'bg-indigo-9 text-white',
    'safe_blind': 'bg-grey-8 text-white',
    'data_unavailable': 'bg-grey-9 text-white',
}


def badge_class_for(reason_type: str) -> str:
    return _BADGE_CLASSES.get(reason_type, 'bg-grey-8 text-white')


# Compact champ-select suggestion types -> badge classes.
_SUGGESTION_BADGE_CLASSES = {
    'Counter': 'bg-green-9 text-white',
    'Synergy': 'bg-indigo-9 text-white',
    'Comp Fit': 'bg-blue-9 text-white',
    'Safe Pick': 'bg-grey-8 text-white',
    'Ban Threat': 'bg-red-9 text-white',
}


def suggestion_badge_class(suggestion_type: str) -> str:
    return _SUGGESTION_BADGE_CLASSES.get(suggestion_type, 'bg-grey-8 text-white')


def score_color(score: float) -> str:
    if score >= 75:
        return '#10b981'
    if score >= 55:
        return '#2f8cff'
    if score >= 35:
        return '#f59e0b'
    return '#ff5d6c'
