"""Launcher: ``python -m wizard`` starts the local server and opens the browser.

``python -m wizard pack`` / ``python -m wizard unpack FILE`` make and apply setup packages.
"""
from __future__ import annotations

import os
import secrets
import socket
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from typing import List, Optional

DEFAULT_PORT = 8765


def pick_port(preferred: int = DEFAULT_PORT) -> int:
    """Return ``preferred`` if free on 127.0.0.1, else an OS-assigned free port."""
    for port in (preferred, 0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", port))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("could not find a free port on 127.0.0.1")


def is_wsl(proc_version: str) -> bool:
    return "microsoft" in proc_version.lower()


def browser_command(url: str, wsl: bool) -> Optional[List[str]]:
    if wsl:
        return ["cmd.exe", "/c", "start", "", url]
    return None


def _open_browser(url: str, wsl: bool) -> None:
    cmd = browser_command(url, wsl)
    try:
        if cmd:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            webbrowser.open(url)
    except Exception:
        pass  # the URL is printed anyway


def main() -> None:
    import sys

    if len(sys.argv) > 1 and sys.argv[1] in ("pack", "unpack"):
        from wizard.export.commands import main as package_main  # standard library only, no server

        sys.exit(package_main(sys.argv[1:]))

    import uvicorn

    from wizard.paths import WizardPaths
    from wizard.server.app import create_app

    try:
        wsl = is_wsl(Path("/proc/version").read_text())
    except OSError:
        wsl = False

    token = secrets.token_urlsafe(24)
    port = pick_port()
    repo_root = Path(__file__).resolve().parents[1]
    app = create_app(
        token=token, port=port, paths=WizardPaths.default(),
        home=Path.home(), env=os.environ, repo_root=repo_root,
    )
    url = f"http://127.0.0.1:{port}/?token={token}"
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )

    def opener() -> None:
        while not server.started and not server.should_exit:
            time.sleep(0.05)
        if server.started:
            _open_browser(url, wsl)

    threading.Thread(target=opener, daemon=True).start()
    print(f"Open: {url}", flush=True)
    print("Press Ctrl-C to stop.", flush=True)
    try:
        server.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
