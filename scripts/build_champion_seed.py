"""Rebuild data/seeds/champions.json from public champion data.

Sources: Riot Data Dragon (stats, tips, spells), Community Dragon (damage type, playstyle
ratings, ability text) and Meraki Analytics (role play rates).
Run after a new champion or a large rework:  python scripts/build_champion_seed.py
"""

from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data' / 'seeds' / 'champions.json'
DD = 'https://ddragon.leagueoflegends.com'
CD = 'https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/champions'
RATES = 'https://cdn.merakianalytics.com/riot/lol/resources/latest/en-US/championrates.json'
ROLE = {'TOP': 'top', 'JUNGLE': 'jungle', 'MIDDLE': 'mid', 'BOTTOM': 'adc', 'UTILITY': 'support'}

HARD_CC = r'knock(?:s|ing|ed)?[ -]?(?:up|back|aside|down)|stun|root|charm|fear|flee|taunt|suppress|polymorph|sleep|airborne|pull(?:s|ing|ed)?|berserk|stasis'
SOFT_CC = r'slow|silenc|ground(?:ed|ing)|blind|cripple|nearsight'
DASH = r'\bdash|\bleap|\bblink|\bcharges? (?:at|toward|forward)|\bjump|teleport|\blunge|\bvault|\bflips?\b'
ALLY = r'(?:shield|heal|restor|protect|grant|empower)[^.]{0,80}\b(?:ally|allies|allied)|\b(?:ally|allies|allied)[^.]{0,60}(?:shield|heal|restor|protect|immun)'
STACK = r'permanent|infinitely|stacks? (?:of|on)[^.]{0,40}(?:kill|minion)|each (?:kill|takedown)[^.]{0,40}(?:increase|gain)'


def get(url):
    r = requests.get(url, timeout=40, headers={'User-Agent': 'Mozilla/5.0'})
    r.raise_for_status()
    return r.json()


def clean(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', text or '')).strip()


def hits(pattern: str, text: str) -> int:
    return len(re.findall(pattern, text, re.I))


def derive_traits(dd: dict, cd: dict) -> dict:
    play, tags = cd['playstyleInfo'], dd['tags']
    raw = [cd['passive'].get('description', '')] + [s.get('dynamicDescription') or s.get('description', '') for s in cd['spells']]
    spells = [clean(t) for t in raw]
    text = ' '.join(spells)
    ranged = dd['stats']['attackrange'] >= 350
    hard = sum(bool(re.search(HARD_CC, t, re.I)) for t in spells)
    soft = sum(bool(re.search(SOFT_CC, t, re.I)) for t in spells)
    dash = sum(bool(re.search(DASH, t, re.I)) for t in spells)
    ally = sum(bool(re.search(ALLY, t, re.I)) for t in spells)
    ult_cc = bool(re.search(HARD_CC, spells[-1], re.I))
    dmg, dur, cc, mob, util = (play[k] for k in ('damage', 'durability', 'crowdControl', 'mobility', 'utility'))
    magic_n, phys_n = hits('magic damage', text), hits('physical damage|attack damage', text)
    kind = cd['tacticalInfo']['damageType']
    share = 0.92 if kind == 'kMagic' else 0.08 if kind == 'kPhysical' else 0.5
    if magic_n + phys_n >= 3:
        share = 0.7 * share + 0.3 * magic_n / (magic_n + phys_n)
    power = 0.7 + 0.85 * dmg
    t = {
        'magic': power * share,
        'physical': power * (1 - share),
        'frontline': (dur - 1) * 1.45 + (0.35 if 'Tank' in tags else 0) + (0.3 if not ranged and dur > 1 else 0),
        'cc': (cc - 1) * 0.9 + hard * 0.5 + soft * 0.18,
        'engage': (0.55 * hard + 0.45 * min(dash, 2) + 0.4 * (dur - 1) + (0.6 if ult_cc else 0)) * (0.75 if ranged else 1.0) if hard else 0.25 * dash,
        'peel': (util - 1) * 0.85 + 0.6 * min(ally, 3) + 0.22 * hard + (0.3 if 'Support' in tags else 0),
        'dive': 0.55 * (mob - 1) + 0.45 * min(dash, 3) + (0.7 if 'Assassin' in tags else 0) + (0.35 if not ranged and dmg == 3 else 0) - (0.4 if ranged and mob == 1 else 0),
        'poke': (0.9 if ranged else 0) + (0.55 * (dmg - 1) if ranged else 0) + (0.8 if 'Mage' in tags and mob == 1 else 0) + 0.15 * hits(r'long range|large distance|global|missile', text),
        'scaling': 1.1 + (1.2 if 'Marksman' in tags else 0) + (0.7 if 'Mage' in tags else 0) + 0.45 * min(3, hits(STACK, text)) - (0.3 if 'Assassin' in tags else 0),
        'early': 1.0 + (0.7 if 'Fighter' in tags else 0) + (0.6 if 'Assassin' in tags else 0) + dd['info']['attack'] * 0.06 - 0.3 * min(2, hits(STACK, text)),
        'pick': 0.35 * hard + (0.8 if 'Assassin' in tags else 0) + (0.5 if re.search(r'pull|charm|sleep|suppress|invisib|camouflag', text, re.I) else 0) + (0.3 if ranged and hard else 0),
    }
    return {k: round(max(0.0, min(4.0, v)), 2) for k, v in t.items()}


def main() -> None:
    version = get(f'{DD}/api/versions.json')[0]
    full = get(f'{DD}/cdn/{version}/data/en_US/championFull.json')['data']
    rates = get(RATES)
    with ThreadPoolExecutor(8) as pool:
        cds = dict(pool.map(lambda c: (c['key'], get(f"{CD}/{c['key']}.json")), full.values()))
    out = {}
    for c in full.values():
        cd = cds[c['key']]
        shares = {ROLE[r]: v['playRate'] for r, v in rates['data'].get(c['key'], {}).items() if v['playRate'] > 0}
        total = sum(shares.values())
        spells = [{'slot': 'P', 'name': c['passive']['name'], 'icon': c['passive']['image']['full'], 'text': clean(c['passive']['description'])}]
        spells += [{'slot': k, 'name': s['name'], 'icon': s['image']['full'], 'text': clean(s['description'])} for k, s in zip('QWER', c['spells'])]
        out[c['key']] = {
            'id': c['id'], 'name': c['name'], 'title': c['title'], 'tags': c['tags'],
            'traits': derive_traits(c, cd),
            'roleShares': {r: round(v / total, 3) for r, v in shares.items()} if total else {},
            'damage': cd['tacticalInfo']['damageType'][1:].lower(),
            'difficulty': cd['tacticalInfo']['difficulty'],
            'playstyle': cd['playstyleInfo'],
            'ranged': c['stats']['attackrange'] >= 350,
            'spells': spells, 'tips': c['allytips'][:3], 'against': c['enemytips'][:3],
        }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({'version': version, 'ratesPatch': rates.get('patch', ''), 'champions': out}, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f'{len(out)} champions, patch {version}, {OUT.stat().st_size // 1024} KB')


if __name__ == '__main__':
    sys.exit(main())
