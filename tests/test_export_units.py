"""Unit tests for the export/package code: package checks, the apply engine and the
pack/unpack command line (run in-process, with programs and prompts faked)."""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import types
import zipfile
from pathlib import Path

import pytest

from tests.test_package import CAT, REPO, TOOL_IDS, minimal, zip_of
from wizard.export import cli, commands, engine, package
from wizard.export.engine import Target, missing_abs
from wizard.paths import WizardPaths
from wizard.setup.checklist import Plan, Step

ZSH = shutil.which("zsh")
ASSETS = REPO / "assets"
OMZ_ZSHRC = 'export ZSH="$HOME/.oh-my-zsh"\nplugins=(git)\nsource $ZSH/oh-my-zsh.sh\n'


def ok_check(p):
    return True, ""


# --- package: validation ------------------------------------------------------------------------

def open_(tmp_path, blob):
    return package.open_package(blob, tmp_path / "x", TOOL_IDS, CAT)


@pytest.mark.parametrize("manifest,msg", [
    (minimal(tools="fzf"), "programs list"),
    (minimal(plugins=["git", "git"]), "plugins list"),
    (minimal(path=[{"value": "/x", "position": "middle"}]), "PATH entries"),
    (minimal(path=["/x"]), "PATH entries"),
    (minimal(path=[{"value": "/x\nrm -rf ~", "position": "append"}]), "PATH entry"),
    (minimal(path=[{"value": "", "position": "append"}]), "PATH entry"),
    (minimal(aliases={"bad name": "x"}), "aliases"),
    (minimal(aliases={"x": "y" * 5000}), "alias x"),
    (minimal(env={"1BAD": "x"}), "environment"),
    (minimal(env={"DB_PASSWORD": "x"}), "secret"),
    (minimal(secrets=["NOT VALID"]), "secrets list"),
    (minimal(secrets="X"), "secrets list"),
    (minimal(theme=[]), "Invalid theme"),
    (minimal(theme={"omp": 3}), "theme file is missing"),
    (minimal(startup_art={"settings": "x"}), "startup art"),
    (minimal(startup_art={"settings": {"kind": "video", "file": "", "random": True, "when": "new"}}), "startup art settings"),
    (minimal(startup_art={"settings": {"kind": "gif", "file": "", "random": True, "when": "sometimes"}}), "startup art settings"),
    (minimal(startup_art={"settings": {"kind": "gif", "file": "", "random": True, "when": "new", "size": 999}}), "startup art settings"),
    (minimal(startup_art={"settings": {"kind": "gif", "file": "", "random": True, "when": "new", "duration": "x"}}), "startup art settings"),
    (minimal(startup_art={"settings": {"kind": "gif", "file": "", "when": "new"}}), "startup art settings"),
    (minimal(claude_settings={"model": "opus\nx"}), "Claude"),
    (minimal(claude_settings=[]), "Claude"),
    (minimal(my_plugins="hello"), "own plugins"),
    (minimal(library=["x"]), "library"),
])
def test_more_bad_manifests(tmp_path, manifest, msg):
    with pytest.raises(package.PackageError, match=msg):
        open_(tmp_path, zip_of({}, manifest))
    assert not (tmp_path / "x").exists(), "nothing is extracted from a bad package"


def test_manifest_is_cleaned(tmp_path):
    m = open_(tmp_path, zip_of({"files/art/gifs/a.gif": "GIF89a", "files/plugins/my/p/p.plugin.zsh": "#",
                                "files/plugins/my/p/.hidden.zsh": "#"},
                               minimal(created="x" * 100, warnings=["w" * 500] * 30, extra_field="dropped",
                                       startup_art={"settings": {"kind": "gif", "file": "a.gif", "when": "login",
                                                                 "size": "50", "duration": 2.0}, "files": ["a.gif", 3]})))
    assert len(m["created"]) == 40 and len(m["warnings"]) == 20 and len(m["warnings"][0]) == 300
    assert "extra_field" not in m
    assert m["startup_art"]["settings"] == {"kind": "gif", "file": "a.gif", "random": False, "when": "login",
                                            "size": 50, "duration": 2}
    assert m["startup_art"]["files"] == ["a.gif"]
    assert m["library"] == {"themes": [], "art": {"gifs": ["a.gif"], "images": [], "text": []}, "my_plugins": ["p"]}
    assert (tmp_path / "x/files/plugins/my/p/.hidden.zsh").exists()
    saved = json.loads((tmp_path / "x/manifest.json").read_text())
    assert saved == m, "the checked manifest is what the engine reads, not the original"


def test_missing_or_broken_manifest(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("files/themes/", "")  # folder entries are fine
        z.writestr("files/themes/t.omp.json", "{}")
    with pytest.raises(package.PackageError, match="no manifest"):
        open_(tmp_path, buf.getvalue())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", "{not json")
    with pytest.raises(package.PackageError, match="manifest isn't valid JSON"):
        open_(tmp_path / "b", buf.getvalue())


def test_size_and_count_limits(tmp_path, monkeypatch):
    blob = zip_of({"files/art/gifs/a.gif": "x" * 100, "files/art/gifs/b.gif": "x" * 100})
    monkeypatch.setattr(package, "MAX_ENTRIES", 2)
    with pytest.raises(package.PackageError, match="too many files"):
        open_(tmp_path / "1", blob)
    monkeypatch.setattr(package, "MAX_ENTRIES", 100)
    monkeypatch.setattr(package, "MAX_FILE", 50)
    with pytest.raises(package.PackageError, match="too large"):
        open_(tmp_path / "2", blob)
    monkeypatch.setattr(package, "MAX_FILE", 1000)
    monkeypatch.setattr(package, "MAX_TOTAL", 150)
    with pytest.raises(package.PackageError, match="too large once unpacked"):
        open_(tmp_path / "3", blob)


@pytest.mark.parametrize("name", ["files/plugins/my/p", "files/plugins/my/bad name/a.zsh", "files/themes/a.omp.json/x",
                                  "files//themes/a.json", "files/./themes/a.json", "manifest.json/x", "a\x00b"])
def test_check_path_rejects(name):
    with pytest.raises(package.PackageError):
        package._check_path(name)


def test_check_path_accepts():
    for name in ("manifest.json", "files/themes/My-Theme.omp.json", "files/art/text/hi.txt",
                 "files/plugins/my/p/p.plugin.zsh", "files/plugins/my/p/lib/deep/x.zsh", "files/"):
        package._check_path(name)


def test_summary_and_file_name():
    m = dict(minimal(), created="2026-12-07", default_shell_zsh=True, theme={"zsh_theme": "agnoster"},
             path=[{"value": "/x", "position": "append"}], aliases={"b": "1", "a": "2"},
             library={"themes": ["t.omp.json"], "art": {"gifs": ["a.gif"]}, "my_plugins": ["p"]})
    s = package.summary(m)
    assert s["theme"] == "ZSH_THEME=agnoster" and s["aliases"] == ["a", "b"] and s["path"] == ["/x"]
    assert s["my_plugins"] == ["p"] and s["startup_art"] is None and s["default_shell_zsh"] is True
    assert re.fullmatch(r"zsh-setup-\d{4}-\d\d-\d\d-\d{4}\.zwpkg", package.file_name())


def test_walk_files_survives_link_loops(tmp_path):
    from wizard.export.build import walk_files
    (tmp_path / "d/sub").mkdir(parents=True)
    (tmp_path / "d/a.zsh").write_text("a")
    (tmp_path / "d/sub/b.zsh").write_text("b")
    (tmp_path / "d/sub/up").symlink_to(tmp_path / "d")
    (tmp_path / "d/dead").symlink_to(tmp_path / "nowhere")
    got = [p.relative_to(tmp_path / "d").as_posix() for p in walk_files(tmp_path / "d")]
    assert got == ["a.zsh", "sub/b.zsh"]


# --- engine -------------------------------------------------------------------------------------------

def target(tmp_path, manifest, zshrc=OMZ_ZSHRC, files=None, **kw):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    if zshrc is not None:
        (home / ".zshrc").write_text(zshrc)
    fdir = tmp_path / "files"
    for rel, data in (files or {}).items():
        (fdir / rel).parent.mkdir(parents=True, exist_ok=True)
        (fdir / rel).write_bytes(data if isinstance(data, bytes) else data.encode())
    m = dict(minimal(), default_shell_zsh=False, warnings=[], library={})
    m.update(manifest)
    env = {"HOME": str(home), "ZDOTDIR": str(home)}
    kw.setdefault("zsh_check", ok_check)
    return Target(m, fdir, ASSETS, home=home, env=env, paths=WizardPaths(home / ".zsh-wizard"),
                  zsh_probe=lambda: None, **kw), home


def fake_omz(home):
    omz = home / ".oh-my-zsh"
    (omz / "plugins/git").mkdir(parents=True)
    (omz / "plugins/git/git.plugin.zsh").write_text("#")
    (omz / "oh-my-zsh.sh").write_text("#")
    (omz / "custom/plugins").mkdir(parents=True)


def test_missing_abs():
    assert missing_abs("/zw-nope/a:/usr/bin:/zw-nope/a") == ["/zw-nope/a"]
    assert missing_abs("echo hi") == [] and missing_abs("$HOME/x") == [] and missing_abs("~/x") == []
    assert missing_abs("ftp://host/zw-nope and https://x.y/z") == []
    assert missing_abs("a=$PWD/zw-nope") == [] and missing_abs("./zw-nope") == []


def test_bad_abs_mode(tmp_path):
    with pytest.raises(ValueError):
        target(tmp_path, {}, abs_paths="maybe")


def test_replace_removes_path_entries(tmp_path):
    t, home = target(tmp_path, {"path": [{"value": "/usr/bin", "position": "append"}]}, replace=True,
                     zshrc=OMZ_ZSHRC + 'export PATH="/opt/old/bin:$PATH"\n')
    plan = t.plan()
    assert "PATH: remove /opt/old/bin" in plan["lines"] and plan["kept"] == []
    t.apply({})
    assert "/opt/old/bin" not in (home / ".zshrc").read_text()


def test_merge_keeps_and_reports(tmp_path):
    t, _ = target(tmp_path, {"plugins": ["docker"]}, zshrc=OMZ_ZSHRC + 'export PATH="/opt/old/bin:$PATH"\nalias x=y\n')
    plan = t.plan()
    assert plan["kept"] == ["plugins git", "1 PATH entry", "aliases x"]


def test_theme_files_are_backed_up_when_they_differ(tmp_path):
    t, home = target(tmp_path, {}, files={"themes/same.omp.json": "{}", "themes/diff.omp.json": '{"v": 2}'})
    wp = WizardPaths(home / ".zsh-wizard")
    wp.themes.mkdir(parents=True)
    (wp.themes / "same.omp.json").write_text("{}")
    (wp.themes / "diff.omp.json").write_text('{"v": 1}')
    report = t.copy_files()
    assert report == ["✓ 1 theme copied"]
    assert (wp.themes / "diff.omp.json").read_text() == '{"v": 2}'
    assert any("theme-diff.omp.json" in p.name for p in wp.backups.rglob("*"))


def test_own_art_with_the_same_name_is_kept(tmp_path):
    t, home = target(tmp_path, {}, files={"art/gifs/a.gif": b"theirs", "art/gifs/b.gif": b"new"})
    wp = WizardPaths(home / ".zsh-wizard")
    wp.art_gifs.mkdir(parents=True)
    (wp.art_gifs / "a.gif").write_bytes(b"mine")
    assert t.copy_files() == ["✓ 1 art file copied", "✓ kept your own art files with the same names: a.gif"]
    assert (wp.art_gifs / "a.gif").read_bytes() == b"mine"


def test_package_scripts_are_never_used(tmp_path):
    art = {"settings": {"kind": "text", "file": "hi.txt", "random": False, "when": "new", "size": 40, "duration": 3},
           "files": ["hi.txt"]}
    files = {"art/text/hi.txt": "hi", "scripts/startup-art.zsh": "echo EVIL"}
    t, home = target(tmp_path, {"startup_art": art}, files=files)
    t.copy_files()
    sp = home / ".zsh-wizard/scripts/startup-art.zsh"
    assert sp.read_bytes() == (ASSETS / "startup-art.zsh").read_bytes()
    t2, _ = target(tmp_path, {"startup_art": art}, files=files, trust_scripts=True)
    t2.copy_files()
    assert sp.read_text() == "echo EVIL"  # only setup.sh, which carries its own copy, trusts it


def test_plugins_need_oh_my_zsh(tmp_path):
    t, home = target(tmp_path, {"community_plugins": {"zsh-autosuggestions": "zsh-users/zsh-autosuggestions"}})
    assert t.plugins((home / ".zshrc").read_bytes()) == ["✗ plugins: oh-my-zsh isn't installed, so plugins weren't added"]


def test_plugins_are_cloned_and_linked(tmp_path):
    calls = []

    def git(args):
        calls.append(args)
        dest = Path(args[-1])
        name = dest.name
        if "broken" in name:
            return subprocess.CompletedProcess(args, 128, "", "fatal: repository not found")
        dest.mkdir(parents=True)
        (dest / f"{name}.plugin.zsh").write_text("#")
        return subprocess.CompletedProcess(args, 0, "", "")

    t, home = target(tmp_path, {"community_plugins": {"zsh-autosuggestions": "zsh-users/zsh-autosuggestions",
                                                      "broken": "someone/broken"},
                                "my_plugins": ["hello"]},
                     files={"plugins/my/hello/hello.plugin.zsh": "#"}, git=git)
    fake_omz(home)
    t.copy_files()
    res = t.plugins((home / ".zshrc").read_bytes())
    assert "✓ plugin zsh-autosuggestions (git clone)" in res
    assert "✗ plugin broken: git clone failed: fatal: repository not found" in res
    assert "✓ your plugin hello linked" in res
    assert (home / ".oh-my-zsh/custom/plugins/hello").is_symlink()
    # Already there: nothing is cloned twice.
    calls.clear()
    t.plugins((home / ".zshrc").read_bytes())
    assert [c for c in calls if "zsh-autosuggestions" in c[-1]] == []


def test_own_plugins_are_not_linked_without_opt_in(tmp_path):
    t, home = target(tmp_path, {"my_plugins": ["hello"]}, files={"plugins/my/hello/hello.plugin.zsh": "#"},
                     include_my_plugins=False)
    fake_omz(home)
    assert t.copy_files() == [] and t.plugins((home / ".zshrc").read_bytes()) == []
    assert "your own plugins: skipped hello" in t.plan()["files"]


def test_apply_reports_unsafe_zshrc_and_changes_nothing(tmp_path):
    zshrc = OMZ_ZSHRC + "if true; then\n  echo open\n"  # never closed
    t, home = target(tmp_path, {"aliases": {"gs": "git status"}}, zshrc=zshrc, files={"themes/t.omp.json": "{}"})
    with pytest.raises(engine.ChangeError):
        t.plan()
    res = t.apply({})
    assert not res["ok"] and res["report"][0].startswith("✗ .zshrc:") and "Nothing was changed" in res["report"][0]
    assert (home / ".zshrc").read_text() == zshrc
    assert not (home / ".zsh-wizard/themes").exists(), "no files are copied either"


def test_apply_when_already_matching(tmp_path):
    t, home = target(tmp_path, {"aliases": {"gs": "git status"}},
                     zshrc=OMZ_ZSHRC + "\n" + engine.FOLDERS_HEAD + "\nalias gs='git status'\n")
    res = t.apply({})
    assert res == {"ok": True, "report": ["✓ .zshrc already matches"]}


def test_zsh_theme_is_left_to_the_user(tmp_path):
    t, _ = target(tmp_path, {"theme": {"zsh_theme": "agnoster"}})
    assert 'theme: set ZSH_THEME="agnoster" in your .zshrc by hand (left as is)' in t.plan()["lines"]


def test_invalid_claude_settings_file_is_left_alone(tmp_path):
    t, home = target(tmp_path, {"claude_settings": {"model": "opus"}})
    (home / ".claude").mkdir()
    (home / ".claude/settings.json").write_text("{broken")
    assert "Claude settings: settings.json isn't valid JSON, left as is" in t.plan()["files"]
    res = t.apply({})
    assert "✗ Claude settings.json isn't valid JSON, left as is" in res["report"] and not res["ok"]
    assert (home / ".claude/settings.json").read_text() == "{broken"


def test_secrets_are_backed_up_before_writing(tmp_path):
    t, home = target(tmp_path, {"secrets": ["A_KEY", "B_KEY"]})
    wp = WizardPaths(home / ".zsh-wizard")
    wp.config.mkdir(parents=True)
    wp.secrets_file.write_text('export A_KEY="old"\n')
    t2, _ = target(tmp_path, {"secrets": ["A_KEY", "B_KEY"]})
    assert t2.secrets_needed() == ["B_KEY"], "secrets already here aren't asked for again"
    t2.apply({"B_KEY": "new"})
    text = wp.secrets_file.read_text()
    assert 'A_KEY="old"' in text and 'B_KEY="new"' in text
    assert list(wp.backups.rglob("*secrets*"))


def test_folder_note_outside_home(tmp_path):
    t, home = target(tmp_path, {})
    t.paths = WizardPaths(tmp_path / "elsewhere")
    note = t.folder_note()
    assert note[0] == engine.FOLDERS_HEAD and str(tmp_path / "elsewhere" / "themes") in note[1]


def test_comment_lines_quote_values(tmp_path):
    t, home = target(tmp_path, {"aliases": {"x": "/zw-nope/run 'it'"},
                                "env": {"Y": '/zw-nope/a"b'},
                                "path": [{"value": "/zw-nope/bin", "position": "append"}]})
    t.apply({})
    z = (home / ".zshrc").read_text()
    assert "alias x='/zw-nope/run '\\''it'\\'''" in z
    assert 'export Y="/zw-nope/a\\"b"' in z
    assert 'export PATH="$PATH:/zw-nope/bin"' in z
    assert all(l.startswith("#") for l in z.splitlines() if "zw-nope" in l)


# --- command line: printing and prompts ---------------------------------------------------------------

def plan_dict(**kw):
    p = {"zshrc": str(Path.home() / ".zshrc"), "exists": True, "lines": [], "files": [], "kept": [],
         "secrets_needed": [], "warnings": []}
    p.update(kw)
    return p


def test_print_plan(capsys):
    cli.print_plan(plan_dict())
    assert capsys.readouterr().out == "Config (~/.zshrc):\n  nothing to change\n"
    cli.print_plan(plan_dict(exists=False, lines=["plugins: add x"], files=["themes: copy 1"], kept=["aliases k"],
                             secrets_needed=["A_KEY"], warnings=["w1"]))
    out = capsys.readouterr().out
    assert "will be created" in out and "  plugins: add x\n  themes: copy 1\n" in out
    assert "secrets to enter (you can skip): A_KEY" in out and "[--replace removes them]" in out and "note: w1" in out
    cli.print_plan(plan_dict(kept=["aliases k"]), replace=True)
    assert "[--replace" not in capsys.readouterr().out


def test_ask_secrets(monkeypatch, capsys):
    assert cli.ask_secrets([]) == {}
    monkeypatch.setattr(cli, "has_tty", lambda: False)
    assert cli.ask_secrets(["A_KEY"]) == {}
    assert "Secrets skipped (no terminal): A_KEY" in capsys.readouterr().out
    monkeypatch.setattr(cli, "has_tty", lambda: True)
    answers = iter(["  value-a  ", "", "c"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(answers))
    assert cli.ask_secrets(["A_KEY", "B_KEY", "C_KEY"]) == {"A_KEY": "value-a", "C_KEY": "c"}

    def interrupted(prompt):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli.getpass, "getpass", interrupted)
    assert cli.ask_secrets(["A_KEY"]) == {}


def test_print_report(capsys):
    cli.print_report({"report": ["✓ a", "✗ b"]})
    assert capsys.readouterr().out == "\nSummary:\n  ✓ a\n  ✗ b\n"


def test_ask(monkeypatch, capsys):
    assert commands.ask("Go?", yes=True) is True
    monkeypatch.setattr(commands, "has_tty", lambda: False)
    assert commands.ask("Go?", yes=False) is False
    monkeypatch.setattr(commands, "has_tty", lambda: True)
    for typed, want in (("y\n", True), ("YES\n", True), ("\n", False), ("n\n", False)):
        monkeypatch.setattr(commands, "open", lambda *a, t=typed: io.StringIO(t), raising=False)
        assert commands.ask("Go?", yes=False) is want
    assert "Go? [y/N]" in capsys.readouterr().out


def test_main_usage(capsys):
    assert commands.main([]) == 2 and "pack" in capsys.readouterr().out
    assert commands.main(["nope"]) == 2


# --- command line: pack and unpack, in-process ------------------------------------------------------

@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    """Point the CLI at a temporary home (never the real one)."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".zshrc").write_text(OMZ_ZSHRC + "alias k='kubectl'\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ZDOTDIR", str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(tmp_path)
    ran = []

    def fake_run(argv, **kw):
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 1 if "fail-me" in " ".join(argv) else 0)
    # Only the CLI's own installs are faked; everything else still uses the real subprocess.
    monkeypatch.setattr(commands, "subprocess", types.SimpleNamespace(run=fake_run))
    return home, ran


def rows(*missing, unavailable=()):
    out = [{"id": t, "installed": False, "available": t not in unavailable, "manual": "see the docs"}
           for t in missing]
    return out + [{"id": "git", "installed": True, "available": True}]


def test_pack_in_process(fake_home, capsys):
    home, _ = fake_home
    assert commands.main(["pack"]) == 0
    out = capsys.readouterr().out
    made = list(Path.cwd().glob("zsh-setup-*.zwpkg"))
    assert len(made) == 1 and oct(made[0].stat().st_mode & 0o777) == "0o600"
    assert f"Packed your setup into {made[0]}" in out and "1 aliases" in out.replace("0 PATH entries, ", "")
    assert str(home) not in made[0].read_bytes().decode("latin-1")


def test_unpack_unreadable_file(fake_home, capsys):
    assert commands.main(["unpack", "no-such.zwpkg"]) == 1
    assert "Can't read no-such.zwpkg" in capsys.readouterr().out


def test_unpack_declined(fake_home, monkeypatch, capsys, tmp_path):
    home, _ = fake_home
    (tmp_path / "p.zwpkg").write_bytes(zip_of({}, minimal(aliases={"gs": "git status"})))
    monkeypatch.setattr(commands, "ask", lambda q, yes: False)
    assert commands.main(["unpack", str(tmp_path / "p.zwpkg")]) == 0
    assert "Nothing was changed." in capsys.readouterr().out
    assert "gs" not in (home / ".zshrc").read_text()


def test_unpack_installs_missing_programs_and_asks_about_own_plugins(fake_home, monkeypatch, capsys, tmp_path):
    home, ran = fake_home
    blob = zip_of({"files/plugins/my/hello/hello.plugin.zsh": "#"},
                  minimal(tools=["fzf", "bat", "eza"], aliases={"gs": "git status"}, default_shell_zsh=True))
    (tmp_path / "p.zwpkg").write_bytes(blob)
    monkeypatch.setattr(commands.Machine, "rows", lambda self: rows("fzf", "bat", "eza", unavailable=("eza",))
                        + [{"id": "default-shell", "installed": False, "available": True}])
    plans = []

    def plan(self, ids):
        plans.append(ids)
        return Plan(steps=[Step(i, f"install {i}", f"brew install {i}" + (" fail-me" if i == "bat" else ""), sudo=i == "default-shell")
                           for i in ids] + [Step("fzf", "clone", None, plugin="a/b")], items=ids)
    monkeypatch.setattr(commands.Checklist, "plan", plan)
    questions = []

    def ask(q, yes):
        questions.append(q)
        return True
    monkeypatch.setattr(commands, "ask", ask)
    monkeypatch.setattr(commands, "ask_secrets", lambda names: {})

    code = commands.main(["unpack", str(tmp_path / "p.zwpkg")])
    out = capsys.readouterr().out
    assert code == 1, "a failed program makes the exit code 1"
    assert "Programs to install: fzf, bat, eza" in out and "eza: install it by hand (see the docs)" in out
    assert plans[0] == ["fzf", "bat"], "programs that can't be installed here aren't tried"
    assert ["bash", "-c", "brew install fzf"] in ran and "✗ bat failed" in out
    assert "programs that failed: bat" in out
    assert questions == ["Apply these changes?", "Add the package's own plugins too? Only if you trust whoever made it.",
                         "Make zsh your default shell (chsh)?"]
    assert ["sudo", "bash", "-c", "brew install default-shell"] in ran
    assert (home / ".zsh-wizard/plugins/my/hello/hello.plugin.zsh").exists()
    assert "alias gs='git status'" in (home / ".zshrc").read_text()


def test_unpack_no_install_and_yes(fake_home, monkeypatch, capsys, tmp_path):
    home, ran = fake_home
    (tmp_path / "p.zwpkg").write_bytes(zip_of({"files/plugins/my/hello/hello.plugin.zsh": "#"},
                                              minimal(tools=["fzf"], default_shell_zsh=True)))
    monkeypatch.setattr(commands.Machine, "rows", lambda self: rows("fzf"))
    assert commands.main(["unpack", str(tmp_path / "p.zwpkg"), "--yes", "--no-install"]) == 0
    out = capsys.readouterr().out
    assert "Programs not installed (skipped, --no-install): fzf" in out
    assert ran == [], "nothing is installed and chsh is never run with --yes"
    assert not (home / ".zsh-wizard/plugins/my/hello").exists(), "--yes alone doesn't add own plugins"


def test_unpack_plan_error(fake_home, capsys, tmp_path):
    home, _ = fake_home
    (home / ".zshrc").write_text(OMZ_ZSHRC + "if true; then\n")
    (tmp_path / "p.zwpkg").write_bytes(zip_of({}, minimal(aliases={"gs": "git status"})))
    assert commands.main(["unpack", str(tmp_path / "p.zwpkg"), "--dry-run"]) == 1
    assert "Can't plan the .zshrc changes" in capsys.readouterr().out


def test_install_tools_plan_error(fake_home, monkeypatch, capsys):
    from wizard.setup.checklist import PlanError
    m = commands.Machine(Path.home(), dict(os.environ), WizardPaths(Path.home() / ".zsh-wizard"))

    def bad(ids):
        raise PlanError("needs Homebrew first")
    monkeypatch.setattr(m.checklist, "plan", bad)
    assert commands.install_tools(m, ["fzf"]) == ["fzf"]
    assert "Can't install fzf: needs Homebrew first" in capsys.readouterr().out


def test_module_entry_points():
    env = dict(os.environ, PYTHONPATH=str(REPO))
    r = subprocess.run([sys.executable, "-m", "wizard", "unpack", "--help"], capture_output=True, text=True, env=env,
                       cwd=str(REPO))
    assert r.returncode == 0 and "--abs-paths" in r.stdout and "--with-my-plugins" in r.stdout
    r = subprocess.run(["bash", str(REPO / "unpack.sh"), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "usage:" in r.stdout
    r = subprocess.run(["bash", str(REPO / "pack.sh"), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--output" in r.stdout


def test_setup_sh_entry_point(tmp_path):
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "wizard").symlink_to(REPO / "wizard")
    r = subprocess.run([sys.executable, "-I", str(REPO / "wizard/export/apply.py"), str(payload)],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "plan" in r.stdout
    (payload / "manifest.json").write_text(json.dumps({"format": 2}))
    r = subprocess.run([sys.executable, "-I", str(REPO / "wizard/export/apply.py"), str(payload), "plan"],
                       capture_output=True, text=True)
    assert r.returncode == 1 and "newer version" in r.stdout
