import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_export import ART_LINE, THEME, source_home
from wizard.export import package
from wizard.paths import WizardPaths
from wizard.plugins.net import FetchError
from wizard.server.app import create_app
from wizard.setup.platform import Platform

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent
ZSH = shutil.which("zsh")
CAT = json.loads((REPO / "assets/catalog/claude.json").read_text())
TOOL_IDS = {i["id"] for i in json.loads((REPO / "assets/catalog/tools.json").read_text())["items"]}
TARGET_ZSHRC = 'export ZSH="$HOME/.oh-my-zsh"\nplugins=(docker)\nsource $ZSH/oh-my-zsh.sh\nalias k=\'kubectl\'\n'


def full_source(tmp_path):
    home, wp = source_home(tmp_path)
    (wp.themes / "second.omp.json").write_text(json.dumps(THEME))
    (wp.art_gifs / "party.gif").write_bytes(b"GIF89a fake")
    (wp.plugins_my / "hello").mkdir(parents=True)
    (wp.plugins_my / "hello" / "hello.plugin.zsh").write_text("alias hi='echo hi'\n")
    return home, wp


def app_for(home, wp, zsh_check=lambda p: (True, "")):
    def no_net(url, **k):
        raise FetchError("offline")

    plat = Platform("mac", "macos", "macOS", "brew", True, ["/usr/bin", "/bin"])
    app = create_app(TOKEN, PORT, wp, home, {"ZDOTDIR": str(home), "HOME": str(home), "PATH": "/usr/bin:/bin"}, REPO,
                     zsh_check=zsh_check, zsh_probe=lambda: None, fetch=no_net,
                     which=lambda n: f"/usr/bin/{n}" if n in ("zsh", "git", "nano") else None,
                     platform=plat, user_shell="/bin/zsh")
    return TestClient(app, base_url=f"http://127.0.0.1:{PORT}")


def make_package(tmp_path):
    home, wp = full_source(tmp_path)
    r = app_for(home, wp).post("/api/package/export", headers=H)
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('.zwpkg"')
    assert r.headers["X-Saved-Copy"].startswith("~/.zsh-wizard/exports/zsh-setup-")
    return r.content, home


# --- pack ---------------------------------------------------------------------------------

def test_package_contents_and_no_secrets(tmp_path):
    blob, home = make_package(tmp_path)
    z = zipfile.ZipFile(io.BytesIO(blob))
    names = set(z.namelist())
    assert {"manifest.json", "files/themes/mine.omp.json", "files/themes/second.omp.json", "files/art/text/hello.txt",
            "files/art/gifs/party.gif", "files/plugins/my/hello/hello.plugin.zsh"} <= names
    assert not any(n.startswith("files/scripts/") for n in names)
    raw = b"".join(z.read(n) for n in names)
    for secret in (b"sk-should-never-leak", b"giphy-should-never-leak", b"tok-never-leak", str(home).encode()):
        assert secret not in raw
    m = json.loads(z.read("manifest.json"))
    assert m["kind"] == "zsh-wizard-package" and m["library"]["my_plugins"] == ["hello"]
    assert m["my_plugins"] == []  # not linked into oh-my-zsh on the source machine


# --- open: untrusted input --------------------------------------------------------------------

def zip_of(entries, manifest=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest or minimal()))
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


def minimal(**kw):
    m = {"kind": "zsh-wizard-package", "format": 1, "tools": [], "plugins": [], "community_plugins": {}, "path": [],
         "aliases": {}, "env": {}, "secrets": [], "theme": {}, "startup_art": None, "claude_settings": {},
         "my_plugins": []}
    m.update(kw)
    return m


def open_(tmp_path, blob):
    return package.open_package(blob, tmp_path / "x", TOOL_IDS, CAT)


@pytest.mark.parametrize("name", ["../evil", "files/../../evil", "/abs", "files/scripts/startup-art.zsh",
                                  "files/themes/x.sh", "files/art/other/a.gif", "files\\themes\\a.json",
                                  "files/plugins/my/../x/a.zsh", "README"])
def test_rejects_unexpected_paths(tmp_path, name):
    with pytest.raises(package.PackageError):
        open_(tmp_path, zip_of({name: "x"}))
    assert not (tmp_path / "evil").exists()


def test_rejects_symlink_entries(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps(minimal()))
        info = zipfile.ZipInfo("files/plugins/my/p/link.zsh")
        info.external_attr = (0o120777 << 16)
        z.writestr(info, "/etc/passwd")
    with pytest.raises(package.PackageError, match="link"):
        open_(tmp_path, buf.getvalue())


@pytest.mark.parametrize("manifest,msg", [
    ({"kind": "other"}, "isn't a zsh wizard package"),
    (minimal(format=2), "newer version"),
    (minimal(plugins=["ok", "bad name"]), "plugins"),
    (minimal(aliases={"x": "a\nrm -rf ~"}), "alias"),
    (minimal(env={"API_TOKEN": "x"}), "secret"),
    (minimal(env={"PATH": "/evil"}), "PATH"),
    (minimal(community_plugins={"x": "not a repo"}), "community"),
    (minimal(theme={"omp": "missing.omp.json"}), "theme file is missing"),
    (minimal(claude_settings={"default_mode": "bypassPermissions"}), "Claude"),
    (minimal(claude_settings={"apiKeyHelper": "/bin/x"}), "Claude"),
    (minimal(my_plugins=["ghost"]), "own plugins"),
    (minimal(startup_art={"settings": {"kind": "gif", "file": "nope.gif", "when": "new"}, "files": []}), "art file is missing"),
])
def test_rejects_bad_manifests(tmp_path, manifest, msg):
    with pytest.raises(package.PackageError, match=msg):
        open_(tmp_path, zip_of({}, manifest))


def test_rejects_non_zip_and_bad_theme(tmp_path):
    with pytest.raises(package.PackageError, match="not a zip"):
        open_(tmp_path, b"hello")
    with pytest.raises(package.PackageError, match="isn't valid JSON"):
        open_(tmp_path / "b", zip_of({"files/themes/t.omp.json": "{nope"}))


def test_unknown_tools_are_dropped(tmp_path):
    m = open_(tmp_path, zip_of({}, minimal(tools=["fzf", "rm-rf"])))
    assert m["tools"] == ["fzf"]


# --- import in the app ------------------------------------------------------------------------

def target_home(tmp_path, name="dst", zshrc=TARGET_ZSHRC):
    home = tmp_path / name
    home.mkdir()
    if zshrc is not None:
        (home / ".zshrc").write_text(zshrc)
    return home, WizardPaths(home / ".zsh-wizard")


def zsh_n(p):
    r = subprocess.run([ZSH, "-n", str(p)], capture_output=True, text=True)
    return r.returncode == 0, r.stderr


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_import_plan_and_apply(tmp_path):
    blob, _ = make_package(tmp_path)
    home, wp = target_home(tmp_path)
    c = app_for(home, wp, zsh_check=zsh_n)
    r = c.post("/api/package/import", headers={**H, "Content-Type": "application/octet-stream"}, content=blob)
    assert r.status_code == 200, r.text
    d = r.json()
    plan = d["plan"]
    assert plan["zshrc"] == "~/.zshrc"
    assert "plugins: add git zsh-autosuggestions" in plan["lines"]
    assert any(l.startswith("themes: copy 2") for l in plan["files"])
    assert plan["secrets_needed"] == ["ANTHROPIC_FOUNDRY_API_KEY", "GIPHY_API_KEY"]
    assert "+alias gs='git status'" in plan["diff"] and "sk-should-never-leak" not in json.dumps(d)
    assert d["summary"]["my_plugins"] == ["hello"]

    rp = c.post("/api/package/plan", headers=H, json={"id": d["id"], "replace": True}).json()
    assert any("remove docker" in l for l in rp["plan"]["lines"])

    r = c.post("/api/package/apply", headers=H, json={"id": d["id"], "hash": "stale", "secrets": {}})
    assert r.status_code == 409
    r = c.post("/api/package/apply", headers=H, json={
        "id": d["id"], "hash": plan["hash"], "include_my_plugins": False,
        "secrets": {"GIPHY_API_KEY": "new-giphy", "NOT_ASKED": "x"}})
    assert r.status_code == 200, r.text
    res = r.json()
    assert any(x.startswith("✓ .zshrc updated") for x in res["report"]), res
    z = (home / ".zshrc").read_text()
    assert "plugins=(docker git zsh-autosuggestions)" in z and "alias k='kubectl'" in z and ART_LINE in z
    assert "new-giphy" not in z and 'GIPHY_API_KEY="new-giphy"' in wp.secrets_file.read_text()
    assert "NOT_ASKED" not in wp.secrets_file.read_text()
    assert (wp.themes / "second.omp.json").exists() and (wp.art_gifs / "party.gif").read_bytes() == b"GIF89a fake"
    assert not (wp.plugins_my / "hello").exists()  # not opted in
    assert (wp.scripts / "startup-art.zsh").read_bytes() == (REPO / "assets/startup-art.zsh").read_bytes()
    # The import is used up.
    assert c.post("/api/package/plan", headers=H, json={"id": d["id"]}).status_code == 404


def test_import_rejects_bad_package(tmp_path):
    home, wp = target_home(tmp_path)
    c = app_for(home, wp)
    r = c.post("/api/package/import", headers=H, content=zip_of({"../evil": "x"}))
    assert r.status_code == 422 and "Unsafe path" in r.json()["detail"]
    assert c.post("/api/package/plan", headers=H, json={"id": "../../etc"}).status_code == 404


# --- command line -------------------------------------------------------------------------------

def run_cli(home, *args, python=sys.executable):
    env = {"HOME": str(home), "ZDOTDIR": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C.UTF-8",
           "PYTHONPATH": str(REPO)}
    return subprocess.run([python, "-m", "wizard", *args], capture_output=True, text=True, env=env, cwd=str(home),
                          stdin=subprocess.DEVNULL, start_new_session=True, timeout=120)


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
@pytest.mark.parametrize("python", [sys.executable, "/usr/bin/python3"])
def test_cli_pack_then_unpack(tmp_path, python):
    if not Path(python).exists():
        pytest.skip("no such python")
    src, _ = full_source(tmp_path)
    r = run_cli(src, "pack", "-o", str(tmp_path / "my.zwpkg"), python=python)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Packed your setup" in r.stdout and "themes: 2" in r.stdout

    home, wp = target_home(tmp_path)
    r = run_cli(home, "unpack", str(tmp_path / "my.zwpkg"), "--dry-run", "--no-install", python=python)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "plugins: add git zsh-autosuggestions" in r.stdout and "Dry run: nothing was changed." in r.stdout
    assert "shell code that runs in every new terminal: hello" in r.stdout
    assert (home / ".zshrc").read_text() == TARGET_ZSHRC

    r = run_cli(home, "unpack", str(tmp_path / "my.zwpkg"), "--yes", "--no-install", "--with-my-plugins", python=python)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "✓ .zshrc updated" in r.stdout and "Secrets skipped (no terminal)" in r.stdout
    assert (wp.plugins_my / "hello" / "hello.plugin.zsh").exists()
    assert "alias gs='git status'" in (home / ".zshrc").read_text()


def test_cli_unpack_bad_file(tmp_path):
    (tmp_path / "bad.zwpkg").write_bytes(b"nope")
    r = run_cli(tmp_path, "unpack", str(tmp_path / "bad.zwpkg"), "--dry-run")
    assert r.returncode == 1 and "not a zip" in r.stdout
