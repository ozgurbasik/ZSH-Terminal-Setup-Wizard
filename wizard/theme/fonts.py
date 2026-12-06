"""Find installed Nerd Fonts (oh-my-posh icons need one in the terminal)."""

from __future__ import annotations

import glob
import os
import re
import sys
from pathlib import Path
from typing import List

_NERD_RE = re.compile(r"(nerd\s*font|\bNF\b|NFM?-)", re.I)
_EXT = (".ttf", ".otf", ".ttc")
MAX_FILES = 5000


def font_dirs(home: Path) -> List[Path]:
    dirs = [home / "Library" / "Fonts", Path("/Library/Fonts"),
            home / ".local" / "share" / "fonts", home / ".fonts",
            Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
    if sys.platform.startswith("linux") and Path("/mnt/c/Windows/Fonts").is_dir():  # WSL
        dirs.append(Path("/mnt/c/Windows/Fonts"))
        win_users = Path("/mnt/c") / "Users"  # per-user fonts: <user>/AppData/Local/Microsoft/Windows/Fonts
        dirs += [Path(p) for p in glob.glob(str(win_users / "*" / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts"))]
    return dirs


def family(file_name: str) -> str:
    base = file_name.rsplit(".", 1)[0]
    parts = re.split(r"[-_ ]?Nerd\s*Font", base, maxsplit=1, flags=re.I)
    if len(parts) == 1:
        parts = re.split(r"[-_ ]NF[MP]?(?=$|[-_ ])", base, maxsplit=1)
    base = parts[0]
    base = re.sub(r"([a-z])([A-Z])", r"\1 \2", base).strip(" -_")
    return (base or "Symbols") + " Nerd Font"


def nerd_fonts(home: Path) -> List[str]:
    found = set()
    seen = 0
    for d in font_dirs(home):
        if not d.is_dir():
            continue
        for root, _dirs, files in os.walk(d):
            for f in files:
                seen += 1
                if seen > MAX_FILES:
                    return sorted(found)
                if f.lower().endswith(_EXT) and _NERD_RE.search(f):
                    found.add(family(f))
    return sorted(found)
