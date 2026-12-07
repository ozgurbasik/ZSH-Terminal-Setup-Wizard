"""Integration journeys: whole tasks a user does, end to end, through the API.

Each journey uses temporary homes as "machines" (never the real one) and goes
through the same endpoints the UI calls, then checks what's on disk.
"""

import io
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tests.test_package import H, REPO, app_for, run_cli, zsh_n
from wizard.paths import WizardPaths

ZSH = shutil.which("zsh")
pytestmark = pytest.mark.skipif(ZSH is None, reason="zsh not installed")
START = 'export ZSH="$HOME/.oh-my-zsh"\nplugins=(git)\nsource $ZSH/oh-my-zsh.sh\nalias ll=\'ls -la\'\n'
THEME = {"version": 3, "blocks": [{"type": "prompt", "alignment": "left", "segments": [
    {"type": "path", "style": "plain", "foreground": "#ff0000", "template": "{{ .Path }} "}]}]}
GIF = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"


def machine(tmp_path, name, zshrc=START):
    """A home folder with oh-my-zsh (just enough of it to be detected) and a .zshrc."""
    home = tmp_path / name
    omz = home / ".oh-my-zsh"
    for p in ("git", "docker"):
        (omz / "plugins" / p).mkdir(parents=True)
        (omz / "plugins" / p / f"{p}.plugin.zsh").write_text("# builtin\n")
    (omz / "oh-my-zsh.sh").write_text("# oh-my-zsh\n")
    (omz / "custom" / "plugins").mkdir(parents=True)
    if zshrc is not None:
        (home / ".zshrc").write_text(zshrc)
    wp = WizardPaths(home / ".zsh-wizard")
    return home, wp, app_for(home, wp, zsh_check=zsh_n)


def edit(c, *changes):
    st = c.get("/api/state", headers=H).json()
    r = c.post("/api/apply", headers=H, json={"base_hash": st["base_hash"], "changes": list(changes)})
    assert r.status_code == 200, r.text
    return r.json()


def set_up_machine_a(tmp_path):
    """Everything a user might do on their first machine, through the UI's endpoints."""
    home, wp, c = machine(tmp_path, "a")
    (home / "bin").mkdir()
    edit(c, {"op": "alias.set", "name": "gs", "value": "git status"},
         {"op": "env.set", "name": "EDITOR", "value": "nano"},
         {"op": "env.set", "name": "OPENAI_API_KEY", "value": "sk-machine-a-secret"},
         {"op": "path.add", "value": str(home / "bin"), "position": "prepend"},
         {"op": "plugins.set", "names": ["git", "docker"]})
    r = c.post("/api/theme/save", headers=H, json={"target": "mine", "name": "Travel", "theme": THEME}).json()
    edit(c, {"op": "theme.omp_set", "config": r["config"]})
    assert c.post("/api/art/upload?kind=gif&name=wave.gif", headers=H, content=GIF).status_code == 200
    assert c.post("/api/art/settings", headers=H, json={"kind": "gif", "file": "wave.gif", "when": "login",
                                                         "size": 50, "duration": 2}).status_code == 200
    edit(c, {"op": "startup_art.on", "replace": []})
    for action in ("create", "link"):
        r = c.post("/api/plugins/my", headers=H, json={"name": "hello", "action": action})
        assert r.status_code == 200, r.text
    st = c.get("/api/state", headers=H).json()
    if "hello" not in st["plugins"]:  # linking may already turn it on
        edit(c, {"op": "plugins.set", "names": st["plugins"] + ["hello"]})
    base = c.get("/api/claude", headers=H).json()["settings"]["hash"]
    r = c.post("/api/claude/settings/save", headers=H, json={"changes": {"model": "opus"}, "base_hash": base})
    assert r.status_code == 200, r.text
    return home, wp, c


def import_and_apply(c, blob, **opts):
    d = c.post("/api/package/import", headers=H, content=blob).json()
    assert "plan" in d, d
    if opts.get("replace") or opts.get("include_my_plugins") or opts.get("abs_paths"):
        d = c.post("/api/package/plan", headers=H, json={"id": d["id"], **opts}).json()
    secrets = opts.pop("secrets", {})
    r = c.post("/api/package/apply", headers=H, json={"id": d["id"], "hash": d["plan"]["hash"], "secrets": secrets, **opts})
    assert r.status_code == 200, r.text
    return d, r.json()


# --- journeys ---------------------------------------------------------------------------------------

def test_journey_move_whole_setup_to_a_new_machine(tmp_path):
    home_a, wp_a, a = set_up_machine_a(tmp_path)
    blob = a.post("/api/package/export", headers=H).content
    assert b"sk-machine-a-secret" not in blob

    home_b, wp_b, b = machine(tmp_path, "b", zshrc='export ZSH="$HOME/.oh-my-zsh"\nplugins=(git)\nsource $ZSH/oh-my-zsh.sh\n')
    (home_b / "bin").mkdir()
    d, res = import_and_apply(b, blob, include_my_plugins=True, secrets={"OPENAI_API_KEY": "sk-typed-on-b"})
    assert d["plan"]["secrets_needed"] == ["OPENAI_API_KEY"]
    assert res["ok"], res["report"]

    st = b.get("/api/state", headers=H).json()
    assert {x["name"]: x["value"] for x in st["aliases"]}["gs"] == "git status"
    assert st["plugins"] == ["git", "docker", "hello"]
    assert "$HOME/bin" in [e["value"] for e in st["path_entries"]]
    env = {v["name"]: v for v in st["env_vars"]}
    assert env["EDITOR"]["value"] == "nano" and env["OPENAI_API_KEY"]["location"] == "secrets"
    assert 'OPENAI_API_KEY="sk-typed-on-b"' in wp_b.secrets_file.read_text()
    z = (home_b / ".zshrc").read_text()
    assert "$HOME/.zsh-wizard/themes/Travel.omp.json" in z and "startup-art.zsh" in z
    assert (wp_b.art_gifs / "wave.gif").read_bytes() == GIF
    assert (home_b / ".oh-my-zsh/custom/plugins/hello").is_symlink()
    claude = json.loads((home_b / ".claude/settings.json").read_text())
    assert claude["model"] == "opus"

    # Opening the same package again changes nothing.
    again = b.post("/api/package/import", headers=H, content=blob).json()
    assert again["plan"]["diff"] == "" and again["plan"]["lines"] == [] and again["plan"]["secrets_needed"] == []

    # And machine B now packs up the same setup as machine A.
    ma = json.loads(zipfile.ZipFile(io.BytesIO(blob)).read("manifest.json"))
    mb = json.loads(zipfile.ZipFile(io.BytesIO(b.post("/api/package/export", headers=H).content)).read("manifest.json"))
    for key in ("plugins", "aliases", "env", "secrets", "theme", "path", "my_plugins", "claude_settings"):
        assert ma[key] == mb[key], key
    assert ma["library"] == mb["library"]


def test_journey_setup_sh_and_package_give_the_same_zshrc(tmp_path):
    home_a, wp_a, a = set_up_machine_a(tmp_path)
    script = tmp_path / "setup.sh"
    script.write_text(a.post("/api/export/setup.sh", headers=H).text)
    pkg = tmp_path / "a.zwpkg"
    pkg.write_bytes(a.post("/api/package/export", headers=H).content)

    targets = []
    for name in ("via-script", "via-package"):
        home, _, _ = machine(tmp_path, name, zshrc='export ZSH="$HOME/.oh-my-zsh"\nplugins=(git)\nsource $ZSH/oh-my-zsh.sh\n')
        (home / "bin").mkdir()
        targets.append(home)
    env = {"HOME": str(targets[0]), "ZDOTDIR": str(targets[0]), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C.UTF-8"}
    r = subprocess.run(["bash", str(script), "--yes", "--no-install"], capture_output=True, text=True, env=env,
                       stdin=subprocess.DEVNULL, start_new_session=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    r = run_cli(targets[1], "unpack", str(pkg), "--yes", "--no-install", "--with-my-plugins")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (targets[0] / ".zshrc").read_text() == (targets[1] / ".zshrc").read_text()


def test_journey_zshrc_edited_elsewhere_while_importing(tmp_path):
    home_a, _, a = set_up_machine_a(tmp_path)
    blob = a.post("/api/package/export", headers=H).content
    home_b, _, b = machine(tmp_path, "b")
    d = b.post("/api/package/import", headers=H, content=blob).json()
    # The user edits .zshrc in their editor while the import screen is open.
    with open(home_b / ".zshrc", "a") as f:
        f.write("alias mine='echo typed by hand'\n")
    r = b.post("/api/package/apply", headers=H, json={"id": d["id"], "hash": d["plan"]["hash"], "secrets": {}})
    assert r.status_code == 409
    assert "alias gs=" not in (home_b / ".zshrc").read_text()
    # The screen plans again and applies; the hand edit survives.
    d2 = b.post("/api/package/plan", headers=H, json={"id": d["id"]}).json()
    r = b.post("/api/package/apply", headers=H, json={"id": d["id"], "hash": d2["plan"]["hash"], "secrets": {}})
    assert r.status_code == 200 and r.json()["ok"]
    z = (home_b / ".zshrc").read_text()
    assert "alias mine='echo typed by hand'" in z and "alias gs='git status'" in z


def test_journey_broken_result_is_rolled_back(tmp_path):
    home_a, _, a = set_up_machine_a(tmp_path)
    blob = a.post("/api/package/export", headers=H).content
    home_b, wp_b, _ = machine(tmp_path, "b")
    b = app_for(home_b, wp_b, zsh_check=lambda p: (False, "zsh: parse error near `}'"))
    before = (home_b / ".zshrc").read_text()
    d = b.post("/api/package/import", headers=H, content=blob).json()
    r = b.post("/api/package/apply", headers=H, json={"id": d["id"], "hash": d["plan"]["hash"], "secrets": {}}).json()
    assert not r["ok"]
    assert any("zsh -n failed, the backup was restored" in x for x in r["report"])
    assert (home_b / ".zshrc").read_text() == before
    assert list(wp_b.backups.glob("*")), "the backup it restored from is kept"


def test_journey_undo_an_import_with_backups(tmp_path):
    home_a, _, a = set_up_machine_a(tmp_path)
    blob = a.post("/api/package/export", headers=H).content
    home_b, _, b = machine(tmp_path, "b")
    before = (home_b / ".zshrc").read_text()
    import_and_apply(b, blob)
    assert (home_b / ".zshrc").read_text() != before
    backups = b.get("/api/backups", headers=H).json()
    items = backups["backups"] if isinstance(backups, dict) else backups
    pre = [x for x in items if "pre-save" in x["id"]]
    assert pre, items
    r = b.post(f"/api/backups/{pre[0]['id']}/restore", headers=H, json={})
    assert r.status_code == 200, r.text
    assert (home_b / ".zshrc").read_text() == before


def test_journey_new_machine_without_zshrc(tmp_path):
    home_a, _, a = set_up_machine_a(tmp_path)
    pkg = tmp_path / "a.zwpkg"
    pkg.write_bytes(a.post("/api/package/export", headers=H).content)
    home_c, wp_c, _ = machine(tmp_path, "c", zshrc=None)
    r = run_cli(home_c, "unpack", str(pkg), "--yes", "--no-install")
    assert r.returncode == 0, r.stdout + r.stderr
    z = (home_c / ".zshrc").read_text()
    assert z.startswith("# Created by ZSH Terminal Setup Wizard")
    assert "alias gs='git status'" in z and "# zsh-wizard folders" in z
    assert subprocess.run([ZSH, "-n", str(home_c / ".zshrc")]).returncode == 0
