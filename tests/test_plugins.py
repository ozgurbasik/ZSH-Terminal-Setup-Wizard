import json
import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wizard.paths import WizardPaths
from wizard.plugins.community import parse_awesome
from wizard.plugins.inventory import omz_dirs, summary_from_readme
from wizard.plugins.net import FetchError
from wizard.server.app import create_app

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent

ZSHRC = 'export ZSH="$HOME/.oh-my-zsh"\nplugins=(git zsh-autosuggestions)\nsource $ZSH/oh-my-zsh.sh\n'

AWESOME = """# x
## Frameworks
- [notme](https://github.com/a/notme) - framework
## Plugins
- [zsh-foo](https://github.com/alice/zsh-foo) - Does **foo** with [bar](https://bar.dev).
- [dup](https://github.com/alice/zsh-foo) - duplicate repo
- [gitlab](https://gitlab.com/x/y) - not github
- [bad](https://github.com/evil/..) - traversal
## Completions
- [comp](https://github.com/c/comp) - completion
"""


def omz_tree(home: Path):
    z = home / ".oh-my-zsh"
    (z / "plugins" / "git").mkdir(parents=True)
    (z / "oh-my-zsh.sh").write_text("# omz\n")
    (z / "plugins" / "git" / "README.md").write_text("# git\n\nThe git plugin provides **many** [aliases](x).\n")
    (z / "plugins" / "git" / "git.plugin.zsh").write_text("")
    (z / "plugins" / "sudo").mkdir()
    c = z / "custom" / "plugins"
    (c / "example").mkdir(parents=True)
    a = c / "zsh-autosuggestions"
    (a / ".git").mkdir(parents=True)
    (a / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/zsh-users/zsh-autosuggestions.git\n')
    (a / "zsh-autosuggestions.plugin.zsh").write_text("")
    return z


class FakeGit:
    def __init__(self, ok=True, plugin_file=True, file_name=None):
        self.calls = []
        self.ok, self.plugin_file, self.file_name = ok, plugin_file, file_name

    def __call__(self, args):
        self.calls.append(args)
        dest = Path(args[-1])
        if self.ok:
            dest.mkdir(parents=True)
            name = dest.name
            if self.plugin_file:
                (dest / f"{self.file_name or name}.plugin.zsh").write_text("")
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 128, "", "fatal: repository not found\n")


def make(tmp_path, git=None, fetch=None, zshrc=ZSHRC, omz=True):
    if omz:
        omz_tree(tmp_path)
    (tmp_path / ".zshrc").write_text(zshrc)
    wp = WizardPaths(tmp_path / ".zsh-wizard")

    def no_net(url, **k):
        raise FetchError("offline")

    app = create_app(TOKEN, PORT, wp, tmp_path, {"ZDOTDIR": str(tmp_path)}, REPO,
                     zsh_check=lambda p: (True, ""), zsh_probe=lambda: None,
                     fetch=fetch or no_net, git=git or FakeGit())
    c = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    return c, wp


def get(c, url):
    return c.get(url, headers=H)


def post(c, url, body):
    return c.post(url, headers=H, json=body)


def test_parse_awesome_only_plugins_section_dedup_and_validated():
    items = parse_awesome(AWESOME)
    assert items == [{"name": "zsh-foo", "repo": "alice/zsh-foo", "url": "https://github.com/alice/zsh-foo",
                      "description": "Does foo with bar."}]


def test_summary_from_readme_skips_headings_and_badges():
    md = "# Title\n[![badge](x)](y)\n\n```sh\ncode\n```\n\nFirst *real* paragraph\ncontinues.\n\nSecond."
    assert summary_from_readme(md) == "First real paragraph continues."


def test_omz_dirs_from_zshrc_vars(tmp_path):
    omz_tree(tmp_path)
    d = omz_dirs(tmp_path, {}, {"ZSH": '"$HOME/.oh-my-zsh"'})
    assert d.installed and d.custom == tmp_path / ".oh-my-zsh" / "custom"
    d2 = omz_dirs(tmp_path, {}, {"ZSH_CUSTOM": "$ZSH/mine"})
    assert d2.custom == tmp_path / ".oh-my-zsh" / "mine"


def test_omz_missing(tmp_path):
    d = omz_dirs(tmp_path, {}, {})
    assert not d.installed and d.custom is None


def test_overview_lists_builtin_custom_and_enabled(tmp_path):
    c, _ = make(tmp_path)
    r = get(c, "/api/plugins").json()
    assert r["omz"]["installed"] is True
    assert r["enabled"] == ["git", "zsh-autosuggestions"]
    names = [b["name"] for b in r["builtin"]]
    assert names == ["git", "sudo"]
    assert r["builtin"][0]["summary"] == "The git plugin provides many aliases."
    assert [x["name"] for x in r["custom"]] == ["zsh-autosuggestions"]  # example skipped
    assert r["custom"][0]["repo"] == "zsh-users/zsh-autosuggestions"
    assert r["custom"][0]["managed"] is None
    assert any(p["name"] == "zsh-syntax-highlighting" for p in r["catalog"])


def test_plugins_set_preview_and_apply(tmp_path):
    c, _ = make(tmp_path)
    st = get(c, "/api/state").json()
    ch = [{"op": "plugins.set", "names": ["git", "zsh-autosuggestions", "sudo"]}]
    r = post(c, "/api/preview", {"base_hash": st["base_hash"], "changes": ch})
    assert r.status_code == 200 and "+plugins=(git zsh-autosuggestions sudo)" in r.json()["diff"]
    r = post(c, "/api/apply", {"base_hash": st["base_hash"], "changes": ch})
    assert r.status_code == 200
    assert "plugins=(git zsh-autosuggestions sudo)\n" in (tmp_path / ".zshrc").read_text()


def test_preview_warns_missing_order_and_conflict(tmp_path):
    c, _ = make(tmp_path)
    st = get(c, "/api/state").json()
    ch = [{"op": "plugins.set", "names": ["zsh-syntax-highlighting", "git", "nope"]}]
    w = post(c, "/api/preview", {"base_hash": st["base_hash"], "changes": ch}).json()["warnings"]
    assert any("nope" in x and "not found" in x for x in w)
    assert any("should be last" in x for x in w)
    ch = [{"op": "plugins.set", "names": ["zsh-syntax-highlighting", "fast-syntax-highlighting"]}]
    w = post(c, "/api/preview", {"base_hash": st["base_hash"], "changes": ch}).json()["warnings"]
    assert any("only one" in x for x in w)


def test_install_dry_run_shows_command(tmp_path):
    g = FakeGit()
    c, wp = make(tmp_path, git=g)
    r = post(c, "/api/plugins/install", {"name": "zsh-syntax-highlighting",
                                         "repo": "zsh-users/zsh-syntax-highlighting", "dry_run": True})
    assert r.status_code == 200
    j = r.json()
    assert j["command"].startswith("git clone --depth 1 -- https://github.com/zsh-users/zsh-syntax-highlighting.git ")
    assert g.calls == []


def test_install_clones_and_links(tmp_path):
    g = FakeGit()
    c, wp = make(tmp_path, git=g)
    r = post(c, "/api/plugins/install", {"name": "zsh-syntax-highlighting", "repo": "zsh-users/zsh-syntax-highlighting"})
    assert r.status_code == 200, r.text
    link = tmp_path / ".oh-my-zsh/custom/plugins/zsh-syntax-highlighting"
    assert link.is_symlink() and os.path.realpath(link) == os.path.realpath(wp.plugins_community / "zsh-syntax-highlighting")
    ov = get(c, "/api/plugins").json()
    mine = [x for x in ov["custom"] if x["name"] == "zsh-syntax-highlighting"][0]
    assert mine["managed"] == "community" and mine["loadable"]


def test_install_without_plugin_file_is_rolled_back(tmp_path):
    c, wp = make(tmp_path, git=FakeGit(plugin_file=False))
    r = post(c, "/api/plugins/install", {"name": "weird", "repo": "a/weird"})
    assert r.status_code == 422 and "manual setup" in r.json()["detail"]
    assert not (wp.plugins_community / "weird").exists()
    assert not os.path.lexists(tmp_path / ".oh-my-zsh/custom/plugins/weird")


def test_install_git_failure(tmp_path):
    c, wp = make(tmp_path, git=FakeGit(ok=False))
    r = post(c, "/api/plugins/install", {"name": "x", "repo": "a/x"})
    assert r.status_code == 422 and "repository not found" in r.json()["detail"]


@pytest.mark.parametrize("name,repo", [
    ("../evil", "a/b"), ("ok", "a/../b"), ("ok", "https://evil.com/x"), ("ok", "a/b c"),
    ("git", "a/git"),  # clashes with a built-in
    ("zsh-autosuggestions", "a/zsh-autosuggestions"),  # already in custom
    ("-rf", "a/b"),
])
def test_install_rejects_bad_input(tmp_path, name, repo):
    g = FakeGit()
    c, _ = make(tmp_path, git=g)
    r = post(c, "/api/plugins/install", {"name": name, "repo": repo})
    assert r.status_code == 422
    assert g.calls == []


def test_install_without_omz(tmp_path):
    c, _ = make(tmp_path, omz=False)
    r = post(c, "/api/plugins/install", {"name": "x", "repo": "a/x"})
    assert r.status_code == 422 and "oh-my-zsh" in r.json()["detail"]


def test_uninstall_only_wizard_managed_and_disabled(tmp_path):
    c, wp = make(tmp_path)
    post(c, "/api/plugins/install", {"name": "zsh-syntax-highlighting", "repo": "zsh-users/zsh-syntax-highlighting"})
    # hand-installed plugin is left alone
    r = post(c, "/api/plugins/uninstall", {"name": "zsh-autosuggestions"})
    assert r.status_code == 422
    assert (tmp_path / ".oh-my-zsh/custom/plugins/zsh-autosuggestions").exists()
    r = post(c, "/api/plugins/uninstall", {"name": "zsh-syntax-highlighting"})
    assert r.status_code == 200
    assert not os.path.lexists(tmp_path / ".oh-my-zsh/custom/plugins/zsh-syntax-highlighting")
    assert not (wp.plugins_community / "zsh-syntax-highlighting").exists()


def test_uninstall_refused_while_enabled(tmp_path):
    c, wp = make(tmp_path, zshrc=ZSHRC.replace("plugins=(git zsh-autosuggestions)", "plugins=(git zsh-syntax-highlighting)"))
    post(c, "/api/plugins/install", {"name": "zsh-syntax-highlighting", "repo": "zsh-users/zsh-syntax-highlighting"})
    r = post(c, "/api/plugins/uninstall", {"name": "zsh-syntax-highlighting"})
    assert r.status_code == 422 and "turned on" in r.json()["detail"]


def test_create_my_plugin_and_link(tmp_path):
    c, wp = make(tmp_path)
    r = post(c, "/api/plugins/my", {"name": "mystuff", "action": "create"})
    assert r.status_code == 200, r.text
    assert (wp.plugins_my / "mystuff" / "mystuff.plugin.zsh").is_file()
    assert (tmp_path / ".oh-my-zsh/custom/plugins/mystuff").is_symlink()
    ov = get(c, "/api/plugins").json()
    assert ov["my"] == [{"name": "mystuff", "linked": True, "loadable": True, "summary": ""}]
    assert post(c, "/api/plugins/my", {"name": "mystuff", "action": "create"}).status_code == 422
    assert post(c, "/api/plugins/my", {"name": "git", "action": "create"}).status_code == 422


def test_link_existing_my_plugin(tmp_path):
    c, wp = make(tmp_path)
    d = wp.plugins_my / "hello"
    d.mkdir(parents=True)
    r = post(c, "/api/plugins/my", {"name": "hello", "action": "link"})
    assert r.status_code == 422 and "hello.plugin.zsh" in r.json()["detail"]
    (d / "hello.plugin.zsh").write_text("")
    assert post(c, "/api/plugins/my", {"name": "hello", "action": "link"}).status_code == 200
    assert post(c, "/api/plugins/my", {"name": "hello", "action": "link"}).status_code == 200  # idempotent


def test_community_list_fetch_cache_and_offline(tmp_path):
    calls = []

    def fetch(url, **k):
        calls.append(url)
        return AWESOME.encode()

    c, wp = make(tmp_path, fetch=fetch)
    r = get(c, "/api/plugins/community").json()
    assert r["items"][0]["repo"] == "alice/zsh-foo"
    get(c, "/api/plugins/community")
    assert len(calls) == 1  # cached
    c2, _ = make(tmp_path / "other")
    r = get(c2, "/api/plugins/community")
    assert r.status_code == 502 and "offline" in r.json()["detail"]


def test_readme_local_then_remote(tmp_path):
    def fetch(url, **k):
        assert url == "https://raw.githubusercontent.com/alice/zsh-foo/HEAD/README.md"
        return b"# foo readme"

    c, _ = make(tmp_path, fetch=fetch)
    r = get(c, "/api/plugins/readme?name=git").json()
    assert r["source"] == "local" and "git plugin" in r["text"]
    r = get(c, "/api/plugins/readme?name=zsh-foo&repo=alice/zsh-foo").json()
    assert r == {"text": "# foo readme", "source": "github"}
    assert get(c, "/api/plugins/readme?name=../x").status_code == 422
    assert get(c, "/api/plugins/readme?repo=a/../b").status_code == 422


def test_github_stats_cached(tmp_path):
    calls = []

    def fetch(url, **k):
        calls.append(url)
        return json.dumps({"stargazers_count": 5, "pushed_at": "2026-01-02T00:00:00Z", "description": "d"}).encode()

    c, _ = make(tmp_path, fetch=fetch)
    r = get(c, "/api/plugins/github?repo=a/b").json()
    assert r["stars"] == 5 and r["pushed_at"] == "2026-01-02" and r["url"] == "https://github.com/a/b"
    get(c, "/api/plugins/github?repo=a/b")
    assert len(calls) == 1
    assert get(c, "/api/plugins/github?repo=bad").status_code == 422


def test_catalog_entries_are_valid():
    cat = json.loads((REPO / "assets/catalog/plugins.json").read_text())
    from wizard.plugins.inventory import valid_name, valid_repo
    names = set()
    for p in cat["plugins"]:
        assert valid_name(p["name"]) and p["name"] not in names
        names.add(p["name"])
        assert p["source"] in ("builtin", "community")
        if p["source"] == "community":
            assert valid_repo(p["repo"]) and isinstance(p["stars"], int)
        assert p["summary"] and isinstance(p.get("how", []), list)


def test_install_uses_real_plugin_name_from_repo(tmp_path):
    c, wp = make(tmp_path, git=FakeGit(file_name="foo"))
    r = post(c, "/api/plugins/install", {"name": "zsh-foo", "repo": "alice/zsh-foo"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "foo"
    assert (wp.plugins_community / "foo" / "foo.plugin.zsh").is_file()
    assert not (wp.plugins_community / "zsh-foo").exists()
    assert (tmp_path / ".oh-my-zsh/custom/plugins/foo").is_symlink()


def test_overview_has_server_built_urls(tmp_path):
    c, _ = make(tmp_path)
    r = get(c, "/api/plugins").json()
    cat = [p for p in r["catalog"] if p["name"] == "zsh-autosuggestions"][0]
    assert cat["url"] == "https://github.com/zsh-users/zsh-autosuggestions"
    assert r["custom"][0]["url"] == "https://github.com/zsh-users/zsh-autosuggestions"
