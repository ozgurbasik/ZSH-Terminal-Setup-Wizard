import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wizard.art import giphy, textart
from wizard.art.library import sniff
from wizard.paths import WizardPaths
from wizard.plugins.net import FetchError
from wizard.server.app import create_app

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent
GIF = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
ART = '[ -f "$HOME/.zsh-wizard/scripts/startup-art.zsh" ] && source "$HOME/.zsh-wizard/scripts/startup-art.zsh"'


def make(tmp_path, zshrc="alias a=b\n", fetch=None, env=None):
    (tmp_path / ".zshrc").write_text(zshrc)
    wp = WizardPaths(tmp_path / ".zsh-wizard")

    def no_net(url, **k):
        raise FetchError("offline")

    app = create_app(TOKEN, PORT, wp, tmp_path, {"ZDOTDIR": str(tmp_path), **(env or {})}, REPO,
                     zsh_check=lambda p: (True, ""), zsh_probe=lambda: None, fetch=fetch or no_net)
    return TestClient(app, base_url=f"http://127.0.0.1:{PORT}"), wp


def get(c, u):
    return c.get(u, headers=H)


def post(c, u, body=None, raw=None):
    if raw is not None:
        return c.post(u, headers=H, content=raw)
    return c.post(u, headers=H, json=body)


def test_sniff():
    assert sniff(GIF) == "gif" and sniff(PNG) == "png" and sniff(b"\xff\xd8\xff\xe0") == "jpg"
    assert sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp" and sniff(b"<html>") is None


def test_upload_sorts_by_content_and_sanitizes_name(tmp_path):
    c, wp = make(tmp_path)
    r = post(c, "/api/art/upload?kind=image&name=../../evil name!.png", raw=GIF)
    assert r.status_code == 200 and r.json() == {"kind": "gif", "name": "evil name.gif"}
    assert (wp.art_gifs / "evil name.gif").read_bytes() == GIF
    r = post(c, "/api/art/upload?kind=gif&name=evil name.gif", raw=GIF)
    assert r.json()["name"] == "evil name-2.gif"
    r = post(c, "/api/art/upload?kind=gif&name=page.html", raw=b"<html><script>")
    assert r.status_code == 422
    r = post(c, "/api/art/upload?kind=text&name=hi.txt", raw="héllo ✦\n".encode())
    assert r.json() == {"kind": "text", "name": "hi.txt"}
    r = post(c, "/api/art/upload?kind=text&name=bin.txt", raw=b"a\x00b")
    assert r.status_code == 422


def test_listing_and_file_serving(tmp_path):
    c, wp = make(tmp_path)
    post(c, "/api/art/upload?kind=gif&name=a.gif", raw=GIF)
    ov = get(c, "/api/art").json()
    assert [x["name"] for x in ov["library"]["gif"]] == ["a.gif"]
    r = get(c, "/api/art/file?kind=gif&name=a.gif")
    assert r.status_code == 200 and r.content == GIF and r.headers["content-type"] == "image/gif"
    for bad in ("../a.gif", "A.GIF", "a.gif/", ""):
        assert get(c, f"/api/art/file?kind=gif&name={bad}").status_code == 404
    assert get(c, "/api/art/file?kind=../config&name=secrets.zsh").status_code == 404
    os.symlink(tmp_path / ".zshrc", wp.art_text / "link.txt")
    assert get(c, "/api/art/file?kind=text&name=link.txt").status_code == 404


def test_settings_write_config_and_script(tmp_path):
    c, wp = make(tmp_path)
    assert post(c, "/api/art/upload?kind=gif&name=it's.gif", raw=GIF).json()["name"] == "it-s.gif"
    r = post(c, "/api/art/settings", {"kind": "gif", "file": "it-s.gif", "when": "login", "size": 50, "duration": 2})
    assert r.status_code == 200, r.text
    z = (wp.config / "art.zsh").read_text()
    assert "ZW_ART_FILE=\"$HOME\"/'.zsh-wizard/art/gifs/it-s.gif'\n" in z
    assert "ZW_ART_WHEN='login'" in z and "ZW_ART_SIZE='50'" in z
    assert (wp.scripts / "startup-art.zsh").read_bytes() == (REPO / "assets/startup-art.zsh").read_bytes()
    for bad in ({"kind": "gif", "file": "nope.gif"}, {"kind": "video", "file": ""}, {"kind": "gif", "file": ""},
                {"kind": "gif", "file": "it-s.gif", "when": "sometimes"}, {"kind": "gif", "file": "it-s.gif", "size": -1}):
        assert post(c, "/api/art/settings", bad).status_code == 422, bad


def test_enable_via_zshrc_change_and_existing_line_import(tmp_path):
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "tornado.gif").write_bytes(GIF)
    c, wp = make(tmp_path, zshrc='export ZSH=x\nchafa --duration=3 $HOME/art/tornado.gif\n')
    ov = get(c, "/api/art").json()
    assert ov["enabled"] is False
    assert ov["existing"] == [{"index": 1, "text": "chafa --duration=3 $HOME/art/tornado.gif",
                               "file": "tornado.gif", "file_exists": True}]
    r = post(c, "/api/art/import", {"index": 1})
    assert r.json() == {"kind": "gif", "name": "tornado.gif"}
    st = get(c, "/api/state").json()
    r = post(c, "/api/apply", {"base_hash": st["base_hash"], "changes": [{"op": "startup_art.on", "replace": [1]}]})
    assert r.status_code == 200, r.text
    text = (tmp_path / ".zshrc").read_text()
    assert ART in text and "# [zsh-wizard: replaced by startup art] chafa" in text
    ov = get(c, "/api/art").json()
    assert ov["enabled"] is True and ov["existing"] == []
    assert all(ART not in o["text"] for o in get(c, "/api/state").json()["other"])


def test_delete_refuses_current_art(tmp_path):
    c, wp = make(tmp_path)
    post(c, "/api/art/upload?kind=gif&name=a.gif", raw=GIF)
    post(c, "/api/art/upload?kind=gif&name=b.gif", raw=GIF)
    post(c, "/api/art/settings", {"kind": "gif", "file": "a.gif"})
    assert post(c, "/api/art/delete", {"kind": "gif", "name": "a.gif"}).status_code == 422
    assert post(c, "/api/art/delete", {"kind": "gif", "name": "b.gif"}).status_code == 200
    assert not (wp.art_gifs / "b.gif").exists()


def test_download_giphy_page_link_and_rejects_html(tmp_path):
    seen = []

    def fetch(url, **k):
        seen.append(url)
        return GIF if url.endswith(".gif") else b"<html>"

    c, wp = make(tmp_path, fetch=fetch)
    r = post(c, "/api/art/download", {"url": "https://giphy.com/gifs/cat-funny-AbCdEf123"})
    assert r.status_code == 200 and r.json() == {"kind": "gif", "name": "giphy-AbCdEf123.gif"}
    assert seen[-1] == "https://i.giphy.com/AbCdEf123.gif"
    r = post(c, "/api/art/download", {"url": "https://example.com/page"})
    assert r.status_code == 422 and "direct link" in r.json()["detail"]
    assert post(c, "/api/art/download", {"url": "http://x/a.gif"}).status_code == 422
    assert post(c, "/api/art/download", {"url": "file:///etc/passwd"}).status_code == 422


def test_text_banner_render_and_save(tmp_path):
    c, wp = make(tmp_path)
    r = post(c, "/api/art/text", {"text": "hi", "font": "standard", "color": "rainbow"}).json()
    assert "\x1b[38;5;" in r["art"] and "name" not in r
    r = post(c, "/api/art/text", {"text": "hi", "font": "standard", "save": True}).json()
    assert r["kind"] == "text" and (wp.art_text / r["name"]).read_text().startswith(" _")
    assert post(c, "/api/art/text", {"text": "", "font": "standard"}).status_code == 422
    assert post(c, "/api/art/text", {"text": "x", "font": "../evil"}).status_code == 422


def test_textart_plain():
    out = textart.render("ab", "standard", "none")
    assert "\x1b" not in out and out.endswith("\n")


def test_giphy_key_stored_as_secret_and_search(tmp_path):
    key = "A" * 32

    def fetch(url, **k):
        assert key in url and "q=cats" in url
        return json.dumps({"data": [
            {"id": "x1", "title": "Cat", "images": {"fixed_width_small": {"url": "https://media2.giphy.com/media/x1/100w.gif"},
                                                     "downsized": {"url": "https://media2.giphy.com/media/x1/giphy.gif"}}},
            {"id": "evil", "images": {"fixed_width_small": {"url": "https://evil.com/a.gif"}, "downsized": {"url": "https://evil.com/a.gif"}}},
        ], "pagination": {"total_count": 1}}).encode()

    c, wp = make(tmp_path, fetch=fetch)
    assert get(c, "/api/art/giphy/search?q=cats").status_code == 422
    assert post(c, "/api/art/giphy/key", {"key": "short"}).status_code == 422
    r = post(c, "/api/art/giphy/key", {"key": key})
    assert r.json() == {"giphy_key": True}
    assert oct(wp.secrets_file.stat().st_mode & 0o777) == "0o600"
    assert get(c, "/api/art").json()["giphy_key"] is True
    r = get(c, "/api/art/giphy/search?q=cats")
    assert r.status_code == 200
    assert [i["id"] for i in r.json()["items"]] == ["x1"]
    assert key not in r.text


def test_giphy_errors_never_echo_key(tmp_path):
    key = "B" * 32

    def fetch(url, **k):
        raise FetchError(f"HTTP Error 403: Forbidden for {url}")

    c, wp = make(tmp_path, fetch=fetch)
    post(c, "/api/art/giphy/key", {"key": key})
    r = get(c, "/api/art/giphy/search?q=x")
    assert r.status_code == 502 and key not in r.text and "rejected" in r.json()["detail"]


def test_terminal_info(tmp_path):
    c, _ = make(tmp_path, env={"TERM_PROGRAM": "iTerm.app"})
    assert get(c, "/api/art").json()["terminal"]["quality"] == "full"


ZSH = shutil.which("zsh")


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
@pytest.mark.parametrize("when,env,shows", [
    ("new", {}, True),
    ("new", {"SSH_CONNECTION": "1 2 3 4"}, False),
    ("new", {"TERM_PROGRAM": "vscode"}, False),
    ("always", {"TERM_PROGRAM": "vscode"}, True),
    ("off", {}, False),
])
def test_startup_script_rules(tmp_path, when, env, shows):
    c, wp = make(tmp_path)
    post(c, "/api/art/text", {"text": "hey", "font": "standard", "save": True, "name": "banner"})
    assert post(c, "/api/art/settings", {"kind": "text", "file": "banner.txt", "when": when}).status_code == 200
    base = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TERM": "xterm"}
    r = subprocess.run([ZSH, "-f", "-i", "-c", f"source {ART.split('source ', 1)[1]}"],
                       env={**base, **env}, capture_output=True, text=True, timeout=20)
    banner = (wp.art_text / "banner.txt").read_text()
    assert (banner in r.stdout) is shows, r.stderr


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_startup_script_login_mode_shows_once(tmp_path):
    c, wp = make(tmp_path)
    post(c, "/api/art/text", {"text": "hey", "font": "standard", "save": True, "name": "banner"})
    post(c, "/api/art/settings", {"kind": "text", "file": "banner.txt", "when": "login"})
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TERM": "xterm", "TMPDIR": str(tmp_path)}
    run = lambda: subprocess.run([ZSH, "-f", "-i", "-c", f"source {ART.split('source ', 1)[1]}"],
                                 env=env, capture_output=True, text=True, timeout=20).stdout
    banner = (wp.art_text / "banner.txt").read_text()
    assert banner in run()
    assert (tmp_path / f"zsh-wizard-art-{os.getuid()}").exists()
    assert run() == ""


@pytest.mark.skipif(ZSH is None, reason="zsh not installed")
def test_startup_script_is_valid_zsh():
    r = subprocess.run([ZSH, "-n", str(REPO / "assets/startup-art.zsh")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_single_quote_escaping():
    from wizard.art.settings import _sq
    assert _sq("it's") == "'it'\\''s'"
