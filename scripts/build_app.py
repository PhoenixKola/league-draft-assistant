"""Builds dist/League Draft Assistant: interface, bundled art for offline use, and the Windows app."""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.champions import Catalog
from src.config import BUNDLED_IMAGES, IMAGE_DIR
from src.images import ImageCache

NAME = 'League Draft Assistant'


def bundle_images() -> int:
    if IMAGE_DIR.is_dir():
        shutil.copytree(IMAGE_DIR, BUNDLED_IMAGES, dirs_exist_ok=True, ignore=shutil.ignore_patterns('*.part'))
    catalog = Catalog()
    cache = ImageCache(catalog, BUNDLED_IMAGES, BUNDLED_IMAGES)
    cache.prefetch(('icon', 'loading', 'splash'))
    for champ in catalog.by_key.values():
        for spell in champ['spells']:
            cache.ability(spell['slot'], spell['icon'])
    return sum(1 for p in BUNDLED_IMAGES.rglob('*') if p.is_file())


def main() -> None:
    npm = shutil.which('npm')
    if not npm:
        raise SystemExit('Node.js is needed to build the interface.')
    subprocess.run([npm, 'run', 'build'], cwd=ROOT / 'web', check=True)
    print(f'{bundle_images()} images bundled')
    data = [('data/seeds', 'data/seeds'), ('data/images', 'data/images'), ('web/dist', 'web/dist')]
    subprocess.run([
        sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--name', NAME, '--icon', str(ROOT / 'scripts' / 'icon.ico'),
        '--specpath', str(ROOT / 'build'), '--distpath', str(ROOT / 'dist'), '--workpath', str(ROOT / 'build'),
        *[x for a, b in data for x in ('--add-data', f'{ROOT / a};{b}')],
        '--exclude-module', 'nicegui', '--exclude-module', 'tkinter', '--exclude-module', 'pytest', str(ROOT / 'app.py'),
    ], cwd=ROOT, check=True)
    shutil.copy(ROOT / 'scripts' / 'install.ps1', ROOT / 'dist' / 'install.ps1')
    print(f"Ready: {ROOT / 'dist' / NAME}")


if __name__ == '__main__':
    main()
