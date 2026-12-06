"""Startup-art settings: config/art.json (source of truth) rendered to config/art.zsh,
plus the managed startup script in scripts/."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from wizard.art.library import ArtError, folder, resolve
from wizard.paths import WizardPaths
from wizard.zshrc.parser import ART_LINE  # noqa: F401  (re-exported)

WHEN = ("new", "login", "always", "off")
DEFAULTS: Dict[str, Any] = {"kind": "gif", "file": "", "random": False, "when": "new", "size": 40, "duration": 3}
SCRIPT_NAME = "startup-art.zsh"


def _sq(v: str) -> str:
    return "'" + v.replace("'", "'\\''") + "'"


def load(paths: WizardPaths) -> Dict[str, Any]:
    try:
        data = json.loads((paths.config / "art.json").read_text())
    except (OSError, ValueError):
        data = {}
    out = dict(DEFAULTS)
    out.update({k: v for k, v in data.items() if k in DEFAULTS})
    return out


def validate(paths: WizardPaths, s: Mapping[str, Any]) -> Dict[str, Any]:
    out = dict(DEFAULTS)
    kind = s.get("kind", "gif")
    if kind not in ("gif", "image", "text"):
        raise ArtError("Pick GIF, Image or Text art.")
    out["kind"] = kind
    out["random"] = bool(s.get("random", False))
    name = s.get("file") or ""
    if not isinstance(name, str):
        raise ArtError("Invalid file")
    if name:
        resolve(paths, kind, name)  # must be an existing file in that folder
    elif not out["random"]:
        raise ArtError("Pick a piece of art first, or choose random.")
    out["file"] = name
    when = s.get("when", "new")
    if when not in WHEN:
        raise ArtError("Invalid 'when it plays' option")
    out["when"] = when
    try:
        size = int(s.get("size", 40))
        duration = float(s.get("duration", 3))
    except (TypeError, ValueError):
        raise ArtError("Size and duration must be numbers")
    if not 0 <= size <= 400:
        raise ArtError("Size must be between 0 (full width) and 400 columns")
    if not 0.5 <= duration <= 30:
        raise ArtError("Duration must be between 0.5 and 30 seconds")
    out["size"], out["duration"] = size, (int(duration) if duration == int(duration) else duration)
    return out


def _home_rel(p: Path, home: Path) -> str:
    try:
        return '"$HOME"/' + _sq(p.relative_to(home).as_posix())
    except ValueError:
        return _sq(str(p))


def render_zsh(paths: WizardPaths, s: Dict[str, Any], home: Path) -> str:
    f = _home_rel(folder(paths, s["kind"]) / s["file"], home) if s["file"] else "''"
    return (
        "# Startup art settings. Managed by ZSH Terminal Setup Wizard; change them there.\n"
        f"ZW_ART_KIND={_sq(s['kind'])}\n"
        f"ZW_ART_FILE={f}\n"
        f"ZW_ART_RANDOM={_sq('1' if s['random'] else '0')}\n"
        f"ZW_ART_WHEN={_sq(s['when'])}\n"
        f"ZW_ART_SIZE={_sq(str(s['size']))}\n"
        f"ZW_ART_DURATION={_sq(str(s['duration']))}\n"
    )


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("." + p.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, p)


def install_script(paths: WizardPaths, repo_root: Path) -> Path:
    dest = paths.scripts / SCRIPT_NAME
    src = repo_root / "assets" / SCRIPT_NAME
    if not dest.exists() or dest.read_bytes() != src.read_bytes():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    return dest


def save(paths: WizardPaths, raw: Mapping[str, Any], home: Path, repo_root: Path) -> Dict[str, Any]:
    s = validate(paths, raw)
    _write(paths.config / "art.json", json.dumps(s, indent=2) + "\n")
    _write(paths.config / "art.zsh", render_zsh(paths, s, home))
    install_script(paths, repo_root)
    return s


_TERMS = {
    "iTerm.app": ("iTerm2", "full"), "WezTerm": ("WezTerm", "full"), "ghostty": ("Ghostty", "full"),
    "vscode": ("VS Code terminal", "blocks"), "Apple_Terminal": ("Apple Terminal", "blocks"),
    "WarpTerminal": ("Warp", "blocks"), "Hyper": ("Hyper", "blocks"), "Tabby": ("Tabby", "blocks"),
}


def terminal_info(env: Mapping[str, str], which) -> Dict[str, Any]:
    prog = env.get("TERM_PROGRAM", "")
    name, quality = _TERMS.get(prog, (prog or "", "blocks"))
    if env.get("KITTY_WINDOW_ID") or env.get("TERM") == "xterm-kitty":
        name, quality = "kitty", "full"
    elif env.get("WT_SESSION"):
        name, quality = "Windows Terminal", "good"
    elif not name:
        name = "your terminal"
    return {"name": name, "quality": quality, "chafa": which("chafa") is not None}
