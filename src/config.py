"""Central configuration for League Draft Assistant.

All runtime configuration is read from environment variables (optionally loaded
from a local .env file). Nothing here contains secrets - the only sensitive
value is RIOT_API_KEY, which stays empty unless the user provides one.
"""

from pathlib import Path
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
CACHE_DIR = DATA_DIR / 'cache'
MATCHUP_DIR = DATA_DIR / 'matchups'
SEED_DIR = DATA_DIR / 'seeds'

for _dir in (DATA_DIR, CACHE_DIR, MATCHUP_DIR, SEED_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

DB_FILE = DATA_DIR / 'league_draft_assistant.db'
HISTORY_FILE = DATA_DIR / 'history.json'  # legacy, migrated into SQLite on first run


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------- #
# Riot / Data Dragon
# --------------------------------------------------------------------------- #
DEFAULT_LOCALE = 'en_US'
DEFAULT_REGION = os.getenv('RIOT_REGION', 'euw1')
RIOT_API_KEY = os.getenv('RIOT_API_KEY', '').strip()
TARGET_PATCH = os.getenv('TARGET_PATCH', '16.21').strip()

DD_BASE_URL = os.getenv('DD_URL', 'https://ddragon.leagueoflegends.com').rstrip('/')
DDRAGON_VERSIONS_URL = f'{DD_BASE_URL}/api/versions.json'
DDRAGON_CHAMPION_LIST_URL = f'{DD_BASE_URL}/cdn/{{version}}/data/{{locale}}/champion.json'
DDRAGON_CHAMPION_ICON_URL = f'{DD_BASE_URL}/cdn/{{version}}/img/champion/{{champion_id}}.png'
DDRAGON_SPLASH_URL = f'{DD_BASE_URL}/cdn/img/champion/splash/{{champion_id}}_0.jpg'

# Routing for Riot Account-V1 / Match-V5 (regional clusters).
RIOT_PLATFORM_TO_REGION = {
    'euw1': 'europe', 'eun1': 'europe', 'tr1': 'europe', 'ru': 'europe',
    'na1': 'americas', 'br1': 'americas', 'la1': 'americas', 'la2': 'americas',
    'kr': 'asia', 'jp1': 'asia',
    'oc1': 'sea', 'ph2': 'sea', 'sg2': 'sea', 'th2': 'sea', 'tw2': 'sea', 'vn2': 'sea',
}


def riot_regional_route(platform: str) -> str:
    return RIOT_PLATFORM_TO_REGION.get((platform or '').lower(), 'europe')


# --------------------------------------------------------------------------- #
# Ollama (optional local AI coach)
# --------------------------------------------------------------------------- #
OLLAMA_ENABLED = _env_bool('OLLAMA_ENABLED', True)
OLLAMA_BASE_URL = os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434')
OLLAMA_MODEL = os.getenv('OLLAMA_MODEL', 'llama3.1')
OLLAMA_TIMEOUT_SECONDS = _env_int('OLLAMA_TIMEOUT_SECONDS', 25)
OLLAMA_TEMPERATURE = _env_float('OLLAMA_TEMPERATURE', 0.35)
OLLAMA_KEEP_ALIVE = os.getenv('OLLAMA_KEEP_ALIVE', '-1')
OLLAMA_NUM_GPU = _env_int('OLLAMA_NUM_GPU', 999)
OLLAMA_MAIN_GPU = _env_int('OLLAMA_MAIN_GPU', 0)
OLLAMA_REQUIRE_GPU = _env_bool('OLLAMA_REQUIRE_GPU', True)
OLLAMA_MIN_GPU_PERCENT = _env_int('OLLAMA_MIN_GPU_PERCENT', 95)

# Model presets (Phase 14). Users still confirm any switch in Settings.
OLLAMA_MODEL_PRESETS = {
    'fast': {'label': 'Fast', 'model': 'llama3.2:3b', 'hint': 'Smallest, quickest responses'},
    'balanced': {'label': 'Balanced', 'model': 'qwen2.5:7b-instruct-q4_K_M', 'hint': 'Good speed/quality tradeoff'},
    'quality': {'label': 'Quality', 'model': 'llama3.1:8b-instruct-q4_K_M', 'hint': 'Best reasoning, slower'},
}

# Coach personalities (Phase 11). These ONLY change explanation tone, never the
# underlying engine output, scores, or labels.
COACH_PERSONALITIES = {
    'pro': {
        'label': 'Pro Coach',
        'style': (
            'Speak like a professional analyst. Focus on draft identity, lane pressure, '
            'engage windows, scaling timers, and teamfight execution. Confident and precise.'
        ),
    },
    'soloq': {
        'label': 'Solo Queue Coach',
        'style': (
            'Speak like a high-elo solo queue coach. Focus on ease of execution, carry '
            'potential, punishability, and snowball risk. Practical and direct.'
        ),
    },
    'clash': {
        'label': 'Clash / Tournament Coach',
        'style': (
            'Speak like a Clash/tournament coach preparing a 5-stack. Focus on coordinated '
            'win conditions, comp identity, and shotcalling priorities.'
        ),
    },
    'beginner': {
        'label': 'Beginner Friendly',
        'style': (
            'Explain simply and avoid jargon. Clearly explain why the champion works and '
            'what the player should focus on. Encouraging and easy to follow.'
        ),
    },
    'highelo': {
        'label': 'High Elo Analyst',
        'style': (
            'Speak like a Challenger-level analyst. Be dense and technical: tempo, wave '
            'states, cooldown windows, and macro tradeoffs.'
        ),
    },
    'creator': {
        'label': 'Content Creator Mode',
        'style': (
            'Be entertaining and energetic like a content creator, but stay accurate. '
            'Never invent stats or counters for the sake of entertainment.'
        ),
    },
}
DEFAULT_COACH_PERSONALITY = 'pro'


# --------------------------------------------------------------------------- #
# Matchup evidence thresholds (Phase 7)
# --------------------------------------------------------------------------- #
MIN_MATCHUP_GAMES = _env_int('MIN_MATCHUP_SAMPLE_SIZE', 500)
COUNTER_WIN_RATE_DELTA = 4.0      # Confirmed Counter requires >= this delta
STRONG_ANSWER_DELTA = 2.0         # Strong Draft Answer
GOOD_INTO_WIN_RATE_DELTA = 1.5    # Possible Answer
CONFIRMED_COUNTER_MIN_GAMES = 5000
STRONG_ANSWER_MIN_GAMES = 1000


# --------------------------------------------------------------------------- #
# Recommender tuning
# --------------------------------------------------------------------------- #
COMFORT_WEIGHT_DEFAULT = _env_float('COMFORT_WEIGHT', 0.5)  # 0..1, scales comfort bonus
COMFORT_MAX_BONUS = 8.0  # max score points comfort can add (kept modest by design)

ROLES = ['top', 'jungle', 'mid', 'adc', 'support']
