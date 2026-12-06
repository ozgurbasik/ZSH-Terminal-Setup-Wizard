import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wizard.paths import WizardPaths
from wizard.server.app import create_app
from wizard.storage import file_hash

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent
SECRET = "sk-abcdefgh9999"
ADD_ALIAS = {"op": "alias.set", "name": "gs", "value": "git status"}

_BODIES = []


def ok_check(p):
    return True, ""


def make(tmp_path, zshrc=True, check=ok_check):
    wp = WizardPaths(tmp_path / ".zsh-wizard")
    if zshrc:
        (tmp_path / ".zshrc").write_text(f'export ANTHROPIC_API_KEY="{SECRET}"\nalias ll=\'ls -l\'\n')
    (tmp_path / ".zprofile").write_text('export PATH="$HOME/zp:$PATH"\n')
    app = create_app(TOKEN, PORT, wp, tmp_path, {"ZDOTDIR": str(tmp_path)}, REPO,
                     zsh_check=check, zsh_probe=lambda: None)
    c = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    c.tmp = tmp_path
    return c, wp


class Rec:
    """Wraps a client so every response body is recorded for the secret scan."""

    def __init__(self, c):
        self.c = c

    def _rec(self, r):
        _BODIES.append(r.text)
        return r

    def get(self, *a, **k):
        return self._rec(self.c.get(*a, **k))

    def post(self, *a, **k):
        return self._rec(self.c.post(*a, **k))


@pytest.fixture
def client(tmp_path):
    c, wp = make(tmp_path)
    c.tmp = tmp_path
    return c


def rec(c):
    r = Rec(c)
    r.tmp = c.tmp
    return r


def state(c):
    return c.get("/api/state", headers=H).json()


def post(c, url, body=None):
    return c.post(url, headers=H, json=body if body is not None else {})


def test_api_requires_token(client):
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/state", headers={"X-Wizard-Token": "nope"}).status_code == 401


def test_bad_host_rejected(client):
    assert client.get("/", headers={"host": "evil.com"}).status_code == 403
    assert client.get("/static/index.html", headers={"host": "evil.com"}).status_code == 403
    assert client.get("/api/state", headers={**H, "host": "evil.com"}).status_code == 403
    assert client.get("/", headers={"host": "127.0.0.1:1"}).status_code == 403
    assert client.get("/", headers={"host": "localhost:%d" % PORT}).status_code == 200


def test_index_served_without_token(client):
    assert '<div id="app">' in client.get("/").text
    assert client.get("/static/index.html").status_code == 200


def test_state_masks_secrets(client):
    c = rec(client)
    body = c.get("/api/state", headers=H).text
    assert "sk-abcdefgh" not in body and "••••9999" in body


def test_state_lists_secrets_file_entries_masked(client, tmp_path):
    c = rec(client)
    post(c, "/api/apply", {"base_hash": state(c)["base_hash"], "changes": [
        {"op": "env.set", "name": "OPENAI_API_KEY", "value": "sk-zzzzzzzz1234"}]})
    s = state(c)
    ents = [e for e in s["env_vars"] if e["location"] == "secrets"]
    assert ents and all(e["value"] == "••••" for e in ents)


def test_preview_then_apply_round_trip(client):
    c = rec(client)
    s = state(c)
    body = {"base_hash": s["base_hash"], "changes": [ADD_ALIAS]}
    r = post(c, "/api/preview", body)
    assert "+alias gs='git status'" in r.json()["diff"]
    a = post(c, "/api/apply", body).json()
    assert a["backup_id"] and any(x["name"] == "gs" for x in a["state"]["aliases"])
    assert "alias gs" in (client.tmp / ".zshrc").read_text()
    assert any(b["id"] == a["backup_id"] for b in c.get("/api/backups", headers=H).json())


def test_missing_zshrc_preview_and_apply(tmp_path):
    c, _ = make(tmp_path, zshrc=False)
    c.tmp = tmp_path
    c = rec(c)
    s = state(c)
    assert s["zshrc"]["exists"] is False
    assert s["base_hash"] == file_hash(b"")
    body = {"base_hash": s["base_hash"], "changes": [ADD_ALIAS]}
    assert post(c, "/api/preview", body).status_code == 200
    a = post(c, "/api/apply", body)
    assert a.status_code == 200
    assert "alias gs" in (tmp_path / ".zshrc").read_text()


def test_login_file_paths_are_read_only(client):
    s = state(client)
    assert s["login_path_entries"][0]["file"].endswith(".zprofile")
    assert all(e["value"] != "$HOME/zp" for e in s["path_entries"])


def test_apply_stale_hash_409(client):
    s = state(client)
    (client.tmp / ".zshrc").write_text("# external\n")
    r = post(client, "/api/apply", {"base_hash": s["base_hash"], "changes": [ADD_ALIAS]})
    assert r.status_code == 409
    assert (client.tmp / ".zshrc").read_text() == "# external\n"
    r = post(client, "/api/preview", {"base_hash": s["base_hash"], "changes": []})
    assert r.status_code == 409 and r.json() == {"detail": "stale"}


def test_apply_verify_failure_422_keeps_file(tmp_path):
    c, _ = make(tmp_path, check=lambda p: (False, "boom"))
    before = (tmp_path / ".zshrc").read_text()
    r = post(c, "/api/apply", {"base_hash": state(c)["base_hash"], "changes": [ADD_ALIAS]})
    assert r.status_code == 422
    assert r.json()["detail"] == "zsh syntax check failed — nothing was changed"
    assert "boom" in r.json()["stderr"]
    assert (tmp_path / ".zshrc").read_text() == before


def test_change_error_422_and_bad_body(client):
    h = state(client)["base_hash"]
    r = post(client, "/api/preview", {"base_hash": h, "changes": [{"op": "bogus"}]})
    assert r.status_code == 422 and r.json()["detail"]
    assert post(client, "/api/preview", {"base_hash": h, "changes": "x"}).status_code == 422
    assert post(client, "/api/preview", {"changes": []}).status_code == 422


def test_restore_round_trip_and_unknown(client):
    h = state(client)["base_hash"]
    original = (client.tmp / ".zshrc").read_text()
    a = post(client, "/api/apply", {"base_hash": h, "changes": [ADD_ALIAS]}).json()
    r = post(client, f"/api/backups/{a['backup_id']}/restore")
    assert r.status_code == 200 and "state" in r.json()
    assert (client.tmp / ".zshrc").read_text() == original
    assert post(client, "/api/backups/2020-01-01-nothing/restore").status_code == 404


def test_restore_rejects_path_traversal(client):
    assert post(client, "/api/backups/..%2Fx/restore").status_code in (404, 422)
    assert post(client, "/api/backups/..%5Cx/restore").status_code in (404, 422)


def test_path_check(client):
    (client.tmp / "zp").mkdir()
    assert post(client, "/api/path/check", {"value": "$HOME/zp"}).json() == {"exists": True}
    assert post(client, "/api/path/check", {"value": "$HOME/nope"}).json() == {"exists": False}


def test_other_text_masked(tmp_path):
    c, _ = make(tmp_path)
    (tmp_path / ".zshrc").write_text(f'GH_TOKEN={SECRET} somecmd\nexport GH_TOKEN="{SECRET}"\n')
    s = state(c)
    assert SECRET not in json.dumps(s)


def test_zz_no_raw_secret_in_any_response():
    assert _BODIES
    for b in _BODIES:
        assert SECRET not in b and "sk-zzzzzzzz1234" not in b


def test_alias_value_masked(tmp_path):
    c, _ = make(tmp_path)
    c = rec(c)
    (tmp_path / ".zshrc").write_text('alias deploy="API_TOKEN=sk-qqqqqqqq7777 ./deploy"\nalias ll=\'ls\'\n')
    s = state(c)
    assert "sk-qqqqqqqq7777" not in json.dumps(s)
    d = {a["name"]: a for a in s["aliases"]}
    assert d["deploy"]["value_masked"] is True and d["ll"]["value_masked"] is False
    assert all("value_masked" in e for e in s["env_vars"])


def test_masked_value_rejected_on_write(client):
    h = state(client)["base_hash"]
    for ch in ({"op": "alias.set", "name": "x", "value": "A_TOKEN=••••7777 ./d"},
               {"op": "env.set", "name": "FOO", "value": "••••9999"}):
        for url in ("/api/preview", "/api/apply"):
            r = post(client, url, {"base_hash": h, "changes": [ch]})
            assert r.status_code == 422 and "hidden for safety" in r.json()["detail"]


def test_non_utf8_zshrc(tmp_path):
    c, _ = make(tmp_path)
    raw = b"# caf\xe9\nalias ll='ls'\n"
    (tmp_path / ".zshrc").write_bytes(raw)
    (tmp_path / ".zprofile").write_bytes(b'# \xff\nexport PATH="$HOME/zp:$PATH"\n')
    s = state(c)
    assert s["login_path_entries"]
    body = {"base_hash": s["base_hash"], "changes": [ADD_ALIAS]}
    assert post(c, "/api/preview", body).status_code == 200
    a = post(c, "/api/apply", body)
    assert a.status_code == 200
    out = (tmp_path / ".zshrc").read_bytes()
    assert out.startswith(raw[:raw.index(b"\n") + 1]) and b"caf\xe9" in out and b"alias gs" in out


def test_alias_names_with_dots_and_plus_via_api(tmp_path):
    c, _ = make(tmp_path, zshrc=False)
    (tmp_path / ".zshrc").write_text("alias ..='cd ..'\nalias ...='cd ../..'\nalias g+='git add'\n")
    s = state(c)
    assert [a["name"] for a in s["aliases"]] == ["..", "...", "g+"]
    r = post(c, "/api/apply", {"base_hash": s["base_hash"], "changes": [
        {"op": "alias.set", "name": "..", "value": "cd ../"},
        {"op": "alias.remove", "name": "..."},
        {"op": "alias.set", "name": "g+", "value": "git add -p"}]})
    assert r.status_code == 200, r.text
    assert (tmp_path / ".zshrc").read_text() == "alias ..='cd ../'\nalias g+='git add -p'\n"


def test_path_exists_null_for_variables(tmp_path):
    c, _ = make(tmp_path, zshrc=False)
    (tmp_path / ".zshrc").write_text('export PATH="$BUN_INSTALL/bin:$HOME/nope:$PATH"\n')
    s = state(c)
    assert [e["exists"] for e in s["path_entries"]] == [None, False]
    assert post(c, "/api/path/check", {"value": "$GOPATH/bin"}).json() == {"exists": None}


SOURCE_LINE = '[ -f "$HOME/.zsh-wizard/config/secrets.zsh" ] && source "$HOME/.zsh-wizard/config/secrets.zsh"\n'
SECRETS_HEAD = "# Managed by ZSH Terminal Setup Wizard. Do not share this file.\n"


def _with_secrets(tmp_path, check=ok_check, secrets_text=None):
    c, wp = make(tmp_path, zshrc=False, check=check)
    (tmp_path / ".zshrc").write_text("# >>> zsh-wizard >>>\n" + SOURCE_LINE + "# <<< zsh-wizard <<<\n")
    if secrets_text is not None:
        wp.secrets_file.parent.mkdir(parents=True, exist_ok=True)
        wp.secrets_file.write_text(secrets_text)
        wp.secrets_file.chmod(0o600)
    return c, wp


def test_preview_lists_secret_file_changes_without_values(tmp_path):
    c, wp = _with_secrets(tmp_path, secrets_text=SECRETS_HEAD + 'export OLD_KEY="sk-oldoldold5555"\n')
    h = state(c)["base_hash"]
    r = post(c, "/api/preview", {"base_hash": h, "changes": [
        {"op": "env.set", "name": "ANTHROPIC_API_KEY", "value": "sk-newnewnew6666"},
        {"op": "env.remove", "name": "OLD_KEY"},
        {"op": "env.remove", "name": "NEVER_THERE_KEY"}]})
    assert r.status_code == 200
    j = r.json()
    assert j["diff"] == ""  # only the secrets file changes
    (f,) = j["other_files"]
    assert f["path"] == "~/.zsh-wizard/config/secrets.zsh"
    assert f["changes"] == [{"name": "ANTHROPIC_API_KEY", "action": "set"},
                            {"name": "OLD_KEY", "action": "delete"}]
    assert "sk-newnewnew6666" not in r.text and "6666" not in r.text
    r = post(c, "/api/preview", {"base_hash": h, "changes": [ADD_ALIAS]})
    assert r.json()["other_files"] == []


def test_apply_failure_restores_secrets_file(tmp_path):
    before = SECRETS_HEAD + "# hand note\n" + 'export OLD_KEY="sk-oldoldold5555"\n'
    c, wp = _with_secrets(tmp_path, check=lambda p: (False, "boom"), secrets_text=before)
    zbefore = (tmp_path / ".zshrc").read_bytes()
    r = post(c, "/api/apply", {"base_hash": state(c)["base_hash"], "changes": [
        {"op": "env.set", "name": "NEW_KEY", "value": "sk-newnewnew6666"}, ADD_ALIAS]})
    assert r.status_code == 422
    assert wp.secrets_file.read_text() == before
    assert oct(wp.secrets_file.stat().st_mode & 0o777) == "0o600"
    assert (tmp_path / ".zshrc").read_bytes() == zbefore


def test_apply_failure_removes_secrets_file_it_created(tmp_path):
    c, wp = _with_secrets(tmp_path, check=lambda p: (False, "boom"))
    r = post(c, "/api/apply", {"base_hash": state(c)["base_hash"], "changes": [
        {"op": "env.set", "name": "NEW_KEY", "value": "sk-newnewnew6666"}, ADD_ALIAS]})
    assert r.status_code == 422
    assert not wp.secrets_file.exists()


def test_apply_unexpected_error_restores_secrets_file(tmp_path):
    def broken(p):
        raise OSError("disk on fire")

    before = SECRETS_HEAD + 'export OLD_KEY="sk-oldoldold5555"\n'
    c, wp = _with_secrets(tmp_path, check=broken, secrets_text=before)
    zbefore = (tmp_path / ".zshrc").read_bytes()
    r = post(c, "/api/apply", {"base_hash": state(c)["base_hash"], "changes": [
        {"op": "env.set", "name": "NEW_KEY", "value": "sk-newnewnew6666"}, ADD_ALIAS]})
    assert r.status_code == 500 and r.json()["detail"]
    assert wp.secrets_file.read_text() == before
    assert (tmp_path / ".zshrc").read_bytes() == zbefore


def test_apply_success_backs_up_secrets_file(tmp_path):
    before = SECRETS_HEAD + 'export OLD_KEY="sk-oldoldold5555"\n'
    c, wp = _with_secrets(tmp_path, secrets_text=before)
    r = post(c, "/api/apply", {"base_hash": state(c)["base_hash"], "changes": [
        {"op": "env.set", "name": "NEW_KEY", "value": "sk-newnewnew6666"}]})
    assert r.status_code == 200, r.text
    assert "sk-newnewnew6666" not in r.text
    assert 'export NEW_KEY="sk-newnewnew6666"' in wp.secrets_file.read_text()
    backups = [p for p in wp.backups.iterdir() if p.name.endswith("-secrets")]
    assert len(backups) == 1
    assert backups[0].read_text() == before
    assert oct(backups[0].stat().st_mode & 0o777) == "0o600"
    # a secrets backup must never be restored over .zshrc
    zbefore = (tmp_path / ".zshrc").read_bytes()
    rr = post(c, f"/api/backups/{backups[0].name}/restore")
    assert rr.status_code == 422 and "secrets file" in rr.json()["detail"]
    assert (tmp_path / ".zshrc").read_bytes() == zbefore


def test_apply_rollback_secrets_failure_is_json_500(tmp_path, monkeypatch):
    import wizard.server.api as api_mod

    def broken_restore(paths, snapshot):
        raise OSError(13, "Permission denied")

    before = SECRETS_HEAD + 'export OLD_KEY="sk-oldoldold5555"\n'
    c, wp = _with_secrets(tmp_path, check=lambda p: (False, "boom"), secrets_text=before)
    monkeypatch.setattr(api_mod, "restore_secrets", broken_restore)
    r = post(c, "/api/apply", {"base_hash": state(c)["base_hash"], "changes": [
        {"op": "env.set", "name": "NEW_KEY", "value": "sk-newnewnew6666"}, ADD_ALIAS]})
    assert r.status_code == 500
    d = r.json()["detail"]
    assert "secrets" in d and "backups" in d
    assert "sk-newnewnew6666" not in r.text
