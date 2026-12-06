import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wizard.claude import connection as conn
from wizard.claude import settings as cs
from wizard.paths import WizardPaths
from wizard.plugins.net import FetchError
from wizard.server.app import create_app
from wizard.zshrc.parser import parse

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent
CAT = conn.load_catalog(REPO)


def P(text):
    return parse(text.encode())


# --- catalog ---------------------------------------------------------------------------

def test_every_secret_field_is_a_secret_name_for_the_editor():
    # The editor puts a variable in the secrets file only if is_secret_name says so.
    from wizard.zshrc.parser import is_secret_name
    assert conn.secret_names_of(CAT) and all(is_secret_name(n) for n in conn.secret_names_of(CAT))
    assert is_secret_name("AWS_SECRET_ACCESS_KEY") and not is_secret_name("AWS_PROFILE")


def test_catalog_uses_documented_variable_names():
    names = set(conn.managed_names(CAT))
    assert {"ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK", "AWS_REGION", "AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX", "ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION", "CLAUDE_CODE_USE_FOUNDRY",
            "ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY",
            "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL"} == names
    assert [m["id"] for m in CAT["permission_modes"]] == ["default", "acceptEdits", "plan", "auto"]


# --- current ----------------------------------------------------------------------------

def test_current_account_by_default():
    c = conn.current(CAT, P("alias a=b\n"), [], {})
    assert c == {"method": "account", "conflict": False, "vars": {}}


def test_current_foundry_from_zshrc_and_secrets():
    c = conn.current(CAT, P("export CLAUDE_CODE_USE_FOUNDRY=1\nexport ANTHROPIC_FOUNDRY_RESOURCE=res\n"),
                     ["ANTHROPIC_FOUNDRY_API_KEY"], {})
    assert c["method"] == "foundry"
    assert c["vars"]["ANTHROPIC_FOUNDRY_RESOURCE"] == {"where": ["zshrc"], "value": "res"}
    assert c["vars"]["ANTHROPIC_FOUNDRY_API_KEY"] == {"where": ["secrets"]}


def test_current_never_returns_secret_values():
    c = conn.current(CAT, P("export ANTHROPIC_API_KEY=sk-ant-plain\n"), [], {"AWS_BEARER_TOKEN_BEDROCK": "x"})
    assert c["method"] == "api_key"
    assert "sk-ant-plain" not in json.dumps(c) and '"x"' not in json.dumps(c)


def test_current_notes_lines_it_cannot_edit_and_settings_env():
    text = 'if true; then\n  export CLAUDE_CODE_USE_VERTEX=1\nfi\n'
    c = conn.current(CAT, P(text), [], {"CLOUD_ML_REGION": "us-east5"})
    assert c["vars"]["CLAUDE_CODE_USE_VERTEX"]["where"] == ["other"]
    assert c["method"] == "vertex"
    assert c["vars"]["CLOUD_ML_REGION"] == {"where": ["claude_settings"], "value": "us-east5"}


def test_current_flags_two_providers():
    c = conn.current(CAT, P("export CLAUDE_CODE_USE_BEDROCK=1\nexport CLAUDE_CODE_USE_VERTEX=1\n"), [], {})
    assert c["conflict"]


# --- plan -------------------------------------------------------------------------------

def test_plan_switch_api_key_to_foundry_removes_old_vars():
    p = P("export ANTHROPIC_API_KEY=old\nexport AWS_REGION=eu-west-1\n")
    ops = conn.plan(CAT, p, [], "foundry", {"ANTHROPIC_FOUNDRY_RESOURCE": "my-res", "ANTHROPIC_FOUNDRY_API_KEY": "k"})
    assert ops == [
        {"op": "env.set", "name": "CLAUDE_CODE_USE_FOUNDRY", "value": "1"},
        {"op": "env.set", "name": "ANTHROPIC_FOUNDRY_RESOURCE", "value": "my-res"},
        {"op": "env.set", "name": "ANTHROPIC_FOUNDRY_API_KEY", "value": "k"},
        {"op": "env.remove", "name": "ANTHROPIC_API_KEY"},
        {"op": "env.remove", "name": "AWS_REGION"},
    ]


def test_plan_keeps_saved_secret_when_left_empty():
    p = P("export CLAUDE_CODE_USE_FOUNDRY=1\nexport ANTHROPIC_FOUNDRY_RESOURCE=r\n")
    ops = conn.plan(CAT, p, ["ANTHROPIC_FOUNDRY_API_KEY"], "foundry", {"ANTHROPIC_FOUNDRY_RESOURCE": "r"})
    assert ops == []


def test_plan_back_to_account_removes_everything_it_can():
    p = P("export CLAUDE_CODE_USE_VERTEX=1\nexport CLOUD_ML_REGION=global\n")
    ops = conn.plan(CAT, p, ["ANTHROPIC_API_KEY"], "account", {})
    assert {o["name"] for o in ops} == {"CLAUDE_CODE_USE_VERTEX", "CLOUD_ML_REGION", "ANTHROPIC_API_KEY"}
    assert all(o["op"] == "env.remove" for o in ops)


@pytest.mark.parametrize("method,values,msg", [
    ("nope", {}, "Choose"),
    ("api_key", {}, "needs API key"),
    ("vertex", {"CLOUD_ML_REGION": "global"}, "needs Project ID"),
    ("foundry", {}, "needs Resource name or"),
    ("foundry", {"ANTHROPIC_FOUNDRY_RESOURCE": "a", "ANTHROPIC_FOUNDRY_BASE_URL": "https://x"}, "only one"),
    ("foundry", {"ANTHROPIC_FOUNDRY_RESOURCE": "https://x.services.ai.azure.com"}, "not a URL"),
    ("foundry", {"ANTHROPIC_FOUNDRY_BASE_URL": "http://x"}, "https://"),
    ("api_key", {"ANTHROPIC_API_KEY": "a\nb"}, "line breaks"),
    ("account", {"ANTHROPIC_API_KEY": "x"}, "isn't used"),
    ("bedrock", {"AWS_REGION": 3}, "Invalid"),
])
def test_plan_rejects(method, values, msg):
    with pytest.raises(conn.ConnectionError_, match=msg):
        conn.plan(CAT, P(""), [], method, values)


def test_plan_bedrock_with_pins():
    ops = conn.plan(CAT, P(""), [], "bedrock", {"AWS_REGION": "us-east-1", "ANTHROPIC_DEFAULT_OPUS_MODEL": "us.anthropic.claude-opus-4-8"})
    assert [o["name"] for o in ops] == ["CLAUDE_CODE_USE_BEDROCK", "AWS_REGION", "ANTHROPIC_DEFAULT_OPUS_MODEL"]


# --- settings.json ----------------------------------------------------------------------

def test_settings_path_respects_config_dir():
    assert cs.settings_path(Path("/h"), {}) == Path("/h/.claude/settings.json")
    assert cs.settings_path(Path("/h"), {"CLAUDE_CONFIG_DIR": "/cfg"}) == Path("/cfg/settings.json")


def test_apply_merges_and_keeps_unknown_keys():
    data = {"theme": "dark", "permissions": {"allow": ["Bash(ls)"], "deny": ["Read(./secret)"]}, "env": {"A": "1"}}
    out = cs.apply(data, {"model": "claude-sonnet-5", "default_mode": "plan", "protect_env": True}, CAT)
    assert out["theme"] == "dark" and out["env"] == {"A": "1"}
    assert out["permissions"] == {"allow": ["Bash(ls)"], "deny": ["Read(./secret)", "Read(./.env)", "Read(./.env.*)"],
                                  "defaultMode": "plan"}
    assert data["permissions"]["deny"] == ["Read(./secret)"]  # input not mutated
    back = cs.apply(out, {"model": "", "default_mode": "", "protect_env": False}, CAT)
    assert back == data


def test_apply_new_file_gets_schema():
    out = cs.apply({}, {"model": "opus"}, CAT)
    assert out == {"$schema": cs.SCHEMA, "model": "opus"}


@pytest.mark.parametrize("changes", [{"model": "a b"}, {"model": 1}, {"default_mode": "bypassPermissions"},
                                     {"protect_env": "yes"}])
def test_apply_rejects(changes):
    with pytest.raises(cs.SettingsError):
        cs.apply({}, changes, CAT)


def test_masked_text_hides_env_values():
    t = cs.masked_text({"env": {"ANTHROPIC_API_KEY": "sk-secret"}, "apiKeyHelper": "/bin/get-key"})
    assert "sk-secret" not in t and "/bin/get-key" not in t and "ANTHROPIC_API_KEY" in t


def test_save_backs_up_and_checks_hash(tmp_path):
    wp = WizardPaths(tmp_path / ".zsh-wizard")
    f = tmp_path / ".claude" / "settings.json"
    f.parent.mkdir()
    f.write_text('{"theme": "dark"}')
    f.chmod(0o640)
    st = cs.read(f)
    with pytest.raises(cs.SettingsError, match="changed"):
        cs.save(wp, f, "stale", {"x": 1})
    bk = cs.save(wp, f, st["hash"], {"theme": "dark", "model": "opus"})
    assert json.loads(f.read_text()) == {"theme": "dark", "model": "opus"}
    assert bk.read_text() == '{"theme": "dark"}' and bk.parent.name == "claude-settings"
    assert f.stat().st_mode & 0o777 == 0o640


def test_read_invalid_json(tmp_path):
    f = tmp_path / "s.json"
    f.write_text("{nope")
    st = cs.read(f)
    assert st["exists"] and not st["valid"] and st["data"] is None


# --- API ----------------------------------------------------------------------------------

def make(tmp_path, zshrc="alias a=b\n", settings=None):
    (tmp_path / ".zshrc").write_text(zshrc)
    if settings is not None:
        (tmp_path / ".claude").mkdir()
        (tmp_path / ".claude" / "settings.json").write_text(settings)
    wp = WizardPaths(tmp_path / ".zsh-wizard")

    def no_net(url, **k):
        raise FetchError("offline")

    app = create_app(TOKEN, PORT, wp, tmp_path, {"ZDOTDIR": str(tmp_path), "PATH": "/usr/bin:/bin"}, REPO,
                     zsh_check=lambda p: (True, ""), zsh_probe=lambda: None, fetch=no_net,
                     which=lambda n: "/usr/local/bin/claude" if n == "claude" else None)
    return TestClient(app, base_url=f"http://127.0.0.1:{PORT}"), wp


def test_api_overview(tmp_path):
    c, _ = make(tmp_path, "export CLAUDE_CODE_USE_BEDROCK=1\nexport AWS_REGION=us-east-1\n",
                '{"model": "opus", "env": {"AWS_BEARER_TOKEN_BEDROCK": "tok-secret"}}')
    d = c.get("/api/claude", headers=H).json()
    assert d["installed"] == "/usr/local/bin/claude"
    assert d["connection"]["method"] == "bedrock"
    assert d["settings"]["summary"]["model"] == "opus" and d["settings"]["path"] == "~/.claude/settings.json"
    assert "tok-secret" not in json.dumps(d)


def test_api_connection_then_apply_puts_key_in_secrets(tmp_path):
    c, wp = make(tmp_path)
    r = c.post("/api/claude/connection", headers=H, json={"method": "api_key", "values": {"ANTHROPIC_API_KEY": "sk-ant-x"}})
    changes = r.json()["changes"]
    st = c.get("/api/state", headers=H).json()
    r = c.post("/api/apply", headers=H, json={"base_hash": st["base_hash"], "changes": changes})
    assert r.status_code == 200, r.text
    assert "sk-ant-x" not in (tmp_path / ".zshrc").read_text()
    assert "sk-ant-x" in wp.secrets_file.read_text()
    assert c.get("/api/claude", headers=H).json()["connection"]["method"] == "api_key"


def test_api_connection_error(tmp_path):
    c, _ = make(tmp_path)
    r = c.post("/api/claude/connection", headers=H, json={"method": "vertex", "values": {}})
    assert r.status_code == 422 and "Project ID" in r.json()["detail"]


def test_api_settings_preview_and_save(tmp_path):
    c, wp = make(tmp_path, settings='{"theme": "dark"}')
    d = c.get("/api/claude", headers=H).json()
    r = c.post("/api/claude/settings/preview", headers=H, json={"changes": {"default_mode": "acceptEdits"}}).json()
    assert r["changed"] and '+    "defaultMode": "acceptEdits"' in r["diff"]
    r = c.post("/api/claude/settings/save", headers=H, json={"changes": {"default_mode": "acceptEdits"},
                                                               "base_hash": d["settings"]["hash"]})
    assert r.status_code == 200 and r.json()["backup"].startswith("~/.zsh-wizard/backups/claude-settings/")
    saved = json.loads((tmp_path / ".claude" / "settings.json").read_text())
    assert saved == {"theme": "dark", "permissions": {"defaultMode": "acceptEdits"}}
    # The backup isn't listed (or restorable) as a .zshrc backup.
    assert all("settings" not in b["id"] for b in c.get("/api/backups", headers=H).json())
    r = c.post("/api/claude/settings/save", headers=H, json={"changes": {"model": "opus"}, "base_hash": "old"})
    assert r.status_code == 409


def test_api_settings_refuses_invalid_json(tmp_path):
    c, _ = make(tmp_path, settings="{broken")
    r = c.post("/api/claude/settings/preview", headers=H, json={"changes": {"model": "opus"}})
    assert r.status_code == 422 and "isn't valid JSON" in r.json()["detail"]
    assert (tmp_path / ".claude" / "settings.json").read_text() == "{broken"
