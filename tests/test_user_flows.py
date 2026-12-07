"""User tests: a person clicking through the real UI in headless Chrome.

Each test starts the app on a fresh temporary home (never the real one), does
what a user would do (type, click, review, save) and then checks both what the
screen says and what ended up on disk. Programs are never really installed:
the Setup screen runs a fake installer that only records the commands.
"""

import io
import json
import socket
import threading
import time
import zipfile
from pathlib import Path

import pytest
import uvicorn

from tests.browser import Browser, find_chrome
from wizard.paths import WizardPaths
from wizard.server.app import create_app
from wizard.setup.platform import Platform

REPO = Path(__file__).resolve().parent.parent
CHROME = find_chrome()
pytestmark = pytest.mark.skipif(CHROME is None, reason="Chrome not found")
TOKEN = "usertoken"
START = 'export ZSH="$HOME/.oh-my-zsh"\nplugins=(git)\nsource $ZSH/oh-my-zsh.sh\nalias ll=\'ls -la\'\n'


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    b = Browser(CHROME, tmp_path_factory.mktemp("chrome"))
    yield b
    b.close()


class App:
    def __init__(self, home: Path, port: int, ran: list):
        self.home, self.port, self.ran = home, port, ran
        self.paths = WizardPaths(home / ".zsh-wizard")
        self.url = f"http://127.0.0.1:{port}/?token={TOKEN}"

    @property
    def zshrc(self) -> str:
        return (self.home / ".zshrc").read_text()


@pytest.fixture
def app(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".zshrc").write_text(START)
    ran = []

    def fake_exec(argv, env, stdin, on_line):
        ran.append(argv)
        if argv[:2] == ["sudo", "-n"]:
            return 0  # sudo works without a password here
        on_line(f"[fake] {argv[-1][:60]}")
        return 0

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    plat = Platform("mac", "macos", "macOS", "brew", True, ["/usr/bin", "/bin"])
    have = {"zsh", "git", "brew"}
    a = create_app(TOKEN, port, WizardPaths(home / ".zsh-wizard"), home,
                   {"HOME": str(home), "ZDOTDIR": str(home), "PATH": "/usr/bin:/bin"}, REPO,
                   zsh_probe=lambda: None, setup_exec=fake_exec, platform=plat, user_shell="/bin/zsh",
                   which=lambda n: f"/usr/bin/{n}" if n in have else None)
    srv = uvicorn.Server(uvicorn.Config(a, host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield App(home, port, ran)
    srv.should_exit = True
    t.join(5)


def go(browser, app, screen):
    browser.open(f"{app.url}#{screen}")
    browser.wait("document.querySelector('.screen-head h1, section h1')")


def review_and_save(browser):
    browser.click("button.primary", "Review & save")
    browser.wait("document.querySelector('.dialog .diff')")
    browser.click(".dialog button.primary", "Save")
    browser.wait("!document.querySelector('.dialog')")


# --- everyday editing -------------------------------------------------------------------------

def test_user_adds_an_alias_and_saves(browser, app):
    go(browser, app, "aliases")
    browser.type('input[aria-label="New alias name"]', "gs")
    browser.type('input[aria-label="New alias command"]', "git status")
    browser.click("button.primary", "Add")
    browser.wait_text("pending change")
    browser.click("button.primary", "Review & save")
    diff = browser.wait("document.querySelector('.dialog .diff') && document.querySelector('.dialog .diff').innerText")
    assert "+alias gs='git status'" in diff
    browser.click(".dialog button.primary", "Save")
    browser.wait("!document.querySelector('.dialog')")
    assert "alias gs='git status'" in app.zshrc and "alias ll='ls -la'" in app.zshrc
    assert list(app.paths.backups.glob("*")), "a backup is made before saving"


def test_user_adds_a_path_folder(browser, app):
    (app.home / "tools").mkdir()
    go(browser, app, "path")
    browser.type('input[aria-label="Folder to add"]', str(app.home / "tools"))
    browser.click("form button.primary, button.primary", "Add")
    browser.wait_text("pending change")
    review_and_save(browser)
    assert 'export PATH="$PATH:$HOME/tools"' in app.zshrc  # added at the end, home written as $HOME


def test_user_discards_pending_changes(browser, app):
    go(browser, app, "aliases")
    browser.type('input[aria-label="New alias name"]', "tmp")
    browser.type('input[aria-label="New alias command"]', "echo tmp")
    browser.click("button.primary", "Add")
    browser.wait_text("pending change")
    browser.click("button", "Discard")
    browser.wait("!document.body.innerText.includes('pending change')")
    assert app.zshrc == START


def test_user_restores_a_backup(browser, app):
    test_user_adds_an_alias_and_saves(browser, app)
    go(browser, app, "backups")
    browser.click("button", "Restore")
    browser.wait_text("Restore this backup?")
    browser.click(".actions button.primary", "Restore")
    browser.wait_text("Restored")
    assert app.zshrc == START


# --- setup and Claude ----------------------------------------------------------------------------

def test_user_installs_a_program_from_the_checklist(browser, app):
    go(browser, app, "setup")
    browser.wait("document.querySelector('.srows li')")
    browser.js("""[...document.querySelectorAll('.srows li')]
        .find(li => li.querySelector('.sname').textContent.trim().startsWith('fzf'))
        .querySelector('input[type=checkbox]').click()""")
    browser.wait_text("selected to install")
    browser.click("button.primary", "Review & install")
    plan = browser.wait("document.querySelector('.dialog') && document.querySelector('.dialog').innerText")
    assert "brew install fzf" in plan, "the exact command is shown before anything runs"
    browser.click(".dialog button.primary")
    browser.wait_text("Install finished", timeout=30)
    assert any("brew install fzf" in " ".join(a) for a in app.ran)


def test_user_connects_claude_with_an_api_key(browser, app):
    go(browser, app, "claude")
    browser.click('input[type=radio][value="api_key"]')
    browser.type("#cf-ANTHROPIC_API_KEY", "sk-ant-user-test-key")
    browser.click("button.primary", "Switch to")
    browser.wait_text("pending change")
    review_and_save(browser)
    assert "sk-ant-user-test-key" not in app.zshrc, "the key never goes into .zshrc"
    assert "sk-ant-user-test-key" in app.paths.secrets_file.read_text()
    assert oct(app.paths.secrets_file.stat().st_mode & 0o777) == "0o600"


# --- moving a setup --------------------------------------------------------------------------------

def make_package(**over):
    m = {"kind": "zsh-wizard-package", "format": 1, "created": "2026-12-07 10:00", "tools": [], "plugins": ["git", "docker"],
         "community_plugins": {}, "path": [], "aliases": {"gs": "git status"}, "env": {"EDITOR": "nano"},
         "secrets": ["MY_API_KEY"], "theme": {}, "startup_art": None, "claude_settings": {}, "my_plugins": [],
         "default_shell_zsh": False, "warnings": []}
    m.update(over)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps(m))
        z.writestr("files/themes/shared.omp.json", json.dumps({"blocks": []}))
        z.writestr("files/plugins/my/hello/hello.plugin.zsh", "alias hi='echo hi'\n")
    return buf.getvalue()


def test_user_imports_a_package(browser, app):
    go(browser, app, "package")
    browser.drop_file(".pkdrop", "friend.zwpkg", make_package())
    browser.wait_text("Changes to ~/.zshrc")
    page = browser.text("section.package")
    assert "plugins: add docker" in page and "aliases: set gs" in page
    assert "MY_API_KEY" in page and "hello" in page
    browser.type('.pksecret input[aria-label="MY_API_KEY"]', "typed-in-the-ui")
    browser.click("button.primary", "Apply")
    browser.wait("document.querySelector('.pkreport')")
    report = browser.text(".pkreport")
    assert "✓ .zshrc updated" in report and "✗" not in report
    z = app.zshrc
    assert "plugins=(git docker)" in z and "alias gs='git status'" in z and "alias ll='ls -la'" in z
    assert "typed-in-the-ui" not in z and "typed-in-the-ui" in app.paths.secrets_file.read_text()
    assert (app.paths.themes / "shared.omp.json").exists()
    assert not (app.paths.plugins_my / "hello").exists(), "own plugins only when the user ticks the box"


def test_user_opts_in_to_own_plugins_and_replace(browser, app):
    go(browser, app, "package")
    browser.drop_file(".pkdrop", "friend.zwpkg", make_package())
    browser.wait_text("Changes to ~/.zshrc")
    browser.click(".pkopt input[type=checkbox]")  # replace instead of merge
    browser.wait_text("aliases: remove ll")
    browser.click(".warnopt input[type=checkbox]")
    browser.wait_text("your own plugins: copy hello")
    browser.click("button.primary", "Apply")
    browser.wait("document.querySelector('.pkreport')")
    assert "alias ll=" not in app.zshrc
    assert (app.paths.plugins_my / "hello" / "hello.plugin.zsh").exists()


def test_user_drops_a_hostile_package(browser, app):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps({"kind": "zsh-wizard-package", "format": 1}))
        z.writestr("../../evil.sh", "rm -rf ~")
    go(browser, app, "package")
    browser.drop_file(".pkdrop", "evil.zwpkg", buf.getvalue())
    browser.wait("document.querySelector('.error')")
    assert "Unsafe path" in browser.text(".error")
    assert not browser.js("!!document.querySelector('.pkreport, .pkcard')")
    assert app.zshrc == START and not (app.home.parent / "evil.sh").exists()


def test_user_downloads_a_package(browser, app):
    go(browser, app, "package")
    browser.click("button.primary", "Download package")
    browser.wait_text("A copy was also saved to")
    saved = list(app.paths.exports.glob("zsh-setup-*.zwpkg"))
    assert len(saved) == 1
    names = zipfile.ZipFile(saved[0]).namelist()
    assert "manifest.json" in names
