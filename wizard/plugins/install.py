"""Install community plugins (git clone + link into $ZSH_CUSTOM/plugins) and
manage the user's own plugins in ~/.zsh-wizard/plugins/my."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List

from wizard.paths import WizardPaths
from wizard.plugins.inventory import OmzDirs, loadable, valid_name, valid_repo

GitRun = Callable[[List[str]], subprocess.CompletedProcess]

MY_TEMPLATE = """# {name}: your own oh-my-zsh plugin, managed with ZSH Terminal Setup Wizard.
# Anything here runs when a new terminal starts, as if it were in your .zshrc.
# Add aliases, functions or settings, for example:
#
#   alias serve='python3 -m http.server'
#   mkcd() {{ mkdir -p "$1" && cd "$1"; }}
"""


class InstallError(Exception):
    pass


def default_git(args: List[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="true")
    return subprocess.run(args, capture_output=True, text=True, timeout=180, env=env)


def clone_command(repo: str, dest: Path) -> List[str]:
    return ["git", "clone", "--depth", "1", "--", f"https://github.com/{repo}.git", str(dest)]


def _custom_plugins(omz: OmzDirs) -> Path:
    if not omz.installed or omz.custom is None:
        raise InstallError("oh-my-zsh isn't installed, so plugins can't be added yet.")
    return omz.custom / "plugins"


def plan_install(paths: WizardPaths, omz: OmzDirs, name: str, repo: str, builtin: set) -> dict:
    if not valid_name(name):
        raise InstallError(f"Invalid plugin name: {name!r}")
    if not valid_repo(repo):
        raise InstallError(f"Invalid GitHub repository: {repo!r}")
    if name in builtin:
        raise InstallError(f"oh-my-zsh already has a built-in plugin called {name}.")
    link = _custom_plugins(omz) / name
    if os.path.lexists(link):
        raise InstallError(f"{link} already exists. Remove or rename it first.")
    dest = paths.plugins_community / name
    return {"command": clone_command(repo, dest), "dest": str(dest), "link": str(link)}


def install(paths: WizardPaths, omz: OmzDirs, name: str, repo: str, builtin: set,
            git: GitRun = default_git) -> dict:
    plan = plan_install(paths, omz, name, repo, builtin)
    dest = Path(plan["dest"])
    link = Path(plan["link"])
    if shutil.which("git") is None and git is default_git:
        raise InstallError("git isn't installed. Install git first, then try again.")
    if dest.exists():
        if not loadable(dest, name):
            raise InstallError(f"{dest} exists but isn't a working plugin. Remove it and try again.")
    else:
        paths.plugins_community.mkdir(parents=True, exist_ok=True)
        try:
            r = git(plan["command"])
        except subprocess.TimeoutExpired:
            shutil.rmtree(dest, ignore_errors=True)
            raise InstallError("Downloading took too long and was stopped.")
        if r.returncode != 0:
            shutil.rmtree(dest, ignore_errors=True)
            msg = (r.stderr or r.stdout or "").strip().splitlines()
            raise InstallError("git clone failed: " + (msg[-1] if msg else f"exit {r.returncode}"))
        if not loadable(dest, name):
            real = _single_plugin_name(dest)
            if real is None:
                shutil.rmtree(dest, ignore_errors=True)
                raise InstallError(
                    f"This repository has no {name}.plugin.zsh, so oh-my-zsh can't load it directly. "
                    "It needs manual setup: see its README.")
            # e.g. repo "zsh-foo" ships "foo.plugin.zsh": oh-my-zsh needs the folder named "foo".
            try:
                renamed = plan_install(paths, omz, real, repo, builtin)
            except InstallError:
                shutil.rmtree(dest, ignore_errors=True)
                raise
            if os.path.lexists(renamed["dest"]):
                shutil.rmtree(dest, ignore_errors=True)
                raise InstallError(f"{renamed['dest']} already exists. Remove it and try again.")
            os.rename(dest, renamed["dest"])
            plan = dict(renamed, command=plan["command"])
            dest, link, name = Path(plan["dest"]), Path(plan["link"]), real
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(dest, link)
    return dict(plan, name=name)


def _single_plugin_name(d: Path):
    found = sorted(p.name[: -len(".plugin.zsh")] for p in d.glob("*.plugin.zsh") if p.is_file())
    if len(found) == 1 and valid_name(found[0]):
        return found[0]
    return None


def uninstall(paths: WizardPaths, omz: OmzDirs, name: str, enabled: List[str]) -> None:
    if not valid_name(name):
        raise InstallError(f"Invalid plugin name: {name!r}")
    if name in enabled:
        raise InstallError(f"{name} is still turned on. Turn it off and save first.")
    link = _custom_plugins(omz) / name
    dest = paths.plugins_community / name
    real = Path(os.path.realpath(link)) if os.path.lexists(link) else None
    if real is None or real != Path(os.path.realpath(dest)):
        raise InstallError(f"{name} wasn't installed by the wizard, so it's left alone.")
    os.unlink(link)
    shutil.rmtree(dest)


def create_my(paths: WizardPaths, omz: OmzDirs, name: str, builtin: set) -> dict:
    if not valid_name(name):
        raise InstallError("Use letters, numbers, dots, dashes or underscores for the name.")
    if name in builtin:
        raise InstallError(f"oh-my-zsh already has a built-in plugin called {name}. Pick another name.")
    d = paths.plugins_my / name
    if d.exists():
        raise InstallError(f"You already have a plugin called {name}.")
    custom = _custom_plugins(omz)
    if os.path.lexists(custom / name):
        raise InstallError(f"{custom / name} already exists. Pick another name.")
    d.mkdir(parents=True)
    (d / f"{name}.plugin.zsh").write_text(MY_TEMPLATE.format(name=name))
    return link_my(paths, omz, name, builtin)


def link_my(paths: WizardPaths, omz: OmzDirs, name: str, builtin: set) -> dict:
    if not valid_name(name):
        raise InstallError(f"Invalid plugin name: {name!r}")
    d = paths.plugins_my / name
    if not d.is_dir():
        raise InstallError(f"No plugin folder {d}.")
    if not loadable(d, name):
        raise InstallError(f"Add a file called {name}.plugin.zsh to {d} first.")
    if name in builtin:
        raise InstallError(f"oh-my-zsh already has a built-in plugin called {name}. Rename your folder.")
    link = _custom_plugins(omz) / name
    if os.path.lexists(link):
        if Path(os.path.realpath(link)) == Path(os.path.realpath(d)):
            return {"link": str(link), "dest": str(d)}
        raise InstallError(f"{link} already exists. Remove or rename it first.")
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(d, link)
    return {"link": str(link), "dest": str(d)}
