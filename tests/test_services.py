from src.services import DEFAULT_POOL, ChampionPoolService, SettingsService


def test_settings_defaults(db):
    settings = SettingsService(db)
    assert settings.get('ui_mode') == 'simple'
    settings.set('ui_mode', 'advanced')
    assert settings.get('ui_mode') == 'advanced'


def test_pool_seeds_default_once(db):
    settings = SettingsService(db)
    pool = ChampionPoolService(db, settings)
    assert pool.all() == DEFAULT_POOL
    # A second service instance must not re-seed on top of user edits.
    pool.remove('mid', 'Ahri')
    pool2 = ChampionPoolService(db, settings)
    assert 'Ahri' not in pool2.all()['mid']


def test_pool_reset_restores_default(db):
    settings = SettingsService(db)
    pool = ChampionPoolService(db, settings)
    pool.clear()
    assert pool.all()['mid'] == []
    pool.reset()
    assert pool.all() == DEFAULT_POOL


def test_pool_role_keys_are_slugified(db):
    settings = SettingsService(db)
    pool = ChampionPoolService(db, settings)
    keys = pool.role_keys('adc')
    assert 'kaisa' in keys  # "Kai'Sa" slugified


def test_pool_import_merge_vs_replace(db):
    settings = SettingsService(db)
    pool = ChampionPoolService(db, settings)
    pool.import_pool({'mid': ['Zed']}, replace=False)
    assert 'Zed' in pool.all()['mid']
    assert 'Ahri' in pool.all()['mid']  # merge keeps existing

    pool.import_pool({'mid': ['Zed']}, replace=True)
    assert pool.all()['mid'] == ['Zed']
