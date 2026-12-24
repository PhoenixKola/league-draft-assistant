"""Starts League Draft Assistant in a desktop window, or in the browser with --browser."""

from __future__ import annotations

import ctypes
import html
import os
import socket
import sys
import threading
import time
import webbrowser

from src.config import DATA_DIR, env_int

TITLE = 'League Draft Assistant'
BACKGROUND = '#0b0c0f'
SPLASH = """<!doctype html><style>
body{margin:0;height:100vh;display:grid;place-content:center;justify-items:center;gap:18px;background:#0b0c0f;color:#aaa89f;font:15px 'Segoe UI',sans-serif}
svg{width:64px;animation:b 1.4s ease-in-out infinite}@keyframes b{50%%{opacity:.35}}@media(prefers-reduced-motion:reduce){svg{animation:none}}
</style><svg viewBox="0 0 40 40"><path d="M2 2h16v24L2 38z" fill="#4f8dff"/><path d="M38 2H22v24l16 12z" fill="#ff5263"/></svg><div>%s</div>"""


def free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if sys.platform == 'win32':
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(('127.0.0.1', port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError('No free port available.')


def serve(port: int):
    import uvicorn

    from src.api import create_app
    server = uvicorn.Server(uvicorn.Config(create_app(), host='127.0.0.1', port=port, log_level='warning', log_config=None))
    thread = threading.Thread(target=server.run, daemon=True, name='server')
    thread.start()
    deadline = time.time() + 20
    while not server.started and thread.is_alive() and time.time() < deadline:
        time.sleep(0.03)
    if not server.started:
        raise RuntimeError('The local server did not start.')
    return server, thread


def dark_title_bar() -> None:
    """Match the Windows title bar to the app."""
    if sys.platform != 'win32':
        return
    hwnd = ctypes.windll.user32.FindWindowW(None, TITLE)
    for attribute, value in ((20, 1), (35, 0x000F0C0B)):
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(ctypes.c_int(value)), 4)


def run_browser() -> None:
    port = free_port(env_int('LDA_PORT', 8765))
    server, thread = serve(port)
    url = f'http://127.0.0.1:{port}'
    print(f'{TITLE} is running at {url}  (Ctrl+C to stop)', flush=True)
    if '--no-open' not in sys.argv:
        webbrowser.open(url)
    try:
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        pass
    server.should_exit = True
    thread.join(5)


def run_window() -> None:
    """The window opens at once and shows the logo while the engine loads."""
    import webview

    running = []

    def load():
        dark_title_bar()
        try:
            port = free_port(env_int('LDA_PORT', 8765))
            running.append(serve(port))
            window.load_url(f'http://127.0.0.1:{port}')
        except Exception as exc:  # the window has no console, so any failure must be shown here
            window.load_html(SPLASH % f'The app could not start: {html.escape(str(exc))}')
            raise

    window = webview.create_window(TITLE, html=SPLASH % 'Starting', width=1600, height=1000, min_size=(1100, 680),
                                   background_color=BACKGROUND, maximized=True)
    webview.start(load, private_mode=False, storage_path=str(DATA_DIR / 'webview'))
    for server, thread in running:
        server.should_exit = server.force_exit = True
        thread.join(1)
    os._exit(0)  # background downloads would otherwise keep the closed app alive; every save is already on disk


def main() -> None:
    if '--browser' in sys.argv or '--no-open' in sys.argv or os.getenv('LDA_NATIVE', 'true').strip().lower() == 'false':
        run_browser()
    else:
        run_window()


if __name__ == '__main__':
    main()
