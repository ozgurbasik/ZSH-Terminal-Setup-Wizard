"""What's on disk: oh-my-zsh's built-in plugins, plugins in $ZSH_CUSTOM, and
the user's own plugins in ~/.zsh-wizard/plugins/my."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

from wizard.paths import WizardPaths

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+@-]{0,99}$")
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_GH_URL_RE = re.compile(r"github\.com[:/]([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$")


def valid_name(name: object) -> bool:
    return isinstance(name, str) and bool(NAME_RE.match(name)) and ".." not in name


def valid_repo(repo: object) -> bool:
    return isinstance(repo, str) and bool(REPO_RE.match(repo)) and ".." not in repo


def _expand(value: str, home: Path, zsh: Optional[Path] = None) -> Optional[Path]:
    v = value.strip()
    if v[:1] in "\"'" and v[-1:] == v[:1]:
        v = v[1:-1]
    v = re.sub(r"^~(?=/|$)", str(home), v)
    v = v.replace("${HOME}", str(home)).replace("$HOME", str(home))
    if zsh is not None:
        v = v.replace("${ZSH}", str(zsh)).replace("$ZSH", str(zsh))
    if "$" in v or "`" in v or not v.startswith("/"):
        return None
    return Path(v)


@dataclass
class OmzDirs:
    zsh: Optional[Path]
    custom: Optional[Path]

    @property
    def installed(self) -> bool:
        return self.zsh is not None and (self.zsh / "oh-my-zsh.sh").is_file()


def omz_dirs(home: Path, env: Mapping[str, str], zshrc_vars: Mapping[str, str]) -> OmzDirs:
    """$ZSH and $ZSH_CUSTOM as the user's .zshrc sets them, else the environment, else defaults."""
    zsh = None
    if "ZSH" in zshrc_vars:
        zsh = _expand(zshrc_vars["ZSH"], home)
    if zsh is None and env.get("ZSH"):
        zsh = _expand(env["ZSH"], home)
    if zsh is None:
        zsh = home / ".oh-my-zsh"
    custom = None
    if "ZSH_CUSTOM" in zshrc_vars:
        custom = _expand(zshrc_vars["ZSH_CUSTOM"], home, zsh)
    if custom is None and env.get("ZSH_CUSTOM"):
        custom = _expand(env["ZSH_CUSTOM"], home, zsh)
    if custom is None:
        custom = zsh / "custom"
    return OmzDirs(zsh if zsh.is_dir() else None, custom if zsh.is_dir() else None)


def loadable(plugin_dir: Path, name: str) -> bool:
    return (plugin_dir / f"{name}.plugin.zsh").is_file() or (plugin_dir / f"_{name}").is_file()


def _git_repo(d: Path) -> Optional[str]:
    cfg = d / ".git" / "config"
    try:
        text = cfg.read_text(errors="replace")
    except OSError:
        return None
    for m in re.finditer(r"^\s*url\s*=\s*(\S+)", text, re.M):
        g = _GH_URL_RE.search(m.group(1))
        if g and valid_repo(g.group(1)):
            return g.group(1)
    return None


def _within(p: Path, root: Path) -> bool:
    try:
        Path(os.path.realpath(p)).relative_to(os.path.realpath(root))
        return True
    except ValueError:
        return False


_summary_cache: Dict[Tuple[str, float], str] = {}


def readme_path(d: Path) -> Optional[Path]:
    for n in ("README.md", "readme.md", "Readme.md", "README.markdown", "README"):
        if (d / n).is_file():
            return d / n
    return None


def summary_from_readme(text: str, limit: int = 220) -> str:
    """First real paragraph of a README, as plain text."""
    para: List[str] = []
    in_code = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            if para:
                break
            continue
        if in_code:
            continue
        if not line:
            if para:
                break
            continue
        if line.startswith(("#", "!", "<", "|", "[![", "---", "===")):
            if para:
                break
            continue
        para.append(line)
    s = " ".join(para)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[*_`]+", "", s).strip()
    if len(s) > limit:
        s = s[: limit - 1].rsplit(" ", 1)[0] + "…"
    return s


def _summary(d: Path) -> str:
    p = readme_path(d)
    if p is None:
        return ""
    try:
        key = (str(p), p.stat().st_mtime)
        if key not in _summary_cache:
            with open(p, "r", errors="replace") as f:
                _summary_cache[key] = summary_from_readme(f.read(8192))
        return _summary_cache[key]
    except OSError:
        return ""


@dataclass
class Inventory:
    omz: OmzDirs
    builtin: List[Dict[str, str]] = field(default_factory=list)
    custom: List[Dict[str, object]] = field(default_factory=list)
    my: List[Dict[str, object]] = field(default_factory=list)

    @property
    def builtin_names(self) -> set:
        return {b["name"] for b in self.builtin}

    @property
    def custom_names(self) -> set:
        return {str(c["name"]) for c in self.custom}

    def installed(self, name: str) -> bool:
        return name in self.builtin_names or name in self.custom_names


def _dirs(root: Optional[Path]) -> List[Path]:
    if root is None or not root.is_dir():
        return []
    out = []
    for p in sorted(root.iterdir(), key=lambda x: x.name.lower()):
        if p.name.startswith(".") or not p.is_dir():
            continue
        out.append(p)
    return out


def scan(paths: WizardPaths, omz: OmzDirs) -> Inventory:
    inv = Inventory(omz)
    if omz.zsh is not None:
        inv.builtin = [{"name": d.name, "summary": _summary(d)} for d in _dirs(omz.zsh / "plugins")]
    custom_root = omz.custom / "plugins" if omz.custom else None
    for d in _dirs(custom_root):
        if d.name == "example":
            continue
        managed = None
        if _within(d, paths.plugins_community):
            managed = "community"
        elif _within(d, paths.plugins_my):
            managed = "my"
        inv.custom.append({
            "name": d.name, "managed": managed, "repo": _git_repo(Path(os.path.realpath(d))),
            "loadable": loadable(d, d.name), "summary": _summary(d),
        })
    linked = {str(c["name"]) for c in inv.custom if c["managed"] == "my"}
    for d in _dirs(paths.plugins_my):
        inv.my.append({"name": d.name, "linked": d.name in linked, "loadable": loadable(d, d.name),
                       "summary": _summary(d)})
    return inv
