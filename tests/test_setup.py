import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wizard.paths import WizardPaths
from wizard.plugins.net import FetchError
from wizard.server.app import create_app
from wizard.setup import platform as plat_mod
from wizard.setup.checklist import Checklist, PlanError, load_catalog
from wizard.setup.platform import Platform
from wizard.setup.runner import Job, sudo_check
from wizard.plugins.inventory import OmzDirs

PORT = 8765
TOKEN = "tok123"
H = {"X-Wizard-Token": TOKEN}
REPO = Path(__file__).resolve().parent.parent
CATALOG = load_catalog(REPO)


def fake_which(found):
    return lambda name, **k: f"/usr/bin/{name}" if name in found else None


# --- platform ------------------------------------------------------------------------

def _root(tmp_path, os_release, version="Linux version 6.1"):
    (tmp_path / "etc").mkdir()
    (tmp_path / "proc").mkdir()
    (tmp_path / "etc" / "os-release").write_text(os_release)
    (tmp_path / "proc" / "version").write_text(version)
    return tmp_path


def test_platform_mac():
    p = plat_mod.detect({"PATH": "/usr/bin"}, Path("/Users/u"), sysname="darwin", which=fake_which({"brew"}))
    assert (p.os, p.pkg, p.supported) == ("mac", "brew", True)
    assert p.install_keys() == ["mac", "brew", "any"]
    assert "/opt/homebrew/bin" in p.search_path and "/Users/u/.local/bin" in p.search_path


def test_platform_mac_without_brew():
    p = plat_mod.detect({}, Path("/Users/u"), sysname="darwin", which=fake_which(set()))
    assert p.pkg is None


def test_platform_ubuntu_and_wsl(tmp_path):
    root = _root(tmp_path, 'ID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu 24.04 LTS"\n')
    p = plat_mod.detect({}, Path("/home/u"), root=root, sysname="linux", which=fake_which({"apt-get"}))
    assert (p.os, p.pkg, p.pretty) == ("linux", "apt", "Ubuntu 24.04 LTS")
    assert p.install_keys() == ["apt", "linux", "any"]
    (root / "proc" / "version").write_text("Linux version 5.15 microsoft-standard-WSL2")
    p = plat_mod.detect({}, Path("/home/u"), root=root, sysname="linux", which=fake_which({"apt-get"}))
    assert p.os == "wsl" and p.install_keys() == ["wsl", "apt", "linux", "any"]


def test_platform_non_debian_is_unsupported(tmp_path):
    root = _root(tmp_path, "ID=fedora\n")
    p = plat_mod.detect({}, Path("/home/u"), root=root, sysname="linux", which=fake_which({"dnf"}))
    assert p.pkg is None and not p.supported


# --- checklist -------------------------------------------------------------------------

def make_checklist(tmp_path, os_="linux", pkg="apt", found=("git",), shell="/bin/bash", omz=None):
    plat = Platform(os_, pkg=pkg, search_path=["/usr/bin"])
    return Checklist(CATALOG, plat, WizardPaths(tmp_path / ".zsh-wizard"), tmp_path,
                     lambda: omz or OmzDirs(None, None), user_shell=shell, which=fake_which(set(found)),
                     username="u")


def test_catalog_items_are_well_formed():
    groups = {g["id"] for g in CATALOG["groups"]}
    ids = [i["id"] for i in CATALOG["items"]]
    assert len(ids) == len(set(ids))
    for i in CATALOG["items"]:
        assert i["group"] in groups and i["desc"] and i["detect"] and i["install"]
        for r in i.get("requires", []):
            assert ids.index(r) < ids.index(i["id"]), f"{r} must come before {i['id']}"


def test_overview_linux(tmp_path):
    rows = {r["id"]: r for r in make_checklist(tmp_path).overview()}
    assert "homebrew" not in rows  # mac only
    assert rows["git"]["installed"] and rows["git"]["detail"] == "/usr/bin/git"
    assert not rows["zsh"]["installed"]
    assert rows["zsh"]["commands"] == ["sudo apt-get install -y --no-install-recommends zsh"] and rows["zsh"]["sudo"]
    assert rows["default-shell"]["detail"] == "/bin/bash" and not rows["default-shell"]["installed"]
    assert rows["oh-my-posh"]["available"] and not rows["oh-my-posh"]["sudo"]
    assert rows["bat"]["note"].startswith("On Debian")


def test_overview_mac_without_brew_blocks_brew_items(tmp_path):
    rows = {r["id"]: r for r in make_checklist(tmp_path, "mac", None).overview()}
    assert rows["homebrew"]["manual"] and "install.sh" in rows["homebrew"]["manual_cmd"]
    assert rows["fzf"]["available"] is False and "Homebrew" in rows["fzf"]["blocked"]
    assert rows["claude-code"]["available"]  # "any"


def test_overview_wsl_font_is_manual(tmp_path):
    rows = {r["id"]: r for r in make_checklist(tmp_path, "wsl").overview()}
    assert not rows["nerd-font"]["available"] and "Windows" in rows["nerd-font"]["manual"]


def test_detect_bat_alternative_name(tmp_path):
    rows = {r["id"]: r for r in make_checklist(tmp_path, found=("batcat",)).overview()}
    assert rows["bat"]["installed"] and rows["bat"]["detail"].endswith("batcat")


def test_plan_orders_and_adds_apt_update(tmp_path):
    plan = make_checklist(tmp_path).plan(["fzf", "default-shell", "zsh"])
    assert plan.items == ["zsh", "default-shell", "fzf"]
    assert [s.item for s in plan.steps] == ["apt-update", "zsh", "default-shell", "fzf"]
    assert plan.needs_sudo
    chsh = plan.steps[2]
    assert chsh.sudo and "chsh -s /usr/bin/zsh u" in chsh.cmd and chsh.label == "sudo bash -c " + repr(chsh.cmd)


def test_plan_without_apt_items_has_no_update(tmp_path):
    plan = make_checklist(tmp_path).plan(["oh-my-posh"])
    assert [s.item for s in plan.steps] == ["oh-my-posh"] and not plan.needs_sudo


def test_plan_requires_prerequisites(tmp_path):
    cl = make_checklist(tmp_path, found=())
    with pytest.raises(PlanError, match="needs zsh"):
        cl.plan(["oh-my-zsh"])
    with pytest.raises(PlanError, match="needs git"):
        cl.plan(["oh-my-zsh", "zsh"])
    assert cl.plan(["oh-my-zsh", "zsh", "git"]).items == ["zsh", "git", "oh-my-zsh"]


@pytest.mark.parametrize("ids", [[], "zsh", [1], ["nope"], ["nerd-font"]])
def test_plan_rejects_bad_selection(tmp_path, ids):
    with pytest.raises(PlanError):
        make_checklist(tmp_path, "wsl").plan(ids)


def test_plugin_step_uses_plugin_installer(tmp_path):
    z = tmp_path / ".oh-my-zsh"
    (z / "plugins").mkdir(parents=True)
    (z / "oh-my-zsh.sh").write_text("")
    cl = make_checklist(tmp_path, omz=OmzDirs(z, z / "custom"))
    plan = cl.plan(["zsh-autosuggestions"])
    st = plan.steps[0]
    assert st.plugin == "zsh-users/zsh-autosuggestions" and st.cmd is None
    assert "git clone --depth 1 -- https://github.com/zsh-users/zsh-autosuggestions.git" in st.label


# --- runner ------------------------------------------------------------------------------

class FakeExec:
    def __init__(self, fail=(), sudo_ok=True, pw="secret"):
        self.calls = []
        self.fail = set(fail)
        self.sudo_ok = sudo_ok
        self.pw = pw

    def __call__(self, argv, env, stdin, on_line):
        self.calls.append((argv, stdin))
        if argv[:2] == ["sudo", "-n"]:
            return 0 if self.sudo_ok else 1
        if argv[:2] == ["sudo", "-S"] and argv[-1] == "-v":
            return 0 if stdin == self.pw + "\n" else 1
        cmd = argv[-1]
        on_line(f"running {cmd} with {stdin!r}")
        return 1 if any(f in cmd for f in self.fail) else 0


def run_job(plan, ex, password=None, plugin=lambda s, log: log("cloned")):
    job = Job(plan, {"PATH": "/usr/bin"}, password, plugin, ex)
    job.run()
    return job


def test_job_runs_steps_and_continues_after_failure(tmp_path):
    plan = make_checklist(tmp_path).plan(["zsh", "fzf", "zoxide"])
    ex = FakeExec(fail=["fzf"])
    job = run_job(plan, ex, password="secret")
    snap = job.snapshot()
    assert snap["done"]
    assert snap["status"] == {"apt-update": "ok", "zsh": "ok", "fzf": "failed", "zoxide": "ok"}
    assert snap["errors"]["fzf"] == "exit code 1"
    assert ex.calls[0][0][:5] == ["sudo", "-S", "-p", "", "bash"]
    # The password goes to sudo's stdin and is never written to the log.
    assert ex.calls[0][1] == "secret\n"
    assert all("secret" not in l["text"] for l in snap["lines"])
    assert job._password is None


def test_job_snapshot_since(tmp_path):
    job = run_job(make_checklist(tmp_path).plan(["oh-my-posh"]), FakeExec())
    full = job.snapshot()
    assert full["lines"][0]["kind"] == "cmd" and full["lines"][-1]["text"] == "✓ done"
    assert job.snapshot(full["next"])["lines"] == []


def test_job_plugin_error_is_reported(tmp_path):
    z = tmp_path / ".oh-my-zsh"
    (z / "plugins").mkdir(parents=True)
    (z / "oh-my-zsh.sh").write_text("")
    plan = make_checklist(tmp_path, omz=OmzDirs(z, z / "custom")).plan(["zsh-autosuggestions", "fzf"])

    def boom(step, log):
        raise RuntimeError("git clone failed: nope")

    job = run_job(plan, FakeExec(), password="x", plugin=boom)
    assert job.status["zsh-autosuggestions"] == "failed" and job.status["fzf"] == "ok"
    assert any("git clone failed" in l["text"] for l in job.lines)


def test_sudo_check():
    assert sudo_check(None, FakeExec()) is True
    assert sudo_check(None, FakeExec(sudo_ok=False)) is False
    assert sudo_check("secret", FakeExec()) is True
    assert sudo_check("wrong", FakeExec()) is False


# --- API ----------------------------------------------------------------------------------

def make_app(tmp_path, ex, found=("git", "zsh"), shell="/bin/bash"):
    (tmp_path / ".zshrc").write_text("alias a=b\n")
    wp = WizardPaths(tmp_path / ".zsh-wizard")

    def no_net(url, **k):
        raise FetchError("offline")

    plat = Platform("linux", "ubuntu", "Ubuntu", "apt", True, ["/usr/bin"])
    app = create_app(TOKEN, PORT, wp, tmp_path, {"ZDOTDIR": str(tmp_path), "PATH": "/usr/bin:/bin"}, REPO,
                     zsh_check=lambda p: (True, ""), zsh_probe=lambda: None, fetch=no_net,
                     which=fake_which(set(found)), setup_exec=ex, platform=plat, user_shell=shell)
    return TestClient(app, base_url=f"http://127.0.0.1:{PORT}")


def wait_done(c, job):
    for _ in range(200):
        snap = c.get(f"/api/setup/job/{job}", headers=H).json()
        if snap["done"]:
            return snap
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_api_overview(tmp_path):
    c = make_app(tmp_path, FakeExec())
    d = c.get("/api/setup", headers=H).json()
    assert d["platform"]["os"] == "linux" and d["job"] is None
    rows = {r["id"]: r for r in d["items"]}
    assert rows["zsh"]["installed"] and not rows["fzf"]["installed"]
    assert rows["oh-my-zsh"]["installed"] is False


def test_api_plan(tmp_path):
    c = make_app(tmp_path, FakeExec())
    d = c.post("/api/setup/plan", headers=H, json={"ids": ["fzf"]}).json()
    assert d["needs_sudo"] and [s["label"] for s in d["steps"]] == [
        "sudo apt-get update", "sudo apt-get install -y --no-install-recommends fzf"]
    r = c.post("/api/setup/plan", headers=H, json={"ids": ["zsh-autosuggestions"]})
    assert r.status_code == 422 and "needs oh-my-zsh" in r.json()["detail"]


def test_api_install_asks_for_password_then_runs(tmp_path):
    ex = FakeExec(sudo_ok=False)
    c = make_app(tmp_path, ex)
    r = c.post("/api/setup/install", headers=H, json={"ids": ["fzf"]})
    assert r.status_code == 422 and r.json()["need_password"]
    r = c.post("/api/setup/install", headers=H, json={"ids": ["fzf"], "password": "wrong"})
    assert r.status_code == 422 and "didn't work" in r.json()["detail"]
    r = c.post("/api/setup/install", headers=H, json={"ids": ["fzf"], "password": "secret"})
    assert r.status_code == 200
    snap = wait_done(c, r.json()["job"])
    assert snap["status"] == {"apt-update": "ok", "fzf": "ok"}
    assert all("secret" not in l["text"] for l in snap["lines"])
    run = [a for a, _ in ex.calls if a[-1].startswith("apt-get install")]
    assert run == [["sudo", "-S", "-p", "", "bash", "-c", "apt-get install -y --no-install-recommends fzf"]]


def test_api_install_without_sudo_needs_no_password(tmp_path):
    ex = FakeExec(sudo_ok=False)
    c = make_app(tmp_path, ex)
    r = c.post("/api/setup/install", headers=H, json={"ids": ["oh-my-posh"]})
    snap = wait_done(c, r.json()["job"])
    assert snap["status"] == {"oh-my-posh": "ok"}
    argv, stdin = ex.calls[-1]
    assert argv[:2] == ["bash", "-c"] and stdin is None


def test_api_chsh_needs_confirmation(tmp_path):
    c = make_app(tmp_path, FakeExec())
    r = c.post("/api/setup/install", headers=H, json={"ids": ["default-shell"]})
    assert r.status_code == 422 and r.json()["need_confirm"]
    r = c.post("/api/setup/install", headers=H, json={"ids": ["default-shell"], "confirm": True})
    assert wait_done(c, r.json()["job"])["status"] == {"default-shell": "ok"}


def test_api_install_rejects_unknown_and_bad_password(tmp_path):
    c = make_app(tmp_path, FakeExec())
    assert c.post("/api/setup/install", headers=H, json={"ids": ["rm -rf"]}).status_code == 422
    r = c.post("/api/setup/install", headers=H, json={"ids": ["fzf"], "password": "a\nb"})
    assert r.status_code == 422
    assert c.get("/api/setup/job/nope", headers=H).status_code == 404


def test_api_setup_requires_token(tmp_path):
    c = make_app(tmp_path, FakeExec())
    assert c.get("/api/setup").status_code == 401
    assert c.post("/api/setup/install", json={"ids": ["fzf"]}).status_code == 401
