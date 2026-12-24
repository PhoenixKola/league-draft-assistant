"""Paths and environment configuration. User preferences live in SQLite, not here."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

FROZEN = bool(getattr(sys, 'frozen', False))
RESOURCE_DIR = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
if os.getenv('LDA_DATA_DIR'):
    DATA_DIR = Path(os.environ['LDA_DATA_DIR'])
elif FROZEN:
    DATA_DIR = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'League Draft Assistant'
else:
    DATA_DIR = RESOURCE_DIR / 'data'
ENV_FILE = (DATA_DIR if FROZEN else RESOURCE_DIR) / '.env'
load_dotenv(ENV_FILE)

SEED_FILE = RESOURCE_DIR / 'data' / 'seeds' / 'champions.json'
BUNDLED_MATCHES = RESOURCE_DIR / 'data' / 'bundle' / 'matches.db'
BUNDLED_IMAGES = RESOURCE_DIR / 'data' / 'images'
WEB_DIR = RESOURCE_DIR / 'web' / 'dist'
CACHE_DIR = DATA_DIR / 'cache'
IMAGE_DIR = CACHE_DIR / 'images'
DB_FILE = DATA_DIR / 'league_draft_assistant.db'
STATS_FILE = DATA_DIR / 'match_stats.db'
HISTORY_FILE = DATA_DIR / 'history.json'

ROLES = ['top', 'jungle', 'mid', 'adc', 'support']


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, ''))
    except ValueError:
        return default


RIOT_API_KEY = os.getenv('RIOT_API_KEY', '').strip()
RIOT_REGION = os.getenv('RIOT_REGION', 'euw1').strip().lower()
DD_BASE = os.getenv('DD_URL', 'https://ddragon.leagueoflegends.com').rstrip('/')
OLLAMA_URL = os.getenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/')
OLLAMA_MODEL = os.getenv('OLLAMA_MODEL', 'llama3.1:8b')
