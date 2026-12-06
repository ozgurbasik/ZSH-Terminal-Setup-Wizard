"""Which system we are on and which package manager it uses."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Mapping, Optional


@dataclass
class Platform:
    os: str  # "mac" | "linux" | "wsl" | "other"
    distro: str = ""  # e.g. "ubuntu", "debian"
    pretty: str = ""
    pkg: Optional[str] = None  # "brew" | "apt" | None
    supported: bool = True
    search_path: List[str] = field(default_factory=list)

    def install_keys(self) -> List[str]:
        """Catalog install keys to try, most specific first."""
        if self.os == "mac":
            return ["mac", "brew", "any"]
        keys = ["wsl"] if self.os == "wsl" else []
        if self.pkg == "apt":
            keys.append("apt")
        return keys + ["linux", "any"]


def _os_release(root: Path) -> dict:
    out = {}
    try:
        for line in (root / "etc" / "os-release").read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k] = v.strip().strip('"')
    except OSError:
        pass
    return out


def search_path(env: Mapping[str, str], home: Path) -> List[str]:
    """PATH plus the places installers put things, which a fresh shell would add."""
    extra = [str(home / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin", os.path.join("/home", "linuxbrew", ".linuxbrew", "bin"),
             "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    out: List[str] = []
    for p in env.get("PATH", "").split(os.pathsep) + extra:
        if p and p not in out:
            out.append(p)
    return out


def detect(env: Mapping[str, str], home: Path, root: Path = Path("/"), sysname: str = sys.platform,
           which: Callable[..., Optional[str]] = shutil.which) -> Platform:
    sp = search_path(env, home)
    find = lambda name: which(name, path=os.pathsep.join(sp))  # noqa: E731
    if sysname == "darwin":
        return Platform("mac", "macos", "macOS", "brew" if find("brew") else None, True, sp)
    if not sysname.startswith("linux"):
        return Platform("other", pretty=sysname, supported=False, search_path=sp)
    rel = _os_release(root)
    distro = rel.get("ID", "")
    like = (rel.get("ID_LIKE", "") + " " + distro).split()
    try:
        version = (root / "proc" / "version").read_text().lower()
    except OSError:
        version = ""
    kind = "wsl" if ("microsoft" in version or env.get("WSL_DISTRO_NAME")) else "linux"
    pkg = "apt" if find("apt-get") and ("debian" in like or "ubuntu" in like) else None
    return Platform(kind, distro, rel.get("PRETTY_NAME", distro or "Linux"), pkg, pkg is not None, sp)
