"""Find the user's .zshrc and related files."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Mapping, Optional


@dataclass
class ZshrcLocation:
    path: Path
    real_path: Path
    is_symlink: bool
    exists: bool


def default_zsh_probe() -> Optional[str]:
    try:
        r = subprocess.run(
            ["zsh", "-c", 'printf %s "$ZDOTDIR"'],
            capture_output=True, text=True, timeout=3,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    out = r.stdout.strip()
    return out or None


def locate_zshrc(
    env: Mapping[str, str], home: Path, zsh_probe: Callable[[], Optional[str]]
) -> ZshrcLocation:
    zdot = env.get("ZDOTDIR") or zsh_probe()
    base = Path(os.path.expanduser(zdot)) if zdot else home
    path = base / ".zshrc"
    return ZshrcLocation(
        path=path,
        real_path=Path(os.path.realpath(path)),
        is_symlink=path.is_symlink(),
        exists=path.exists(),
    )


def read_zshrc(loc: ZshrcLocation, template: Path) -> bytes:
    if loc.real_path.exists():
        return loc.real_path.read_bytes()
    return template.read_bytes()


def login_files(loc: ZshrcLocation) -> List[Path]:
    return [
        p
        for p in (loc.path.parent / n for n in (".zshenv", ".zprofile", ".zlogin"))
        if p.exists()
    ]
