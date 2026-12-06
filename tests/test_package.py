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


# --- links are followed when packing --------------------------------------------------------------

def test_linked_themes_art_and_plugins_are_included(tmp_path):
    home, wp = source_home(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "plug").mkdir(parents=True)
    (elsewhere / "theme.omp.json").write_text(json.dumps(THEME))
    (elsewhere / "pic.gif").write_bytes(b"GIF89a linked")
    (elsewhere / "plug" / "linked.plugin.zsh").write_text("alias lk='echo linked'\n")
    (elsewhere / "plug" / "loop").symlink_to(elsewhere / "plug")  # a link loop is walked once
    (elsewhere / "extra.zsh").write_text("# extra\n")
    (wp.themes / "linked.omp.json").symlink_to(elsewhere / "theme.omp.json")
    wp.art_gifs.mkdir(parents=True, exist_ok=True)
    (wp.art_gifs / "linked.gif").symlink_to(elsewhere / "pic.gif")
    (wp.art_gifs / "broken.gif").symlink_to(elsewhere / "missing.gif")
    wp.plugins_my.mkdir(parents=True, exist_ok=True)
    (wp.plugins_my / "linked").symlink_to(elsewhere / "plug")
    (wp.plugins_my / "mixed").mkdir()
    (wp.plugins_my / "mixed" / "mixed.plugin.zsh").symlink_to(elsewhere / "extra.zsh")

    r = app_for(home, wp).post("/api/package/export", headers=H)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert z.read("files/themes/linked.omp.json") == (elsewhere / "theme.omp.json").read_bytes()
    assert z.read("files/art/gifs/linked.gif") == b"GIF89a linked"
    assert "files/art/gifs/broken.gif" not in names
    assert z.read("files/plugins/my/linked/linked.plugin.zsh") == b"alias lk='echo linked'\n"
    assert z.read("files/plugins/my/mixed/mixed.plugin.zsh") == b"# extra\n"
    assert not any("/loop/loop/" in n for n in names)
    m = json.loads(z.read("manifest.json"))
    assert {"linked", "mixed"} <= set(m["library"]["my_plugins"])
    # ... and the package opens: the links became ordinary files.
    open_(tmp_path, r.content)


# --- absolute paths that don't exist on the other machine -------------------------------------------

ABS = minimal(path=[{"value": "/opt/zw-nope/bin", "position": "prepend"}, {"value": "/usr/bin", "position": "append"}],
              aliases={"tool": "/opt/zw-nope/bin/tool --fast", "ok": "ls /usr"},
              env={"TOOL_HOME": "/opt/zw-nope", "SITE": "https://example.com/a/b"})


def apply_abs(tmp_path, mode, name):
    home, wp = target_home(tmp_path, name)
    c = app_for(home, wp, zsh_check=zsh_n)
    d = c.post("/api/package/import", headers=H, content=zip_of({}, ABS)).json()
    plan = c.post("/api/package/plan", headers=H, json={"id": d["id"], "abs_paths": mode}).json()["plan"]
    r = c.post("/api/package/apply", headers=H, json={"id": d["id"], "hash": plan["hash"], "abs_paths": mode})
    assert r.status_code == 200 and r.json()["ok"], r.text
    return plan, (home / ".zshrc").read_text(), home, wp


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_missing_absolute_paths_become_comments_by_default(tmp_path):
    plan, z, home, wp = apply_abs(tmp_path, "comment", "c")
    assert [x["name"] for x in plan["not_here"]] == ["/opt/zw-nope/bin", "tool", "TOOL_HOME"]
    assert any(l.startswith("not found here, added as comments") for l in plan["lines"])
    assert '# [zsh-wizard: not found on this machine: /opt/zw-nope/bin] export PATH="/opt/zw-nope/bin:$PATH"' in z
    assert "# [zsh-wizard: not found on this machine: /opt/zw-nope/bin/tool] alias tool='/opt/zw-nope/bin/tool --fast'" in z
    assert '# [zsh-wizard: not found on this machine: /opt/zw-nope] export TOOL_HOME="/opt/zw-nope"' in z
    # Things that exist here, and URLs, are added normally.
    assert "alias ok='ls /usr'" in z and 'export SITE="https://example.com/a/b"' in z
    active = [l for l in z.splitlines() if not l.lstrip().startswith("#")]
    assert not any("zw-nope" in l for l in active)
    # Where things live is noted once, and applying again adds nothing twice.
    assert z.count("# zsh-wizard folders") == 1 and "#   own plugins   $HOME/.zsh-wizard/plugins/my" in z
    c = app_for(home, wp, zsh_check=zsh_n)
    d = c.post("/api/package/import", headers=H, content=zip_of({}, ABS)).json()
    assert not [l for l in d["plan"]["lines"] if l.startswith(("folders", "not found"))]
    assert d["plan"]["diff"] == ""


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_missing_absolute_paths_can_be_left_out_or_added(tmp_path):
    plan, z, _, _ = apply_abs(tmp_path, "skip", "s")
    assert any(l.startswith("not found here, left out") for l in plan["lines"])
    assert "zw-nope" not in z and "alias ok='ls /usr'" in z
    plan, z, _, _ = apply_abs(tmp_path, "add", "a")
    assert plan["not_here"] == [] and 'export TOOL_HOME="/opt/zw-nope"' in z and "alias tool=" in z
    assert "not found on this machine" not in z


def test_note_op_only_takes_comment_lines():
    from wizard.zshrc.editor import ChangeError, apply_changes
    from wizard.zshrc.parser import parse
    with pytest.raises(ChangeError):
        apply_changes(parse(b""), [{"op": "note.add", "lines": ["rm -rf ~"]}], Path("/x"))
    with pytest.raises(ChangeError):
        apply_changes(parse(b""), [{"op": "note.add", "lines": ["# a\nrm -rf ~"]}], Path("/x"))
    out = apply_changes(parse(b""), [{"op": "note.add", "lines": ["# hello"]}], Path("/x")).data
    assert b"# hello" in out


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_cli_abs_paths_flag(tmp_path):
    (tmp_path / "abs.zwpkg").write_bytes(zip_of({}, ABS))
    home, _ = target_home(tmp_path)
    r = run_cli(home, "unpack", str(tmp_path / "abs.zwpkg"), "--yes", "--no-install", "--abs-paths", "skip")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not found here, left out" in r.stdout and "zw-nope" not in (home / ".zshrc").read_text()
