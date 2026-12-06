"""oh-my-posh theme files: where they live, loading, checking and saving.

Theme ids name a source and a file:
- ``active``: the file the .zshrc oh-my-posh line points at;
- ``bundled:<file>``: shipped with the wizard (``assets/themes``);
- ``mine:<file>``: saved by the user (``~/.zsh-wizard/themes``);
- ``official:<file>``: the themes installed with oh-my-posh.

Only names that match ``_FILE_RE`` are ever looked up, and they are matched
against a real directory listing, so an id can't reach outside its folder.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from wizard.paths import WizardPaths

MAX_THEME = 1024 * 1024
MAX_BLOCKS = 20
MAX_SEGMENTS = 80
_FILE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,100}\.omp\.json")
_TYPE_RE = re.compile(r"[a-z][a-z0-9_]{0,40}")
_HOME_RE = re.compile(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)")
_TS_FMT = "%Y%m%d-%H%M%S"


class ThemeError(ValueError):
    """Shown to the user as is."""


# --- locations -------------------------------------------------------------------


def expand(config_path: str, home: Path, env: Mapping[str, str]) -> Optional[Path]:
    """The file an oh-my-posh ``--config`` value points at; None if we can't tell."""
    v = _HOME_RE.sub(lambda _m: str(home), config_path)
    posh = env.get("POSH_THEMES_PATH")
    if posh:
        v = re.sub(r"^\$(?:POSH_THEMES_PATH|\{POSH_THEMES_PATH\})(?=/)", lambda _m: posh.rstrip("/"), v)
    if "$" in v or not v.startswith("/"):
        return None
    return Path(v)


def zshrc_value(path: Path, home: Path) -> str:
    """How a theme path is written in .zshrc: under the home folder as $HOME/…"""
    try:
        return "$HOME/" + path.relative_to(home).as_posix()
    except ValueError:
        return str(path)


def official_dir(env: Mapping[str, str], which: Callable[[str], Optional[str]], home: Path) -> Optional[Path]:
    """Folder of the themes that came with oh-my-posh, if there is one."""
    cands: List[Path] = []
    if env.get("POSH_THEMES_PATH"):
        cands.append(Path(env["POSH_THEMES_PATH"]))
    exe = which("oh-my-posh")
    if exe:
        real = Path(os.path.realpath(exe))
        cands += [real.parent.parent / "themes", real.parent / "themes"]
    cands += [home / ".cache" / "oh-my-posh" / "themes", home / ".oh-my-posh" / "themes",
              home / ".local" / "share" / "oh-my-posh" / "themes"]
    for c in cands:
        if c.is_dir() and any(_FILE_RE.fullmatch(n) for n in os.listdir(c)):
            return c
    return None


def _names(folder: Optional[Path]) -> List[str]:
    if folder is None or not folder.is_dir():
        return []
    return sorted((n for n in os.listdir(folder) if _FILE_RE.fullmatch(n) and (folder / n).is_file()),
                  key=str.lower)


def label(file_name: str) -> str:
    base = file_name[: -len(".omp.json")]
    return re.sub(r"[-_.]+", " ", base).strip().capitalize() or base


def folders(paths: WizardPaths, repo_root: Path, official: Optional[Path]) -> Dict[str, Optional[Path]]:
    return {"bundled": repo_root / "assets" / "themes", "mine": paths.themes, "official": official}


def listing(paths: WizardPaths, repo_root: Path, official: Optional[Path]) -> Dict[str, List[Dict[str, str]]]:
    out: Dict[str, List[Dict[str, str]]] = {}
    for src, folder in folders(paths, repo_root, official).items():
        out[src] = [{"id": f"{src}:{n}", "file": n, "label": label(n)} for n in _names(folder)]
    return out


def resolve(theme_id: str, paths: WizardPaths, repo_root: Path, official: Optional[Path],
            active: Optional[Path]) -> Path:
    if theme_id == "active":
        if active is None or not active.is_file():
            raise ThemeError("Your current theme file wasn't found.")
        return active
    src, _, name = theme_id.partition(":")
    folder = folders(paths, repo_root, official).get(src)
    if folder is None or name not in _names(folder):
        raise ThemeError("That theme wasn't found.")
    return folder / name


# --- content ---------------------------------------------------------------------


def check(theme: Any) -> Dict[str, Any]:
    """Raise ThemeError unless ``theme`` looks like an oh-my-posh theme.

    Only the shape the editor relies on is checked; every other field is kept
    exactly as it is.
    """
    if not isinstance(theme, dict):
        raise ThemeError("A theme must be a JSON object.")
    blocks = theme.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise ThemeError("The theme has no 'blocks', so it isn't an oh-my-posh theme.")
    if len(blocks) > MAX_BLOCKS:
        raise ThemeError(f"Too many blocks (at most {MAX_BLOCKS}).")
    count = 0
    for b in blocks:
        if not isinstance(b, dict) or not isinstance(b.get("segments", []), list):
            raise ThemeError("Every block needs a list of 'segments'.")
        for s in b.get("segments", []):
            if not isinstance(s, dict) or not isinstance(s.get("type"), str) or not _TYPE_RE.fullmatch(s["type"]):
                raise ThemeError("Every segment needs a 'type' such as \"path\" or \"git\".")
            count += 1
    if count > MAX_SEGMENTS:
        raise ThemeError(f"Too many segments (at most {MAX_SEGMENTS}).")
    if len(dump(theme)) > MAX_THEME:
        raise ThemeError("The theme is larger than 1 MB.")
    return theme


def dump(theme: Dict[str, Any]) -> bytes:
    return (json.dumps(theme, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def load(path: Path) -> Dict[str, Any]:
    try:
        if path.stat().st_size > MAX_THEME:
            raise ThemeError("The theme is larger than 1 MB.")
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except OSError as e:
        raise ThemeError(f"Couldn't read the theme ({e.strerror or e}).")
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ThemeError(f"This file isn't valid JSON ({e}). YAML and TOML themes aren't supported.")
    return check(data)


def slug(name: str) -> str:
    base = name.strip()
    if base.lower().endswith(".omp.json"):
        base = base[: -len(".omp.json")]
    elif base.lower().endswith(".json"):
        base = base[: -len(".json")]
    base = re.sub(r"[^A-Za-z0-9._+-]+", "-", base).strip("-.")[:80]
    if not base:
        raise ThemeError("Give the theme a name.")
    return base + ".omp.json"


def _atomic_write(dest: Path, data: bytes, mode: int) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(dest.parent), prefix=".zw-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def backups_dir(paths: WizardPaths) -> Path:
    return paths.themes / ".backups"


def backup(paths: WizardPaths, src: Path) -> Path:
    folder = backups_dir(paths)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{datetime.now().strftime(_TS_FMT)}-{src.name}"
    n = 1
    while dest.exists():
        n += 1
        dest = folder / f"{datetime.now().strftime(_TS_FMT)}-{n}-{src.name}"
    dest.write_bytes(src.read_bytes())
    return dest


def save(paths: WizardPaths, theme: Any, dest: Path, overwrite: bool) -> Optional[Path]:
    """Write ``theme`` to ``dest``. An existing file is backed up first.

    Returns the backup path (None for a new file).
    """
    data = dump(check(theme))
    if dest.is_symlink() or (dest.exists() and not dest.is_file()):
        raise ThemeError("That theme path isn't a regular file, so the wizard won't overwrite it.")
    prev: Optional[Path] = None
    if dest.exists():
        if not overwrite:
            raise ThemeError(f"A theme called {dest.name} already exists.")
        prev = backup(paths, dest)
        mode = dest.stat().st_mode & 0o777
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        mode = 0o644
    _atomic_write(dest, data, mode)
    return prev
