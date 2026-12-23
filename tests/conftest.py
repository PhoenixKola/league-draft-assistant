"""Every test gets its own database and never touches the user's data folder or the internet."""

import os
import random
import sys
import tempfile
from pathlib import Path

os.environ['LDA_DATA_DIR'] = tempfile.mkdtemp(prefix='lda-tests-')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
import requests

from src.champions import Catalog
from src.config import ROLES
from src.engine import Engine
from src.stats import Match, Model


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    real = requests.Session.request

    def guarded(self, method, url, **kw):
        if '//127.0.0.1' in url:
            return real(self, method, url, **kw)
        raise requests.ConnectionError('offline')
    monkeypatch.setattr(requests.Session, 'request', guarded)


@pytest.fixture
def catalog(tmp_path):
    return Catalog(cache_dir=tmp_path / 'cache')


@pytest.fixture
def key(catalog):
    return catalog.resolve


def make_matches(catalog, count=4000, seed=1, edge=None):
    """Random drafts. `edge(blue, red)` returns blue's win probability."""
    rng = random.Random(seed)
    by_role = [[k for k, c in sorted(catalog.by_key.items()) if role in c['roleShares']][:12] for role in ROLES]
    out = []
    for i in range(count):
        used, teams = set(), ([], [])
        for r in range(5):
            for t in teams:
                k = rng.choice([x for x in by_role[r] if x not in used])
                used.add(k)
                t.append(k)
        p = edge(*teams) if edge else 0.5
        out.append(Match(f'M{seed}_{i}', '16.24', 'europe', 'MASTER+', tuple(teams[0]), tuple(teams[1]), (), rng.random() < p, 0, 28))
    return out


@pytest.fixture
def trained(catalog):
    """Engine with data where mid A beats mid B, and top S simply wins a lot."""
    mids = [k for k, c in sorted(catalog.by_key.items()) if 'mid' in c['roleShares']][:12]
    tops = [k for k, c in sorted(catalog.by_key.items()) if 'top' in c['roleShares']][:12]
    a, b, s = mids[0], mids[1], tops[5]

    def edge(blue, red):
        p = 0.5
        p += 0.3 if (blue[2], red[2]) == (a, b) else -0.3 if (red[2], blue[2]) == (a, b) else 0
        return p + (0.1 if s == blue[0] else -0.1 if s == red[0] else 0)
    model = Model(patches=('16.24',))
    matches = make_matches(catalog, 12000, edge=edge)
    for m in matches:
        model.add(m)
    engine = Engine(catalog)
    engine.set_model(model)
    engine.planted = (a, b, s)
    engine.matches = matches
    return engine
