import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wizard.paths import WizardPaths
from wizard.plugins.net import FetchError
from wizard.server.app import create_app
from wizard.theme import fonts, library, render
from wizard.zshrc.editor import ChangeError, apply_changes
from wizard.zshrc.parser import parse

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent
OMP = shutil.which("oh-my-posh")
SIMPLE = {"version": 3, "blocks": [{"type": "prompt", "alignment": "left", "segments": [
    {"type": "path", "style": "plain", "foreground": "#ff0000", "template": "{{ .Path }} "}]}],
    "x_unknown": {"kept": [1, 2]}}


def omp_line(path):
    return f'eval "$(oh-my-posh init zsh --config {path})"'


def edit(text, *changes, home=Path("/home/u")):
    return apply_changes(parse(text.encode()), list(changes), home).data.decode()


def make(tmp_path, zshrc="alias a=b\n", has_omp=False, env=None):
    (tmp_path / ".zshrc").write_text(zshrc)
    wp = WizardPaths(tmp_path / ".zsh-wizard")

    def no_net(url, **k):
        raise FetchError("offline")

    def which(name):
        if name == "oh-my-posh":
            return (OMP or "/usr/bin/false") if has_omp else None
        return shutil.which(name)

    app = create_app(TOKEN, PORT, wp, tmp_path, {"ZDOTDIR": str(tmp_path), "PATH": "/usr/bin:/bin", **(env or {})},
                     REPO, zsh_check=lambda p: (True, ""), zsh_probe=lambda: None, fetch=no_net, which=which)
    return TestClient(app, base_url=f"http://127.0.0.1:{PORT}"), wp


def get(c, u):
    return c.get(u, headers=H)


def post(c, u, body):
    return c.post(u, headers=H, json=body)


# --- .zshrc op ------------------------------------------------------------------


def test_omp_set_rewrites_existing_line_in_place():
    src = "plugins=(git)\n" + omp_line("~/old.omp.json") + "\nalias a=b\n"
    out = edit(src, {"op": "theme.omp_set", "config": "$HOME/.zsh-wizard/themes/new.omp.json"})
    assert out == "plugins=(git)\n" + omp_line("$HOME/.zsh-wizard/themes/new.omp.json") + "\nalias a=b\n"


def test_omp_set_quotes_paths_with_spaces_and_uncomments():
    src = "  # " + omp_line("~/x.omp.json") + "\n"
    out = edit(src, {"op": "theme.omp_set", "config": "/Users/user/My Themes/a.omp.json"})
    assert out == omp_line("'/Users/user/My Themes/a.omp.json'") + "\n"
    assert parse(out.strip().encode()).omp.config_path == "/Users/user/My Themes/a.omp.json"


def test_omp_set_adds_line_and_clears_zsh_theme():
    src = 'ZSH_THEME="agnoster"\nsource $ZSH/oh-my-zsh.sh\n'
    out = edit(src, {"op": "theme.omp_set", "config": "$HOME/.zsh-wizard/themes/t.omp.json"})
    lines = out.splitlines()
    assert lines[0] == 'ZSH_THEME=""'
    assert lines[-2] == omp_line("$HOME/.zsh-wizard/themes/t.omp.json")
    assert lines[-3] == "# >>> zsh-wizard >>>"
    kept = edit(src, {"op": "theme.omp_set", "config": "~/t.omp.json", "disable_zsh_theme": False})
    assert kept.startswith('ZSH_THEME="agnoster"\n')


@pytest.mark.parametrize("bad", ["", "a.omp.yaml", "$POSH/x.omp.json", "~/it's.omp.json", "a\nb.json", '~/"x".json'])
def test_omp_set_rejects_bad_paths(bad):
    with pytest.raises(ChangeError):
        edit("alias a=b\n", {"op": "theme.omp_set", "config": bad})


# --- library ---------------------------------------------------------------------


@pytest.mark.parametrize("bad", [[], {}, {"blocks": []}, {"blocks": [{"segments": [{"style": "plain"}]}]},
                                 {"blocks": [{"segments": [{"type": "Path; rm"}]}]}, {"blocks": "x"}])
def test_check_rejects_non_themes(bad):
    with pytest.raises(library.ThemeError):
        library.check(bad)


def test_slug_and_resolve_stay_in_folder(tmp_path):
    assert library.slug("My cool theme!") == "My-cool-theme.omp.json"
    assert library.slug("x.omp.json") == "x.omp.json"
    wp = WizardPaths(tmp_path / "w")
    wp.themes.mkdir(parents=True)
    (wp.themes / "a.omp.json").write_text("{}")
    assert library.resolve("mine:a.omp.json", wp, REPO, None, None) == wp.themes / "a.omp.json"
    for bad in ("mine:../a.omp.json", "mine:A.omp.json", "nope:a.omp.json", "official:a.omp.json", "active"):
        with pytest.raises(library.ThemeError):
            library.resolve(bad, wp, REPO, None, None)


def test_save_backs_up_before_overwrite(tmp_path):
    wp = WizardPaths(tmp_path / "w")
    dest = wp.themes / "t.omp.json"
    assert library.save(wp, SIMPLE, dest, overwrite=False) is None
    with pytest.raises(library.ThemeError):
        library.save(wp, SIMPLE, dest, overwrite=False)
    old = dest.read_bytes()
    prev = library.save(wp, dict(SIMPLE, version=4), dest, overwrite=True)
    assert prev.read_bytes() == old and prev.parent == library.backups_dir(wp)
    assert json.loads(dest.read_text())["x_unknown"] == {"kept": [1, 2]}


def test_safe_copy_disables_command_segments():
    t = {"blocks": [{"segments": [{"type": "command", "properties": {"command": "touch /tmp/x"}}]}]}
    s = render.safe_copy(t)["blocks"][0]["segments"][0]
    assert s["type"] == "text" and "properties" not in s
    assert t["blocks"][0]["segments"][0]["type"] == "command"


def test_font_family_names():
    assert fonts.family("MesloLGLDZNerdFontMono-Regular.ttf") == "Meslo LGLDZ Nerd Font"
    assert fonts.family("JetBrainsMonoNerdFont-Bold.ttf") == "Jet Brains Mono Nerd Font"
    assert fonts.family("FiraCode Nerd Font Mono.ttf") == "Fira Code Nerd Font"


def test_nerd_fonts_found_in_user_font_folder(tmp_path):
    d = tmp_path / "Library" / "Fonts"
    d.mkdir(parents=True)
    (d / "HackNerdFont-Regular.ttf").write_bytes(b"")
    (d / "Arial.ttf").write_bytes(b"")
    assert "Hack Nerd Font" in fonts.nerd_fonts(tmp_path)


# --- API -------------------------------------------------------------------------


def test_overview_lists_bundled_and_active(tmp_path):
    zshrc = omp_line("$HOME/.zsh-wizard/themes/mine.omp.json") + "\n"
    c, wp = make(tmp_path, zshrc)
    wp.themes.mkdir(parents=True, exist_ok=True)
    (wp.themes / "mine.omp.json").write_text(json.dumps(SIMPLE))
    r = get(c, "/api/theme").json()
    bundled = [t["file"] for t in r["themes"]["bundled"]]
    assert {"clean-detailed.omp.json", "minimal.omp.json", "rounded-pills.omp.json", "sunset-powerline.omp.json"} <= set(bundled)
    assert r["active"]["exists"] and r["active"]["source"] == "mine" and r["active"]["writable"]
    assert r["omp"]["installed"] is False
    assert any(s["type"] == "git" for s in r["segments"])
    t = get(c, "/api/theme/load?id=active").json()
    assert t["theme"]["x_unknown"] == {"kept": [1, 2]} and t["writable"]
    assert get(c, "/api/theme/load?id=bundled:minimal.omp.json").json()["writable"] is False
    assert get(c, "/api/theme/load?id=bundled:../../.zshrc").status_code == 422


def test_save_new_then_apply_via_zshrc_change(tmp_path):
    c, wp = make(tmp_path, 'ZSH_THEME="robbyrussell"\n')
    r = post(c, "/api/theme/save", {"target": "mine", "name": "My Theme", "theme": SIMPLE}).json()
    assert r["config"] == "$HOME/.zsh-wizard/themes/My-Theme.omp.json" and r["backup"] is None
    assert post(c, "/api/theme/save", {"target": "mine", "name": "My Theme", "theme": SIMPLE}).status_code == 422
    assert post(c, "/api/theme/save", {"target": "mine", "name": "My Theme", "theme": SIMPLE,
                                       "overwrite": True}).json()["backup"]
    state = get(c, "/api/state").json()
    change = {"op": "theme.omp_set", "config": r["config"]}
    pv = post(c, "/api/preview", {"base_hash": state["base_hash"], "changes": [change]}).json()
    assert any("oh-my-posh isn't installed" in w for w in pv["warnings"])
    res = post(c, "/api/apply", {"base_hash": state["base_hash"], "changes": [change]})
    assert res.status_code == 200
    text = (tmp_path / ".zshrc").read_text()
    assert 'ZSH_THEME=""' in text and omp_line("$HOME/.zsh-wizard/themes/My-Theme.omp.json") in text
    o = get(c, "/api/theme").json()["active"]
    assert o["name"] == "My-Theme.omp.json" and o["source"] == "mine"


def test_save_active_overwrites_with_backup_but_not_bundled(tmp_path):
    other = tmp_path / "themes" / "t.omp.json"
    other.parent.mkdir()
    other.write_text(json.dumps(SIMPLE))
    c, wp = make(tmp_path, omp_line(str(other)) + "\n")
    r = post(c, "/api/theme/save", {"target": "active", "theme": dict(SIMPLE, version=9)}).json()
    assert json.loads(other.read_text())["version"] == 9 and r["backup"]
    c2, _ = make(tmp_path, omp_line(str(REPO / "assets" / "themes" / "minimal.omp.json")) + "\n")
    assert post(c2, "/api/theme/save", {"target": "active", "theme": SIMPLE}).status_code == 422


def test_save_active_never_overwrites_non_json_files(tmp_path):
    # A config path that points at something other than a .json theme (here the .zshrc itself).
    c, _ = make(tmp_path, omp_line("~/.zshrc").replace(".zshrc)", ".zshrc)") + "\n")
    before = (tmp_path / ".zshrc").read_text()
    assert post(c, "/api/theme/save", {"target": "active", "theme": SIMPLE}).status_code == 422
    assert (tmp_path / ".zshrc").read_text() == before


def test_delete_only_own_and_not_active(tmp_path):
    c, wp = make(tmp_path, omp_line("$HOME/.zsh-wizard/themes/a.omp.json") + "\n")
    for n in ("a", "b"):
        post(c, "/api/theme/save", {"target": "mine", "name": n, "theme": SIMPLE})
    assert post(c, "/api/theme/delete", {"id": "mine:a.omp.json"}).status_code == 422
    assert post(c, "/api/theme/delete", {"id": "bundled:minimal.omp.json"}).status_code == 422
    r = post(c, "/api/theme/delete", {"id": "mine:b.omp.json"})
    assert r.status_code == 200 and not (wp.themes / "b.omp.json").exists()
    assert list(library.backups_dir(wp).glob("*b.omp.json"))


def test_render_needs_oh_my_posh(tmp_path):
    c, _ = make(tmp_path)
    assert post(c, "/api/theme/render", {"theme": SIMPLE}).status_code == 422


def test_render_with_fake_runner_strips_zsh_escapes(tmp_path):
    wp = WizardPaths(tmp_path / "w")
    calls = []

    def run(args, env):
        calls.append((args, env))
        return subprocess.CompletedProcess(args, 0, b"%{\x1b[31m%}100%% ok%{\x1b[0m%}", b"")

    out = render.render(SIMPLE, "omp", wp, {"PATH": "/bin", "SECRET_TOKEN": "x"}, 80, git="", run=run)
    assert out["primary"] == "\x1b[31m100% ok\x1b[0m"
    args, env = calls[0]
    assert args[:3] == ["omp", "print", "primary"] and "SECRET_TOKEN" not in env
    assert env["HOME"] == str(wp.cache / "theme-preview")
    assert not list((wp.cache / "theme-preview").glob("draft-*"))  # temp theme removed


@pytest.mark.skipif(OMP is None, reason="oh-my-posh not installed")
def test_real_render_shows_sample_project_and_never_runs_commands(tmp_path):
    marker = tmp_path / "ran"
    theme = {"version": 3, "blocks": [{"type": "prompt", "alignment": "left", "segments": [
        {"type": "path", "style": "plain", "template": "{{ .Path }} ", "properties": {"style": "full"}},
        {"type": "command", "style": "plain", "template": "{{ .Output }}",
         "properties": {"shell": "sh", "command": f"touch {marker}; echo RAN"}}]}]}
    c, _ = make(tmp_path, has_omp=True)
    r = post(c, "/api/theme/render", {"theme": theme, "width": 80})
    assert r.status_code == 200, r.text
    out = r.json()["primary"]
    assert "~/my-project" in out and "RAN" not in out and not marker.exists()


@pytest.mark.parametrize("f", sorted((REPO / "assets" / "themes").glob("*.omp.json")), ids=lambda p: p.name)
def test_bundled_themes_are_valid_and_have_their_glyphs(f):
    t = library.load(f)
    for b in t["blocks"]:
        for s in b["segments"]:
            if s.get("style") == "powerline":
                assert s.get("powerline_symbol"), (f.name, s["type"])
            if s.get("style") == "diamond":
                assert s.get("trailing_diamond"), (f.name, s["type"])


def test_segment_catalog_defaults_are_valid():
    cat = json.loads((REPO / "assets" / "catalog" / "omp-segments.json").read_text())["segments"]
    assert len({c["type"] for c in cat}) == len(cat)
    library.check({"blocks": [{"segments": [c["segment"] for c in cat]}]})
    for c in cat:
        assert c["icon"] and c["desc"] and c["segment"]["type"] == c["type"]
        if c["segment"].get("style") == "powerline":
            assert c["segment"]["powerline_symbol"]
