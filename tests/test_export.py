import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wizard.export import build
from wizard.paths import WizardPaths
from wizard.plugins.net import FetchError
from wizard.server.app import create_app
from wizard.setup.platform import Platform
from wizard.zshrc.parser import ART_LINE

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent
ZSH = shutil.which("zsh")

SOURCE_ZSHRC = f'''export ZSH="$HOME/.oh-my-zsh"
plugins=(git zsh-autosuggestions)
source $ZSH/oh-my-zsh.sh
export PATH="$HOME/bin:$PATH"
alias ll='ls -la'
alias gs='git status'
export EDITOR="nano"
export ANTHROPIC_FOUNDRY_API_KEY="sk-should-never-leak"
eval "$(oh-my-posh init zsh --config $HOME/.zsh-wizard/themes/mine.omp.json)"
{ART_LINE}
'''
THEME = {"version": 3, "blocks": [{"type": "prompt", "alignment": "left", "segments": [
    {"type": "path", "style": "plain", "foreground": "#ff0000", "template": "{{ .Path }} "}]}]}


def source_home(tmp_path):
    home = tmp_path / "src"
    home.mkdir()
    (home / ".zshrc").write_text(SOURCE_ZSHRC)
    wp = WizardPaths(home / ".zsh-wizard")
    wp.ensure_tree()
    (wp.themes / "mine.omp.json").write_text(json.dumps(THEME))
    (wp.art_text / "hello.txt").write_text("HELLO\n")
    (wp.config / "art.json").write_text(json.dumps({"kind": "text", "file": "hello.txt", "when": "new"}))
    (wp.secrets_file).write_text('export GIPHY_API_KEY="giphy-should-never-leak"\n')
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_text(json.dumps({"model": "opus", "env": {"X_TOKEN": "tok-never-leak"},
                                                               "permissions": {"defaultMode": "plan"}}))
    return home, wp


def make(home, wp):
    def no_net(url, **k):
        raise FetchError("offline")

    plat = Platform("mac", "macos", "macOS", "brew", True, ["/usr/bin", "/bin"])
    app = create_app(TOKEN, PORT, wp, home, {"ZDOTDIR": str(home), "PATH": "/usr/bin:/bin"}, REPO,
                     zsh_check=lambda p: (True, ""), zsh_probe=lambda: None, fetch=no_net,
                     which=lambda n: f"/usr/bin/{n}" if n in ("zsh", "git", "nano") else None,
                     platform=plat, user_shell="/bin/zsh")
    return TestClient(app, base_url=f"http://127.0.0.1:{PORT}")


def test_home_var():
    assert build.home_var("/Users/u/bin", Path("/Users/u")) == "$HOME/bin"
    assert build.home_var("~/x", Path("/Users/u")) == "$HOME/x"
    assert build.home_var("/opt/x", Path("/Users/u")) == "/opt/x"


def test_summary_api(tmp_path):
    home, wp = source_home(tmp_path)
    d = make(home, wp).get("/api/export", headers=H).json()
    assert d["tools"] == ["zsh", "git", "nano"] and d["default_shell_zsh"] is True
    assert d["plugins"] == ["git", "zsh-autosuggestions"]
    assert d["path"] == ["$HOME/bin"] and d["aliases"] == ["gs", "ll"] and "EDITOR" in d["env"]
    assert d["secrets"] == ["ANTHROPIC_FOUNDRY_API_KEY", "GIPHY_API_KEY"]
    assert d["theme"] == "mine.omp.json" and d["startup_art"] == ["hello.txt"]
    assert d["claude_settings"] == {"model": "opus", "default_mode": "plan"}


def build_script(tmp_path):
    home, wp = source_home(tmp_path)
    r = make(home, wp).post("/api/export/setup.sh", headers=H)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/x-shellscript")
    text = r.text
    for secret in ("sk-should-never-leak", "giphy-should-never-leak", "tok-never-leak", str(home)):
        assert secret not in text
    assert r.headers["X-Saved-Copy"].startswith("~/.zsh-wizard/exports/setup-")
    f = tmp_path / "setup.sh"
    f.write_text(text)
    return f, text


def test_script_is_readable_and_valid_bash(tmp_path):
    f, text = build_script(tmp_path)
    assert text.startswith("#!/usr/bin/env bash")
    assert "install_nano() {" in text and "brew) command -v brew" in text and "brew install nano" in text
    assert "sudo apt-get install -y --no-install-recommends nano" in text
    assert '"aliases": {' in text  # the setup is plain JSON in the script
    assert subprocess.run(["bash", "-n", str(f)]).returncode == 0
    out = subprocess.run(["bash", str(f), "--help"], capture_output=True, text=True)
    assert out.returncode == 0 and "--dry-run" in out.stdout
    assert "--abs-paths" in out.stdout and out.stdout.rstrip().endswith("# " + "=" * 77)  # the whole header


def run(f, target, *args, python=None):
    env = {"HOME": str(target), "ZDOTDIR": str(target), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C.UTF-8"}
    if python:
        (target / ".local" / "bin").mkdir(parents=True, exist_ok=True)
        os.symlink(python, target / ".local" / "bin" / "python3")
    return subprocess.run(["bash", str(f), *args], capture_output=True, text=True, env=env,
                          stdin=subprocess.DEVNULL, start_new_session=True, timeout=120)


TARGET_ZSHRC = '''export ZSH="$HOME/.oh-my-zsh"
plugins=(docker)
source $ZSH/oh-my-zsh.sh
alias ll='ls -l'
alias k='kubectl'
'''


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
@pytest.mark.parametrize("python", [None, "/usr/bin/python3"])
def test_dry_run_then_apply_on_another_home(tmp_path, python):
    if python and not Path(python).exists():
        pytest.skip("no system python3")
    f, _ = build_script(tmp_path)
    target = tmp_path / "dst"
    target.mkdir()
    (target / ".zshrc").write_text(TARGET_ZSHRC)

    r = run(f, target, "--dry-run", "--no-install", python=python)
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout
    assert "plugins: add git zsh-autosuggestions" in out
    assert "PATH: add 1 entry ($HOME/bin)" in out and "don't exist here" in out
    assert "aliases: set ll, gs" in out
    assert "theme: none → mine.omp.json" in out and "startup art: turn on (hello.txt)" in out
    assert "kept (already here, not in the setup): plugins docker; aliases k" in out
    assert "Claude settings.json: model=opus, default_mode=plan" in out
    assert "Dry run: nothing was changed." in out
    assert (target / ".zshrc").read_text() == TARGET_ZSHRC

    r = run(f, target, "--yes", "--no-install")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "✓ .zshrc updated" in r.stdout and "Secrets skipped (no terminal)" in r.stdout, r.stdout + r.stderr
    z = (target / ".zshrc").read_text()
    assert "plugins=(docker git zsh-autosuggestions)" in z
    assert "alias ll='ls -la'" in z and "alias k='kubectl'" in z and "alias gs='git status'" in z
    assert 'export PATH="$HOME/bin:$PATH"' in z and 'export EDITOR="nano"' in z
    assert "oh-my-posh init zsh --config $HOME/.zsh-wizard/themes/mine.omp.json" in z and ART_LINE in z
    wp = WizardPaths(target / ".zsh-wizard")
    assert json.loads((wp.themes / "mine.omp.json").read_text()) == THEME
    assert (wp.art_text / "hello.txt").read_text() == "HELLO\n"
    assert "ZW_ART_FILE=\"$HOME\"/'.zsh-wizard/art/text/hello.txt'" in (wp.config / "art.zsh").read_text()
    assert (wp.scripts / "startup-art.zsh").exists()
    assert json.loads((target / ".claude" / "settings.json").read_text())["model"] == "opus"
    assert any(b.name.endswith("pre-save") for b in wp.backups.iterdir())
    assert subprocess.run([ZSH, "-n", str(target / ".zshrc")]).returncode == 0

    # Running it again changes nothing.
    r = run(f, target, "--dry-run", "--no-install")
    for word in ("plugins:", "PATH:", "aliases:", "environment:", "theme:", "startup art:", "Claude settings"):
        assert word not in r.stdout, r.stdout
    assert "secrets to enter (you can skip)" in r.stdout  # still asked for, since they were skipped


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_replace_mode_and_new_zshrc(tmp_path):
    f, _ = build_script(tmp_path)
    target = tmp_path / "dst"
    target.mkdir()
    (target / ".zshrc").write_text(TARGET_ZSHRC)
    r = run(f, target, "--yes", "--no-install", "--replace")
    z = (target / ".zshrc").read_text()
    assert "plugins=(git zsh-autosuggestions)" in z and "alias k=" not in z, r.stdout + r.stderr

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    r = run(f, fresh, "--yes", "--no-install")
    assert "✓ .zshrc updated" in r.stdout, r.stdout + r.stderr
    assert "plugins=(git zsh-autosuggestions)" in (fresh / ".zshrc").read_text()


def test_unsupported_payload_is_reported(tmp_path):
    f, text = build_script(tmp_path)
    cut = text[: text.rindex(build.PAYLOAD_MARK) + len(build.PAYLOAD_MARK) + 1] + "AAAA\n"
    f.write_text(cut)
    r = run(f, tmp_path, "--dry-run", "--no-install")
    assert r.returncode != 0 and "Dry run" not in r.stdout
