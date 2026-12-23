"""Starts League Draft Assistant in a desktop window, or in the browser with --browser."""

from __future__ import annotations

import ctypes
import os
import socket
import sys
import threading
import time
import webbrowser

import uvicorn

from src.api import create_app
from src.config import DATA_DIR, env_int

TITLE = 'League Draft Assistant'
BACKGROUND = '#0b0c0f'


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


def serve(port: int) -> tuple[uvicorn.Server, threading.Thread]:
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


def main() -> None:
    browser = '--browser' in sys.argv or os.getenv('LDA_NATIVE', 'true').strip().lower() == 'false'
    port = free_port(env_int('LDA_PORT', 8765))
    server, thread = serve(port)
    url = f'http://127.0.0.1:{port}'
    if browser:
        print(f'{TITLE} is running at {url}  (Ctrl+C to stop)', flush=True)
        if '--no-open' not in sys.argv:
            webbrowser.open(url)
        try:
            while thread.is_alive():
                thread.join(0.5)
        except KeyboardInterrupt:
            pass
    else:
        import webview
        window = webview.create_window(TITLE, url, width=1600, height=1000, min_size=(1100, 680),
                                       background_color=BACKGROUND, maximized=True)
        window.events.shown += dark_title_bar
        webview.start(private_mode=False, storage_path=str(DATA_DIR / 'webview'))
    server.should_exit = True
    thread.join(5)


if __name__ == '__main__':
    main()
