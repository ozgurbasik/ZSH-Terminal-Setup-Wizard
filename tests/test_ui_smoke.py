"""Loads the real UI in headless Chrome and checks the rendered DOM."""
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from wizard.paths import WizardPaths
from wizard.server.app import create_app

REPO = Path(__file__).resolve().parent.parent
MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _chrome():
    if Path(MAC).exists():
        return MAC
    for n in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(n)
        if p:
            return p
    return None


CHROME = _chrome()
pytestmark = pytest.mark.skipif(CHROME is None, reason="Chrome not found")
TOKEN = "smoketoken"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ui")
    zd = tmp / "zdot"
    zd.mkdir()
    shutil.copy(REPO / "tests/fixtures/zshrc/author_sanitized.zsh", zd / ".zshrc")
    with open(zd / ".zshrc", "a") as f:
        f.write('export PATH="$BUN_INSTALL/bin:$PATH"\n')
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(TOKEN, port, WizardPaths(tmp / "wiz"), tmp, {"ZDOTDIR": str(zd)}, REPO,
                     zsh_probe=lambda: None)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield port, tmp
    srv.should_exit = True
    t.join(5)


def dom(server, tmp_path, screen=""):
    port, _ = server
    url = f"http://127.0.0.1:{port}/?token={TOKEN}" + (f"#{screen}" if screen else "")
    args = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp_path}",
            "--virtual-time-budget=5000", "--dump-dom", url]
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        # Headless Chrome's --dump-dom now and then hangs on a busy machine; one retry.
        r = subprocess.run(args, capture_output=True, text=True, timeout=90)
    return r.stdout


def test_path_screen_renders(server, tmp_path):
    out = dom(server, tmp_path, "path")
    assert "Graph Engine" in out
    assert "missing folder" in out
    assert "uses a variable — can't check" in out
    order = out.split("Resulting order", 1)[1]
    assert "path:" not in order
    assert "/.local/bin" in order


def test_aliases_screen(server, tmp_path):
    assert "nano" in dom(server, tmp_path, "aliases")


def test_env_screen(server, tmp_path):
    assert "Environment variables" in dom(server, tmp_path, "env")


def test_other_screen(server, tmp_path):
    assert "conda" in dom(server, tmp_path, "other")


def test_backups_screen(server, tmp_path):
    assert "Backups" in dom(server, tmp_path, "backups")


def test_other_screen_line_numbers_are_one_based(server, tmp_path):
    out = dom(server, tmp_path, "other")
    assert "Lines 3–3" in out  # the chafa line is line 3 of the file (index 2)
    assert "Lines 2–2" not in out


def test_unknown_hash_falls_back_to_setup_screen(server, tmp_path):
    out = dom(server, tmp_path, "no-such-screen")
    assert "Select all missing" in out


def test_export_screen_renders(server, tmp_path):
    out = dom(server, tmp_path, "export")
    assert "Download setup.sh" in out and "On the other machine" in out and "Aliases" in out


def test_package_screen_renders(server, tmp_path):
    out = dom(server, tmp_path, "package")
    assert "Download package (.zwpkg)" in out and "Drop a .zwpkg file here" in out and "./unpack.sh" in out


def test_claude_screen_renders(server, tmp_path):
    out = dom(server, tmp_path, "claude")
    assert "How do you connect to Claude?" in out and "Microsoft Foundry" in out and "Amazon Bedrock" in out
    assert "Common settings" in out and "settings.json" in out


def test_setup_checklist_renders(server, tmp_path):
    out = dom(server, tmp_path, "setup")
    assert "Get started" in out and "Prompt &amp; looks" in out and "Handy tools" in out
    assert "oh-my-zsh" in out and "zsh-autosuggestions" in out and "Claude Code" in out
    assert 'type="checkbox"' in out


def test_plugins_marketplace_renders(server, tmp_path):
    out = dom(server, tmp_path, "plugins")
    assert "Essentials" in out and "Community" in out and "My plugins" in out
    assert "zsh-autosuggestions" in out and "★ 36k" in out
    assert 'role="switch"' in out
    assert "oh-my-zsh wasn't found" in out  # the smoke home has no oh-my-zsh


def test_theme_editor_renders(server, tmp_path):
    out = dom(server, tmp_path, "theme")
    assert "clean-detailed.omp.json" in out  # the fixture's oh-my-posh theme (line commented out)
    assert "Live preview" in out and "Theme-wide" in out and "Add segment" in out
    assert "Sunset powerline" in out and "Rounded pills" in out  # bundled gallery
    assert 'class="tseg' in out  # the quick preview drew segments
    assert "Short old prompts" in out


def test_art_screen_renders_library_and_detected_line(server, tmp_path):
    out = dom(server, tmp_path, "art")
    assert "Drop files here" in out and "Search Giphy" in out
    assert "/art/gifs" in out
    assert "chafa --duration=3" in out
    assert "Show startup art" in out


def test_sidebar_has_sections_and_appearance_switch(server, tmp_path):
    out = dom(server, tmp_path, "path")
    assert "Look &amp; feel" in out and "Shell config" in out
    assert 'class="appearance"' in out
    assert 'data-theme="' in out
