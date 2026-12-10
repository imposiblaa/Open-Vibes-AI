"""``openvibes app``: the UI in its own desktop window, fully local.

The engine's server runs inside this process on 127.0.0.1 (a free port, never
exposed), and pywebview shows it in a native window: Edge WebView2 on Windows,
Qt WebEngine or GTK WebKit on Linux. Microphone input is read by Python through
PortAudio, so it works the same in every window toolkit. If no web-view toolkit
is installed, it opens your default browser instead."""

from __future__ import annotations

import socket
import threading
import time
import urllib.request


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(project_path: str, port: int, workers: int):
    import uvicorn

    from .server.app import create_app

    server = uvicorn.Server(uvicorn.Config(create_app(project_path, workers=workers), host="127.0.0.1",
                                           port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            urllib.request.urlopen(url + "/healthz", timeout=0.5)
            break
        except Exception:
            time.sleep(0.05)
    return server, t, url


def run(project_path: str, workers: int = 2, browser: bool = False, port: int | None = None,
        width: int = 1440, height: int = 920):
    server, thread, url = _serve(project_path, port or _free_port(), workers)
    print(f"Open Vibes running at {url}")
    if not browser:
        try:
            import webview  # pywebview
        except ImportError:
            print("no desktop web view installed (pip install 'openvibes[app]'): opening your browser instead")
            browser = True
    try:
        if browser:
            import webbrowser
            webbrowser.open(url)
            print("Ctrl-C to quit")
            while thread.is_alive():
                time.sleep(0.5)
        else:
            webview.create_window("Open Vibes", url, width=width, height=height, min_size=(1000, 700))
            webview.start()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(timeout=3)
