"""Optional local AI coach (Ollama). Streams, can be cancelled, never blocks the app."""

from __future__ import annotations

import json
from typing import AsyncIterator, Optional

import httpx

from .champions import Catalog
from .config import OLLAMA_URL, ROLES

PERSONALITIES = {
    'pro': ('Pro coach', 'Precise and calm, like a professional analyst: draft identity, engage windows, scaling timers.'),
    'soloq': ('Solo queue', 'Direct and practical: ease of execution, carry potential and how to survive bad teammates.'),
    'clash': ('Clash captain', 'Prepares a five-stack: coordinated win conditions, shotcalling and objective plans.'),
    'beginner': ('Beginner friendly', 'Simple words, no jargon, encouraging. Say exactly what to focus on.'),
    'highelo': ('High elo', 'Dense and technical: tempo, wave states, cooldown windows and macro trades.'),
    'creator': ('Showtime', 'Energetic and entertaining, but strictly accurate.'),
}
GPU_MESSAGE = ('{model} is not running fully on your graphics card ({share}% on GPU). '
               'Pick a smaller model, close other GPU apps, or allow any hardware in Settings.')


def describe(analysis: dict, draft: dict, catalog: Catalog) -> str:
    """Plain-text facts for the model. It may explain these, never add to them."""
    side = draft['side']
    enemy = 'red' if side == 'blue' else 'blue'
    lines = [f"Patch {catalog.patch}. The player is on {side} side, role {draft['role']}."]
    for label, s in (('Their team', side), ('Enemy team', enemy)):
        picks = [f"{catalog.name(p['champion'])} ({r})" for p, r in zip([p for p in draft[s] if p], analysis['roles'][s])]
        comp = analysis['comp'][s]
        lines.append(f"{label}: {', '.join(picks) or 'no picks yet'}. Style: {', '.join(comp['tags']) or 'unclear'}. "
                     f"Concerns: {', '.join(comp['warnings']) or 'none'}.")
    if analysis['edge'] is not None:
        share = analysis['edge'] if side == 'blue' else 100 - analysis['edge']
        lines.append(f'Statistical draft estimate for the player: {share:.0f}%.')
    for lane in analysis['lanes']:
        if lane['games'] >= 20:
            lines.append(f"{lane['role']}: {catalog.name(lane['blue'])} wins {lane['winRate']}% vs {catalog.name(lane['red'])} over {lane['games']} games.")
    lines.append('Suggested picks:')
    for p in analysis['picks'][:4]:
        facts = '; '.join(f"{f['label']} {f['points']:+} ({f['detail']})" for f in p['factors'][:4])
        lines.append(f"- {catalog.name(p['champion'])} {p['role']}, score {p['score']}. {'. '.join(p['reasons'])}. Risks: {'. '.join(p['risks']) or 'none noted'}. Factors: {facts}")
    lines.append('Suggested bans: ' + ', '.join(f"{catalog.name(b['champion'])} ({b['reasons'][0]})" for b in analysis['bans'][:3]))
    return '\n'.join(lines)


def _lead(text: str) -> str:
    return text[:1].lower() + text[1:]


def written_summary(analysis: dict, draft: dict, catalog: Catalog) -> str:
    """The same story without AI, used whenever Ollama is off or unavailable."""
    side, picks = draft['side'], analysis['picks']
    foe = analysis['comp']['red' if side == 'blue' else 'blue']
    comp = analysis['comp'][side]
    parts = []
    if picks:
        best = picks[0]
        parts.append(f"**{catalog.name(best['champion'])}** leads at {best['score']}. " + '. '.join(best['reasons']) + '.')
        if best['risks']:
            parts.append('Watch out: ' + '. '.join(best['risks']) + '.')
        if len(picks) > 2:
            parts.append(f"If that is not your pick, consider **{catalog.name(picks[1]['champion'])}** ({_lead(picks[1]['reasons'][0])}) "
                         f"or **{catalog.name(picks[2]['champion'])}** ({_lead(picks[2]['reasons'][0])}).")
    elif analysis['edge'] is not None:
        share = analysis['edge'] if side == 'blue' else 100 - analysis['edge']
        parts.append(f"The picks are in. On picks alone your team wins about {share:.0f}% of the time.")
        lanes = [l for l in analysis['lanes'] if l['games'] and abs(l['edge']) > 0.3]
        lanes.sort(key=lambda l: l['edge'] if side == 'blue' else -l['edge'], reverse=True)
        for lane, lead in ((lanes[0], 'Your best lane is'), (lanes[-1], 'Play carefully in')) if lanes else ():
            ours = lane['edge'] > 0 if side == 'blue' else lane['edge'] < 0
            if ours == lead.startswith('Your'):
                mine, theirs = (lane['blue'], lane['red']) if side == 'blue' else (lane['red'], lane['blue'])
                parts.append(f"{lead} {'bot' if lane['role'] == 'adc' else lane['role']}: **{catalog.name(mine)}** into **{catalog.name(theirs)}**.")
    elif not comp['tags'] and not foe['tags']:
        return 'There is nothing to explain yet. Add a few picks first.'
    if comp['tags']:
        text = f"Your team is shaping up as {' and '.join(comp['tags']).lower()}."
        if comp['warnings']:
            text += f" Main concerns: {', '.join(comp['warnings']).lower()}."
        parts.append(text)
    if foe['tags']:
        parts.append(f"Expect {' and '.join(foe['tags']).lower()} from the enemy.")
    if picks and analysis['bans']:
        b = analysis['bans'][0]
        parts.append(f"Best ban left: **{catalog.name(b['champion'])}**. {b['reasons'][0]}.")
    return '\n\n'.join(parts)


class Coach:
    def __init__(self, base_url: str = OLLAMA_URL, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.base_url = base_url.replace('//localhost', '//127.0.0.1')
        self._transport = transport

    def _client(self, timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=self._transport)

    async def status(self) -> dict:
        try:
            async with self._client(httpx.Timeout(1.5, connect=0.5)) as c:
                resp = await c.get('/api/tags')
                return {'online': resp.status_code == 200, 'models': sorted(m['name'] for m in resp.json().get('models', []))}
        except (httpx.HTTPError, ValueError, KeyError):
            return {'online': False, 'models': []}

    async def _gpu_share(self, c: httpx.AsyncClient, model: str) -> Optional[int]:
        await c.post('/api/generate', json={'model': model, 'keep_alive': '30m'})
        for m in (await c.get('/api/ps')).json().get('models', []):
            if m.get('name') == model and m.get('size'):
                return round(m.get('size_vram', 0) / m['size'] * 100)
        return None

    async def stream(self, facts: str, fallback: str, model: str, mode: str, personality: str) -> AsyncIterator[dict]:
        def written(note):
            return [{'type': 'note', 'text': note}, {'type': 'text', 'text': fallback}, {'type': 'done', 'source': 'engine'}]

        if mode == 'off':
            for e in written('AI is off. This summary comes straight from the engine.'):
                yield e
            return
        status = await self.status()
        if not status['online'] or not status['models']:
            for e in written('Ollama is not running, so this summary comes straight from the engine.' if not status['online']
                             else 'Ollama has no models installed, so this summary comes straight from the engine.'):
                yield e
            return
        if model not in status['models']:
            model = status['models'][0]
        yield {'type': 'status', 'text': f'Loading {model}'}
        started = False
        try:
            async with self._client(httpx.Timeout(120, connect=3)) as c:
                if mode == 'gpu':
                    share = await self._gpu_share(c, model)
                    if share is not None and share < 95:
                        for e in written(GPU_MESSAGE.format(model=model, share=share)):
                            yield e
                        return
                style = PERSONALITIES.get(personality, PERSONALITIES['pro'])[1]
                system = ('You are a League of Legends draft coach. Explain the analysis you are given to one player. '
                          f'Style: {style} Use only the facts provided: never invent champions, statistics or counters, and never '
                          'change the order of suggestions. Offer options, not orders. Write at most 170 words in short paragraphs, '
                          'bold champion names with **, no headings, no lists.')
                body = {'model': model, 'stream': True, 'keep_alive': '30m', 'options': {'temperature': 0.35},
                        'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': facts}]}
                async with c.stream('POST', '/api/chat', json=body) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        chunk = json.loads(line) if line.strip() else {}
                        text = (chunk.get('message') or {}).get('content', '')
                        if text:
                            started = True
                            yield {'type': 'text', 'text': text}
            yield {'type': 'done', 'source': model}
        except (httpx.HTTPError, ValueError):
            if started:
                yield {'type': 'note', 'text': 'The AI stopped early.'}
                yield {'type': 'done', 'source': model}
            else:
                for e in written('The AI could not answer, so this summary comes straight from the engine.'):
                    yield e
