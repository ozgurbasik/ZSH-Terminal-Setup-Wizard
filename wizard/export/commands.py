"""`python -m wizard pack` and `python -m wizard unpack` (standard library only).

    pack   [-o FILE]                       make a .zwpkg of this machine's setup
    unpack FILE [--dry-run] [--yes] [--replace] [--no-install] [--with-my-plugins]
                [--abs-paths comment|skip|add]
                                           show the differences, then apply them
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

from wizard.claude import settings as claude_settings
from wizard.export import package
from wizard.export.cli import ask_secrets, has_tty, print_plan, print_report
from wizard.export.engine import Target
from wizard.paths import WizardPaths
from wizard.plugins.inventory import omz_dirs, scan
from wizard.setup import platform as setup_platform
from wizard.setup.checklist import Checklist, PlanError, load_catalog
from wizard.zshrc.editor import ChangeError
from wizard.zshrc.locate import default_zsh_probe, locate_zshrc
from wizard.zshrc.parser import parse

REPO = Path(__file__).resolve().parents[2]


class Machine:
    """This machine's setup, read the same way the app reads it."""

    def __init__(self, home: Path, env: dict, paths: WizardPaths) -> None:
        self.home, self.env, self.paths = home, env, paths
        self.loc = locate_zshrc(env, home, default_zsh_probe)
        real = self.loc.real_path
        self.zshrc = real.read_bytes() if real.exists() else (REPO / "assets" / "zshrc-template.zsh").read_bytes()
        p = parse(self.zshrc)
        self.omz = omz_dirs(home, env, {v.name: v.value for v in p.env_vars if not v.is_secret})
        self.platform = setup_platform.detect(env, home)
        self.checklist = Checklist(load_catalog(REPO), self.platform, paths, home, lambda: self.omz)

    def rows(self):
        return self.checklist.overview()

    def inventory(self):
        return scan(self.paths, self.omz)


def ask(question: str, yes: bool) -> bool:
    if yes:
        return True
    if not has_tty():
        return False
    with open("/dev/tty") as tty:
        print(f"{question} [y/N] ", end="", flush=True)
        return tty.readline().strip().lower() in ("y", "yes")


def cmd_pack(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m wizard pack", description="Pack this machine's setup into one file.")
    ap.add_argument("-o", "--output", help="file to write (default: zsh-setup-<date>.zwpkg in this folder)")
    a = ap.parse_args(argv)
    home, env = Path.home(), dict(os.environ)
    paths = WizardPaths(home / ".zsh-wizard")
    m = Machine(home, env, paths)
    manifest, files = package.collect_full(paths, home, REPO, m.zshrc, m.rows(), m.inventory(),
                                           claude_settings.settings_path(home, env))
    out = Path(a.output) if a.output else Path.cwd() / package.file_name()
    out.write_bytes(package.pack(manifest, files))
    out.chmod(0o600)
    s = package.summary(manifest)
    print(f"Packed your setup into {out}")
    print(f"  programs: {', '.join(s['tools']) or 'none'}")
    print(f"  plugins: {', '.join(s['plugins']) or 'none'}; your own: {', '.join(s['my_plugins']) or 'none'}")
    print(f"  {len(s['path'])} PATH entries, {len(s['aliases'])} aliases, {len(s['env'])} variables")
    print(f"  themes: {len(s['themes'])}; art files: {sum(len(v) for v in s['art'].values())}")
    if s["secrets"]:
        print(f"  secrets (names only, asked for when unpacking): {', '.join(s['secrets'])}")
    for w in manifest["warnings"]:
        print("  note: " + w)
    return 0


def install_tools(m: Machine, ids: List[str]) -> List[str]:
    """Install with the Setup screen's catalog commands, in the foreground (sudo asks for itself)."""
    failed = []
    try:
        plan = m.checklist.plan(ids)
    except PlanError as e:
        print(f"Can't install {', '.join(ids)}: {e}")
        return ids
    env = dict(m.env, PATH=os.pathsep.join(m.platform.search_path), NONINTERACTIVE="1", RUNZSH="no", CHSH="no")
    done_bad = set()
    for step in plan.steps:
        if step.item in done_bad or step.cmd is None:
            continue
        print(f"\n==> {step.label}")
        argv = (["sudo", "bash", "-c", step.cmd] if step.sudo else ["bash", "-c", step.cmd])
        if subprocess.run(argv, env=env).returncode != 0:
            done_bad.add(step.item)
            failed.append(step.item)
            print(f"  ✗ {step.item} failed")
    return failed


def cmd_unpack(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m wizard unpack",
                                 description="Apply a setup package to this machine. Shows the changes first.")
    ap.add_argument("package", help="the .zwpkg file")
    ap.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    ap.add_argument("--yes", "-y", action="store_true", help="don't ask for confirmation")
    ap.add_argument("--replace", action="store_true",
                    help="remove plugins, PATH entries and aliases that aren't in the package")
    ap.add_argument("--no-install", action="store_true", help="only change config files; install no programs")
    ap.add_argument("--with-my-plugins", action="store_true",
                    help="also add the package's own plugins (shell code) without asking")
    ap.add_argument("--abs-paths", choices=["comment", "skip", "add"], default="comment",
                    help="PATH entries, variables and aliases that use absolute paths missing on this machine: "
                         "add them as comment lines to fix by hand (default), skip them, or add them as they are")
    a = ap.parse_args(argv)
    try:
        data = Path(a.package).read_bytes()
    except OSError as e:
        print(f"Can't read {a.package}: {e.strerror or e}")
        return 1
    home, env = Path.home(), dict(os.environ)
    paths = WizardPaths(home / ".zsh-wizard")
    tmp = Path(tempfile.mkdtemp(prefix="zw-unpack-"))
    try:
        cat = json.loads((REPO / "assets" / "catalog" / "claude.json").read_text("utf-8"))
        tool_ids = {i["id"] for i in load_catalog(REPO)["items"]}
        try:
            manifest = package.open_package(data, tmp / "pkg", tool_ids, cat)
        except package.PackageError as e:
            print(f"✗ {e}")
            return 1
        m = Machine(home, env, paths)
        rows = {r["id"]: r for r in m.rows()}
        missing = [t for t in manifest["tools"] if t in rows and not rows[t]["installed"]]
        unavailable = [t for t in missing if not rows[t]["available"]]
        mine = manifest["library"]["my_plugins"]

        print(f"Package made {manifest['created'] or '(unknown date)'}\n")
        if missing:
            print(("Programs not installed (skipped, --no-install): " if a.no_install else "Programs to install: ")
                  + ", ".join(missing))
            for t in unavailable:
                print(f"  {t}: install it by hand ({rows[t].get('blocked') or rows[t].get('manual') or 'not available here'})")
        else:
            print("Programs: everything is already installed.")
        include_my = a.with_my_plugins
        t = Target(manifest, tmp / "pkg" / "files", REPO / "assets", replace=a.replace, home=home, env=env,
                   paths=paths, include_my_plugins=include_my or bool(mine), abs_paths=a.abs_paths)
        try:
            print_plan(t.plan(), a.replace)
        except ChangeError as e:
            print(f"✗ Can't plan the .zshrc changes: {e}")
            return 1
        if mine:
            print("\n  Your-own plugins are shell code that runs in every new terminal: " + ", ".join(mine))
        if a.dry_run:
            print("\nDry run: nothing was changed.")
            return 0
        print()
        if not ask("Apply these changes?", a.yes):
            print("Nothing was changed.")
            return 0
        if mine and not include_my:
            include_my = ask("Add the package's own plugins too? Only if you trust whoever made it.", False)
        failed = []
        if missing and not a.no_install:
            failed = install_tools(m, [x for x in missing if x not in unavailable])
        t = Target(manifest, tmp / "pkg" / "files", REPO / "assets", replace=a.replace, home=home, env=env,
                   paths=paths, include_my_plugins=include_my, abs_paths=a.abs_paths)
        res = t.apply(ask_secrets(t.secrets_needed()))
        print_report(res)
        if failed:
            print("  ✗ programs that failed: " + ", ".join(failed))
        if manifest["default_shell_zsh"] and not rows.get("default-shell", {}).get("installed") \
                and not a.yes and ask("Make zsh your default shell (chsh)?", False):
            failed += install_tools(m, ["default-shell"])
        print("\nOpen a new terminal window to see your setup.")
        return 0 if res["ok"] and not failed else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "pack":
        return cmd_pack(argv[1:])
    if argv and argv[0] == "unpack":
        return cmd_unpack(argv[1:])
    print(__doc__)
    return 2
