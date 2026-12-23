"""Shared fixtures for the test suite.

Tests never touch the real data/ directory or the user's SQLite file - every
test gets an isolated in-memory-equivalent Database via tmp_path.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from src.db import Database
from src.knowledge import build_profile, infer_roles

# A small, deterministic roster covering top/jungle/mid/adc/support so the
# recommender and archetype analyzer have real role coverage to work with.
_ROSTER = [
    ('Ornn', ['Tank']),
    ('Camille', ['Fighter']),
    ('Vi', ['Fighter']),
    ('Jarvan IV', ['Tank', 'Fighter']),
    ('Ahri', ['Mage', 'Assassin']),
    ('Syndra', ['Mage']),
    ('Orianna', ['Mage']),
    ('Zed', ['Assassin']),
    ('Jhin', ['Marksman']),
    ('Kaisa', ['Marksman']),
    ('Ezreal', ['Marksman', 'Mage']),
    ('Nautilus', ['Tank', 'Support']),
    ('Rakan', ['Support']),
    ('Lulu', ['Support', 'Mage']),
    ('Thresh', ['Support']),
    ('Malphite', ['Tank', 'Fighter']),
    ('Yasuo', ['Fighter', 'Assassin']),
    ('Leona', ['Support', 'Tank']),
    ('Caitlyn', ['Marksman']),
    ('Lux', ['Mage', 'Support']),
    ('Darius', ['Fighter']),
    ('Lee Sin', ['Fighter', 'Assassin']),
    ('Sett', ['Fighter', 'Tank']),
    ('Karthus', ['Mage']),
]


def make_champions():
    champions = []
    for name, tags in _ROSTER:
        champions.append({
            'id': name.replace(' ', '').replace("'", ''),
            'name': name,
            'tags': tags,
            'roles': infer_roles(name, tags),
            'profile': build_profile(name, tags),
        })
    return champions


@pytest.fixture()
def champions():
    return make_champions()


@pytest.fixture()
def db(tmp_path):
    return Database(path=tmp_path / 'test.db')
