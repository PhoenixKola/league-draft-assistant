from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List

from .utils import clamp, slugify

PROFILE_KEYS = [
    'engage',
    'peel',
    'magic',
    'physical',
    'frontline',
    'cc',
    'poke',
    'dive',
    'scaling',
    'early',
    'pick',
]

ROLE_ORDER = ['top', 'jungle', 'mid', 'adc', 'support']

TAG_BASE = {
    'Tank': {'frontline': 3.0, 'engage': 2.2, 'peel': 2.0, 'cc': 2.8, 'physical': 1.2, 'early': 1.3},
    'Fighter': {'physical': 2.8, 'engage': 1.7, 'frontline': 1.4, 'dive': 2.0, 'early': 1.8, 'scaling': 1.2, 'cc': 0.8},
    'Mage': {'magic': 3.0, 'poke': 2.0, 'cc': 1.5, 'scaling': 2.2, 'early': 1.2},
    'Assassin': {'physical': 2.7, 'dive': 3.0, 'pick': 2.0, 'early': 1.9, 'scaling': 1.1},
    'Marksman': {'physical': 3.2, 'scaling': 3.0, 'poke': 1.4, 'early': 1.3},
    'Support': {'peel': 2.3, 'cc': 1.7, 'magic': 1.2, 'engage': 1.1, 'poke': 1.0, 'scaling': 1.1},
}

ROLE_OVERRIDES = {
    'aatrox': ['top'],
    'ahri': ['mid'],
    'akali': ['mid', 'top'],
    'alistar': ['support'],
    'amumu': ['jungle', 'support'],
    'anivia': ['mid'],
    'annie': ['mid', 'support'],
    'aphelios': ['adc'],
    'ashe': ['adc', 'support'],
    'aurora': ['mid', 'top'],
    'azir': ['mid'],
    'bard': ['support'],
    'belveth': ['jungle'],
    'blitzcrank': ['support'],
    'brand': ['support', 'mid'],
    'briar': ['jungle', 'top'],
    'caitlyn': ['adc'],
    'camille': ['top'],
    'cassiopeia': ['mid', 'top'],
    'chogath': ['top', 'mid'],
    'corki': ['mid', 'adc'],
    'darius': ['top'],
    'diana': ['jungle', 'mid'],
    'draven': ['adc'],
    'ekko': ['mid', 'jungle'],
    'elise': ['jungle'],
    'evelynn': ['jungle'],
    'ezreal': ['adc'],
    'fiddlesticks': ['jungle', 'support'],
    'galio': ['mid', 'support'],
    'gangplank': ['top'],
    'garen': ['top'],
    'gnar': ['top'],
    'gragas': ['jungle', 'top', 'support'],
    'gwen': ['top', 'jungle'],
    'hwei': ['mid', 'support'],
    'illaoi': ['top'],
    'irelia': ['top', 'mid'],
    'ivern': ['jungle'],
    'janna': ['support'],
    'jarvaniv': ['jungle', 'support'],
    'jax': ['top', 'jungle'],
    'jayce': ['top', 'mid'],
    'jhin': ['adc'],
    'jinx': ['adc'],
    'kaisa': ['adc'],
    'kalista': ['adc'],
    'karma': ['support', 'mid'],
    'karthus': ['jungle', 'mid'],
    'kassadin': ['mid'],
    'katarina': ['mid'],
    'kayle': ['top'],
    'kayn': ['jungle'],
    'kennen': ['top', 'mid'],
    'khazix': ['jungle'],
    'kindred': ['jungle'],
    'kled': ['top'],
    'kogmaw': ['adc'],
    'ksante': ['top'],
    'leblanc': ['mid'],
    'lee sin': ['jungle'],
    'leona': ['support'],
    'lillia': ['jungle', 'top'],
    'lissandra': ['mid'],
    'lucian': ['adc', 'mid'],
    'lulu': ['support'],
    'lux': ['support', 'mid'],
    'malphite': ['top', 'support'],
    'malzahar': ['mid'],
    'maokai': ['jungle', 'support', 'top'],
    'master yi': ['jungle'],
    'mel': ['mid', 'support'],
    'milio': ['support'],
    'miss fortune': ['adc', 'support'],
    'mordekaiser': ['top'],
    'morgana': ['support', 'jungle', 'mid'],
    'naafiri': ['mid', 'jungle'],
    'nami': ['support'],
    'nasus': ['top'],
    'nautilus': ['support', 'jungle'],
    'neeko': ['mid', 'support'],
    'nidalee': ['jungle'],
    'nilah': ['adc'],
    'nocturne': ['jungle', 'mid'],
    'nunu': ['jungle'],
    'olaf': ['top', 'jungle'],
    'orianna': ['mid'],
    'ornn': ['top'],
    'pantheon': ['support', 'top', 'mid'],
    'poppy': ['top', 'jungle', 'support'],
    'pyke': ['support', 'mid'],
    'qiyana': ['mid', 'jungle'],
    'quinn': ['top'],
    'rakan': ['support'],
    'rammus': ['jungle'],
    'reksai': ['jungle'],
    'rell': ['support', 'jungle'],
    'renata': ['support'],
    'renekton': ['top'],
    'rengar': ['jungle', 'top'],
    'rumble': ['top', 'jungle', 'mid'],
    'ryze': ['mid', 'top'],
    'samira': ['adc'],
    'sejuani': ['jungle', 'top'],
    'senna': ['support', 'adc'],
    'seraphine': ['support', 'adc', 'mid'],
    'sett': ['top', 'support'],
    'shaco': ['jungle', 'support'],
    'shen': ['top'],
    'shyvana': ['jungle', 'top'],
    'singed': ['top'],
    'smolder': ['adc', 'mid'],
    'sona': ['support'],
    'soraka': ['support'],
    'swain': ['support', 'mid', 'bot'],
    'sylas': ['mid', 'jungle'],
    'syndra': ['mid'],
    'tahm kench': ['support', 'top'],
    'taliyah': ['mid', 'jungle'],
    'talon': ['mid', 'jungle'],
    'taric': ['support'],
    'teemo': ['top'],
    'thresh': ['support'],
    'tristana': ['adc', 'mid'],
    'trundle': ['jungle', 'top'],
    'tryndamere': ['top', 'mid'],
    'twisted fate': ['mid'],
    'twitch': ['adc', 'support'],
    'udyr': ['jungle', 'top'],
    'urgot': ['top'],
    'varus': ['adc', 'mid'],
    'vayne': ['adc', 'top'],
    'veigar': ['mid', 'support', 'adc'],
    'velkoz': ['support', 'mid'],
    'vex': ['mid'],
    'vi': ['jungle'],
    'viego': ['jungle'],
    'viktor': ['mid'],
    'vladimir': ['mid', 'top'],
    'volibear': ['jungle', 'top'],
    'warwick': ['jungle', 'top'],
    'wukong': ['jungle', 'top'],
    'xayah': ['adc'],
    'xerath': ['support', 'mid'],
    'xin zhao': ['jungle'],
    'yasuo': ['mid', 'top'],
    'yone': ['mid', 'top'],
    'yorick': ['top'],
    'yuumi': ['support'],
    'zac': ['jungle', 'top', 'support'],
    'zed': ['mid', 'jungle'],
    'zeri': ['adc'],
    'ziggs': ['adc', 'mid'],
    'zilean': ['support', 'mid'],
    'zoe': ['mid'],
    'zyra': ['support', 'mid'],
}

CHAMPION_OVERRIDES = {
    'ahri': {'magic': 3.0, 'pick': 2.4, 'cc': 1.8, 'dive': 1.8},
    'akali': {'magic': 3.0, 'physical': 0.0, 'dive': 3.3},
    'alistar': {'engage': 3.0, 'frontline': 2.8, 'cc': 3.0, 'peel': 2.0, 'magic': 0.6},
    'amumu': {'engage': 3.2, 'frontline': 2.5, 'cc': 3.0, 'magic': 1.8},
    'anivia': {'magic': 3.2, 'waveclear': 2.5, 'peel': 2.2, 'scaling': 2.8},
    'annie': {'magic': 3.0, 'engage': 2.3, 'cc': 2.3, 'burst': 2.4},
    'ashe': {'physical': 2.8, 'peel': 1.8, 'cc': 2.0, 'poke': 2.2},
    'aurora': {'magic': 3.0, 'dive': 2.2, 'pick': 1.8},
    'azir': {'magic': 3.2, 'scaling': 3.0, 'peel': 1.4, 'poke': 2.0},
    'bard': {'pick': 2.4, 'peel': 2.1, 'cc': 2.3, 'magic': 1.6},
    'blitzcrank': {'pick': 3.1, 'engage': 2.6, 'cc': 2.4, 'frontline': 1.5},
    'brand': {'magic': 3.4, 'poke': 2.6, 'cc': 1.0, 'frontline': 0.0},
    'caitlyn': {'physical': 3.1, 'poke': 2.5, 'scaling': 2.4},
    'cassiopeia': {'magic': 3.3, 'dps': 2.6, 'frontline': 0.2, 'scaling': 2.8},
    'chogath': {'frontline': 3.1, 'cc': 2.5, 'magic': 1.8, 'pick': 1.6},
    'corki': {'magic': 2.6, 'physical': 1.6, 'poke': 2.7, 'scaling': 2.4},
    'diana': {'magic': 2.8, 'engage': 2.7, 'dive': 2.8},
    'draven': {'physical': 3.3, 'early': 2.8, 'scaling': 1.8},
    'ekko': {'magic': 3.0, 'dive': 2.8, 'pick': 2.0},
    'elise': {'magic': 2.8, 'early': 3.0, 'pick': 2.2},
    'ezreal': {'physical': 2.5, 'magic': 0.8, 'poke': 3.0, 'peel': 0.6},
    'fiddlesticks': {'magic': 3.0, 'engage': 3.0, 'cc': 2.5},
    'galio': {'magic': 1.6, 'frontline': 2.8, 'engage': 2.8, 'cc': 2.8, 'peel': 1.8},
    'gragas': {'magic': 2.3, 'engage': 2.5, 'frontline': 2.1, 'peel': 1.8, 'cc': 2.5},
    'hwei': {'magic': 3.4, 'poke': 2.9, 'cc': 1.7, 'waveclear': 2.7, 'scaling': 2.6},
    'ivern': {'peel': 2.8, 'engage': 1.3, 'magic': 1.5, 'frontline': 1.5},
    'janna': {'peel': 3.3, 'engage': 0.6, 'magic': 1.1, 'cc': 1.8},
    'jarvaniv': {'engage': 3.1, 'frontline': 2.1, 'physical': 2.4, 'cc': 1.9},
    'jhin': {'physical': 3.0, 'pick': 2.0, 'poke': 2.0, 'cc': 1.2},
    'jinx': {'physical': 3.2, 'scaling': 3.2, 'poke': 1.2},
    'kaisa': {'physical': 2.4, 'magic': 1.0, 'dive': 2.5, 'scaling': 2.8},
    'karma': {'peel': 2.4, 'poke': 2.4, 'magic': 2.0, 'engage': 0.7},
    'karthus': {'magic': 3.6, 'scaling': 2.8, 'frontline': 0.0},
    'kennen': {'magic': 2.6, 'engage': 2.8, 'cc': 2.2},
    'kindred': {'physical': 2.8, 'peel': 1.6, 'scaling': 2.2},
    'kogmaw': {'physical': 3.0, 'magic': 0.8, 'scaling': 3.2},
    'ksante': {'frontline': 3.2, 'engage': 2.3, 'peel': 2.0, 'cc': 2.2},
    'leblanc': {'magic': 3.1, 'pick': 2.7, 'dive': 2.4},
    'leona': {'engage': 3.2, 'frontline': 2.4, 'cc': 3.0, 'peel': 1.5},
    'lissandra': {'magic': 2.6, 'engage': 2.5, 'cc': 3.0, 'peel': 1.6},
    'lucian': {'physical': 3.0, 'early': 2.5, 'scaling': 2.0},
    'lulu': {'peel': 3.5, 'magic': 1.2, 'cc': 1.8, 'scaling': 1.8},
    'lux': {'magic': 3.0, 'poke': 2.7, 'pick': 2.0, 'cc': 2.0},
    'malphite': {'frontline': 3.0, 'engage': 3.3, 'cc': 2.6, 'magic': 1.0},
    'maokai': {'frontline': 3.0, 'engage': 2.8, 'peel': 2.0, 'cc': 2.8},
    'mel': {'magic': 3.0, 'poke': 2.5, 'peel': 1.5, 'scaling': 2.2},
    'milio': {'peel': 3.6, 'engage': 0.3, 'magic': 0.7, 'scaling': 1.9},
    'miss fortune': {'physical': 3.1, 'poke': 2.0, 'teamfight': 2.2},
    'morgana': {'magic': 2.7, 'peel': 2.3, 'pick': 2.5, 'cc': 2.8},
    'nami': {'peel': 2.4, 'engage': 1.5, 'magic': 1.7, 'cc': 2.0},
    'nautilus': {'engage': 3.0, 'frontline': 2.4, 'cc': 3.1, 'peel': 1.4},
    'neeko': {'magic': 3.0, 'engage': 2.5, 'cc': 2.5},
    'nidalee': {'magic': 2.1, 'physical': 1.0, 'poke': 3.1, 'early': 2.8},
    'orianna': {'magic': 3.0, 'peel': 1.8, 'engage': 2.1, 'scaling': 2.6},
    'ornn': {'frontline': 3.5, 'engage': 2.4, 'peel': 1.8, 'cc': 2.6},
    'pantheon': {'physical': 2.8, 'early': 2.8, 'pick': 2.0, 'cc': 1.6},
    'poppy': {'frontline': 2.8, 'peel': 2.5, 'engage': 1.8, 'cc': 2.2},
    'pyke': {'pick': 3.2, 'dive': 2.8, 'physical': 2.1, 'frontline': 0.0},
    'rakan': {'engage': 2.9, 'peel': 2.2, 'cc': 2.5, 'frontline': 1.4},
    'rell': {'engage': 3.3, 'frontline': 2.6, 'cc': 3.0, 'peel': 1.5},
    'renata': {'peel': 3.1, 'cc': 2.0, 'magic': 1.1},
    'rumble': {'magic': 3.3, 'engage': 1.4, 'frontline': 1.1},
    'samira': {'physical': 3.1, 'dive': 2.8, 'scaling': 2.1},
    'sejuani': {'frontline': 3.0, 'engage': 3.0, 'cc': 3.0, 'magic': 1.0},
    'senna': {'physical': 2.8, 'poke': 2.4, 'peel': 1.6, 'scaling': 2.6},
    'seraphine': {'magic': 2.7, 'peel': 2.2, 'cc': 2.4, 'scaling': 2.4},
    'sett': {'physical': 2.7, 'frontline': 2.2, 'engage': 2.4, 'cc': 1.9},
    'shen': {'frontline': 2.8, 'peel': 2.3, 'engage': 1.6, 'cc': 1.5},
    'smolder': {'physical': 2.5, 'magic': 0.7, 'scaling': 3.4, 'poke': 1.8},
    'sona': {'peel': 3.0, 'magic': 1.5, 'scaling': 2.2},
    'soraka': {'peel': 3.4, 'magic': 0.8, 'engage': 0.2},
    'swain': {'magic': 3.0, 'frontline': 1.9, 'cc': 2.0},
    'sylas': {'magic': 2.8, 'engage': 2.0, 'dive': 2.4},
    'syndra': {'magic': 3.3, 'poke': 2.1, 'pick': 2.1, 'scaling': 2.4},
    'tahm kench': {'frontline': 2.7, 'peel': 3.0, 'cc': 1.7, 'magic': 1.4},
    'taliyah': {'magic': 3.0, 'pick': 2.0, 'cc': 2.0, 'poke': 2.1},
    'taric': {'peel': 3.2, 'frontline': 2.2, 'cc': 1.8},
    'thresh': {'pick': 2.8, 'peel': 2.6, 'engage': 2.2, 'cc': 2.4},
    'tristana': {'physical': 3.0, 'early': 2.1, 'scaling': 2.6},
    'varus': {'physical': 2.8, 'magic': 0.7, 'poke': 2.9, 'cc': 1.4},
    'veigar': {'magic': 3.3, 'cc': 2.0, 'scaling': 3.0},
    'velkoz': {'magic': 3.4, 'poke': 3.0, 'frontline': 0.0},
    'vex': {'magic': 3.0, 'pick': 2.1, 'cc': 1.8},
    'vi': {'physical': 2.7, 'engage': 2.9, 'dive': 2.4, 'cc': 1.7},
    'viktor': {'magic': 3.4, 'poke': 2.6, 'scaling': 2.9},
    'volibear': {'frontline': 2.5, 'engage': 2.4, 'physical': 2.5},
    'wukong': {'physical': 2.8, 'engage': 2.5, 'dive': 2.4, 'cc': 1.6},
    'xayah': {'physical': 3.0, 'peel': 1.5, 'scaling': 2.8},
    'xerath': {'magic': 3.4, 'poke': 3.2, 'pick': 1.7},
    'yasuo': {'physical': 3.0, 'dive': 2.9, 'scaling': 2.4},
    'yone': {'physical': 3.0, 'dive': 2.8, 'scaling': 2.4},
    'yuumi': {'peel': 3.2, 'engage': 0.0, 'magic': 0.8},
    'zac': {'frontline': 3.1, 'engage': 3.2, 'cc': 2.7},
    'zed': {'physical': 3.2, 'dive': 3.2, 'pick': 2.2},
    'zeri': {'physical': 2.8, 'scaling': 3.1, 'dive': 1.4},
    'ziggs': {'magic': 3.3, 'poke': 3.0, 'waveclear': 2.8},
    'zilean': {'peel': 2.9, 'pick': 1.7, 'scaling': 1.8},
    'zyra': {'magic': 3.1, 'poke': 2.6, 'cc': 2.0},
}

ALLY_PAIR_BONUSES = {
    ('yasuo', 'malphite'): 3.5,
    ('yasuo', 'rell'): 2.5,
    ('yasuo', 'rakan'): 2.3,
    ('yasuo', 'gragas'): 2.2,
    ('yasuo', 'diana'): 2.2,
    ('samira', 'rell'): 2.7,
    ('samira', 'nautilus'): 2.6,
    ('samira', 'alistar'): 2.5,
    ('samira', 'rakan'): 2.4,
    ('kaisa', 'rell'): 2.4,
    ('kaisa', 'leona'): 2.3,
    ('kaisa', 'nautilus'): 2.3,
    ('xayah', 'rakan'): 3.0,
    ('lucian', 'nami'): 3.0,
    ('lucian', 'milio'): 2.4,
    ('kogmaw', 'lulu'): 3.3,
    ('kogmaw', 'milio'): 3.1,
    ('kogmaw', 'ivern'): 1.7,
    ('jinx', 'thresh'): 2.1,
    ('jinx', 'lulu'): 2.0,
    ('jinx', 'milio'): 2.1,
    ('zeri', 'lulu'): 2.4,
    ('zeri', 'yuumi'): 2.0,
    ('zeri', 'renata'): 1.7,
    ('draven', 'blitzcrank'): 2.7,
    ('draven', 'nautilus'): 2.3,
    ('orianna', 'jarvaniv'): 3.1,
    ('orianna', 'malphite'): 2.6,
    ('orianna', 'nocturne'): 2.0,
    ('miss fortune', 'amumu'): 2.6,
    ('miss fortune', 'leona'): 1.8,
    ('miss fortune', 'rell'): 2.0,
    ('brand', 'amumu'): 2.2,
    ('brand', 'maokai'): 1.8,
    ('azir', 'maokai'): 1.7,
    ('caitlyn', 'lux'): 2.7,
    ('caitlyn', 'morgana'): 2.2,
    ('jhin', 'xerath'): 2.4,
    ('jhin', 'karma'): 1.8,
}

ROLE_HINTS = {
    'top': {'frontline': 1.0, 'engage': 0.4},
    'jungle': {'engage': 0.7, 'early': 0.5},
    'mid': {'magic': 0.8, 'cc': 0.3},
    'adc': {'physical': 1.0, 'scaling': 0.6},
    'support': {'peel': 0.8, 'cc': 0.6, 'engage': 0.4},
}

IDEAL_TEAM_TARGETS = {
    'engage': 7.0,
    'peel': 5.0,
    'magic': 6.0,
    'physical': 6.0,
    'frontline': 6.0,
    'cc': 7.0,
    'poke': 4.0,
    'dive': 4.0,
    'scaling': 6.0,
    'early': 4.0,
}


def infer_roles(champion_name: str, tags: Iterable[str]) -> List[str]:
    name_key = slugify(champion_name.replace("'", ''))
    for raw_name, roles in ROLE_OVERRIDES.items():
        if slugify(raw_name.replace("'", '')) == name_key:
            return [role if role != 'bot' else 'adc' for role in roles]

    tags = list(tags)
    roles: List[str] = []
    if 'Marksman' in tags:
        roles.append('adc')
    if 'Support' in tags:
        roles.append('support')
    if 'Mage' in tags or 'Assassin' in tags:
        roles.append('mid')
    if 'Fighter' in tags or 'Tank' in tags:
        roles.append('top')
    if 'Assassin' in tags or 'Tank' in tags or 'Fighter' in tags:
        roles.append('jungle')

    seen = set()
    ordered = []
    for role in roles:
        if role not in seen:
            seen.add(role)
            ordered.append(role)
    return ordered or ['mid']


def build_profile(champion_name: str, tags: Iterable[str]) -> Dict[str, float]:
    profile = defaultdict(float)
    tags = list(tags)
    for tag in tags:
        for key, value in TAG_BASE.get(tag, {}).items():
            profile[key] += value

    if len(tags) > 1:
        for key in list(profile.keys()):
            profile[key] = round(profile[key] / len(tags), 2)

    override = None
    champion_key = slugify(champion_name)
    for raw_name, values in CHAMPION_OVERRIDES.items():
        if slugify(raw_name) == champion_key:
            override = values
            break

    if override:
        for key, value in override.items():
            profile[key] = value

    result = {key: round(clamp(profile.get(key, 0.0), 0.0, 4.0), 2) for key in PROFILE_KEYS}

    if result['magic'] == 0.0 and result['physical'] == 0.0:
        if 'Mage' in tags or 'Support' in tags:
            result['magic'] = 2.0
        else:
            result['physical'] = 2.0

    return result


def team_totals(champions: Iterable[dict]) -> Dict[str, float]:
    totals = {key: 0.0 for key in PROFILE_KEYS}
    for champion in champions:
        for key in PROFILE_KEYS:
            totals[key] += champion['profile'].get(key, 0.0)
    return {key: round(value, 2) for key, value in totals.items()}


def missing_needs(team_profile: Dict[str, float]) -> Dict[str, float]:
    needs = {}
    for key, target in IDEAL_TEAM_TARGETS.items():
        needs[key] = round(max(0.0, target - team_profile.get(key, 0.0)), 2)
    return needs


def draft_warnings(team_profile: Dict[str, float]) -> List[str]:
    warnings = []
    magic = team_profile.get('magic', 0.0)
    physical = team_profile.get('physical', 0.0)
    if physical >= 8.0 and magic <= 3.0:
        warnings.append('Too AD-heavy')
    if magic >= 8.0 and physical <= 3.0:
        warnings.append('Too AP-heavy')
    if team_profile.get('frontline', 0.0) < 4.0:
        warnings.append('No real frontline')
    if team_profile.get('engage', 0.0) < 4.0:
        warnings.append('Low engage')
    if team_profile.get('peel', 0.0) < 3.0:
        warnings.append('Low peel')
    if team_profile.get('cc', 0.0) < 4.0:
        warnings.append('Low CC')
    return warnings


def profile_summary(team_profile: Dict[str, float]) -> str:
    strengths = sorted(team_profile.items(), key=lambda item: item[1], reverse=True)[:3]
    weak = sorted(missing_needs(team_profile).items(), key=lambda item: item[1], reverse=True)[:3]
    strong_text = ', '.join(f'{name}:{value:.1f}' for name, value in strengths)
    weak_text = ', '.join(f'{name}:{value:.1f}' for name, value in weak if value > 0)
    return f'Strengths -> {strong_text}\nMissing -> {weak_text or "nothing major"}'


def ally_pair_bonus(candidate_name: str, ally_names: Iterable[str]) -> float:
    total = 0.0
    c_key = slugify(candidate_name)
    for ally in ally_names:
        a_key = slugify(ally)
        total += ALLY_PAIR_BONUSES.get((c_key, a_key), 0.0)
        total += ALLY_PAIR_BONUSES.get((a_key, c_key), 0.0)
    return round(total, 2)