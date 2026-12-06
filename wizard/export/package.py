"""Setup packages (.zwpkg): pack everything into one file, and open one safely.

A package is a zip with data only:
    manifest.json             what the setup is (same fields as setup.sh's) + "library"
    files/themes/*.json       every saved prompt theme
    files/art/{gifs,images,text}/*   the whole startup-art library
    files/plugins/my/<name>/… your own plugins (shell code: applying them is opt-in)
No secrets (only their names), no scripts. A package may come from someone
else, so open_package() treats it as untrusted: every path, size and manifest
field is checked before anything is extracted, and nothing in it is executed.
"""

from __future__ import annotations

import io
import json
import re
import stat
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Tuple

from wizard.art import library as art_lib
from wizard.export import build
from wizard.paths import WizardPaths
from wizard.plugins.inventory import valid_name, valid_repo
from wizard.zshrc.parser import is_secret_name, valid_alias_name, valid_plugin_name

KIND = "zsh-wizard-package"
EXT = ".zwpkg"
MAX_TOTAL = 300 * 1024 * 1024
MAX_FILE = 100 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_MY_FILE = build.MAX_MY_FILE
_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()+-]{0,150}$")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
_THEME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.json$")
ART_DIRS = {"gifs": "gif", "images": "image", "text": "text"}


class PackageError(ValueError):
    """Shown to the user as is."""


# --- pack -------------------------------------------------------------------------------

def collect_full(paths: WizardPaths, home: Path, repo_root: Path, zshrc: bytes, rows: List[Dict[str, Any]],
                 inv, claude_path: Path) -> Tuple[dict, Dict[str, bytes]]:
    """setup.sh's manifest and files, plus the whole library."""
    manifest, files = build.collect(paths, home, repo_root, zshrc, rows, inv, claude_path)
    themes = []
    if paths.themes.is_dir():
        for f in sorted(paths.themes.iterdir()):
            if f.is_file() and not f.is_symlink() and _THEME_RE.match(f.name) and f.stat().st_size <= MAX_FILE:
                try:
                    json.loads(f.read_text("utf-8"))
                except (OSError, ValueError):
                    continue
                files[f"files/themes/{f.name}"] = f.read_bytes()
                themes.append(f.name)
    art: Dict[str, List[str]] = {}
    for sub, kind in ART_DIRS.items():
        d = art_lib.folder(paths, kind)
        names = []
        if d.is_dir():
            for f in sorted(d.iterdir()):
                if f.is_file() and not f.is_symlink() and _FILE_RE.match(f.name) and f.stat().st_size <= MAX_FILE:
                    files[f"files/art/{sub}/{f.name}"] = f.read_bytes()
                    names.append(f.name)
        art[sub] = names
    mine = []
    if paths.plugins_my.is_dir():
        for d in sorted(paths.plugins_my.iterdir()):
            if not d.is_dir() or d.is_symlink() or not valid_name(d.name):
                continue
            for f in sorted(d.rglob("*")):
                rel = f.relative_to(d)
                if (f.is_file() and not f.is_symlink() and f.stat().st_size <= MAX_MY_FILE and ".git" not in rel.parts
                        and all(_FILE_RE.match(part) or part.startswith(".") and _FILE_RE.match(part[1:]) for part in rel.parts)):
                    files[f"files/plugins/my/{d.name}/{rel.as_posix()}"] = f.read_bytes()
            mine.append(d.name)
    manifest["kind"] = KIND
    manifest["library"] = {"themes": themes, "art": art, "my_plugins": mine}
    return manifest, files


def pack(manifest: Mapping[str, Any], files: Mapping[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for name, data in sorted(files.items()):
            if name.startswith("files/scripts/"):
                continue  # the app's own startup-art script is used on the other side
            z.writestr(name, data)
    return buf.getvalue()


def file_name() -> str:
    return "zsh-setup-" + datetime.now().strftime("%Y-%m-%d-%H%M") + EXT


# --- open (untrusted input) ---------------------------------------------------------------

def _check_path(name: str) -> str:
    """The extract-relative path for a zip entry, or raise. Returns "" for directories."""
    if "\\" in name or "\x00" in name or name.startswith("/"):
        raise PackageError(f"Unsafe path in package: {name!r}")
    if name.endswith("/"):
        return ""
    parts = PurePosixPath(name).parts
    if any(p in ("", ".", "..") for p in parts):
        raise PackageError(f"Unsafe path in package: {name!r}")
    if name == "manifest.json":
        return name
    if len(parts) == 3 and parts[:2] == ("files", "themes") and _THEME_RE.match(parts[2]):
        return name
    if len(parts) == 4 and parts[:2] == ("files", "art") and parts[2] in ART_DIRS and _FILE_RE.match(parts[3]):
        return name
    if (5 <= len(parts) <= 10 and parts[:3] == ("files", "plugins", "my") and valid_name(parts[3])
            and all(_FILE_RE.match(p.lstrip(".")) for p in parts[4:])):
        return name
    raise PackageError(f"Unexpected file in package: {name!r}")


def _str(v: Any, what: str, allow_empty: bool = False) -> str:
    if not isinstance(v, str) or (not v and not allow_empty) or any(c in v for c in "\n\r\x00") or len(v) > 4096:
        raise PackageError(f"Invalid {what} in package.")
    return v


def validate_manifest(m: Any, names: set, tool_ids: set, claude_catalog: dict) -> dict:
    """Check every field the engine will use. Returns the manifest with only known fields."""
    if not isinstance(m, dict) or m.get("kind") != KIND:
        raise PackageError("This isn't a zsh wizard package.")
    if m.get("format") != 1:
        raise PackageError("This package was made by a newer version of the wizard. Update the wizard first.")
    out: Dict[str, Any] = {"format": 1, "kind": KIND, "created": _str(m.get("created", ""), "date", True)[:40]}
    tools = m.get("tools", [])
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        raise PackageError("Invalid programs list in package.")
    out["tools"] = [t for t in tools if t in tool_ids]
    out["default_shell_zsh"] = bool(m.get("default_shell_zsh"))
    plugins = m.get("plugins", [])
    if not isinstance(plugins, list) or not all(isinstance(p, str) and valid_plugin_name(p) for p in plugins) \
            or len(set(plugins)) != len(plugins):
        raise PackageError("Invalid plugins list in package.")
    out["plugins"] = plugins
    comm = m.get("community_plugins", {})
    if not isinstance(comm, dict) or not all(valid_name(k) and valid_repo(v) for k, v in comm.items()):
        raise PackageError("Invalid community plugins in package.")
    out["community_plugins"] = comm
    path = m.get("path", [])
    if not isinstance(path, list) or not all(isinstance(e, dict) and e.get("position") in ("prepend", "append") for e in path):
        raise PackageError("Invalid PATH entries in package.")
    out["path"] = [{"value": _str(e.get("value"), "PATH entry"), "position": e["position"]} for e in path]
    aliases = m.get("aliases", {})
    if not isinstance(aliases, dict) or not all(isinstance(k, str) and valid_alias_name(k) for k in aliases):
        raise PackageError("Invalid aliases in package.")
    out["aliases"] = {k: _str(v, f"alias {k}", True) for k, v in aliases.items()}
    env = m.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(k, str) and _ENV_RE.match(k) for k in env):
        raise PackageError("Invalid environment variables in package.")
    if any(is_secret_name(k) or k == "PATH" for k in env):
        raise PackageError("The package puts a secret or PATH in its environment variables.")
    out["env"] = {k: _str(v, f"variable {k}", True) for k, v in env.items()}
    secrets = m.get("secrets", [])
    if not isinstance(secrets, list) or not all(isinstance(s, str) and _ENV_RE.match(s) for s in secrets):
        raise PackageError("Invalid secrets list in package.")
    out["secrets"] = secrets
    theme = m.get("theme", {})
    if not isinstance(theme, dict):
        raise PackageError("Invalid theme in package.")
    out["theme"] = {}
    if theme.get("omp") is not None:
        if not isinstance(theme["omp"], str) or f"files/themes/{theme['omp']}" not in names:
            raise PackageError("The package's prompt theme file is missing.")
        out["theme"]["omp"] = theme["omp"]
    if theme.get("zsh_theme") is not None:
        out["theme"]["zsh_theme"] = _str(theme["zsh_theme"], "theme")[:100]
    art = m.get("startup_art")
    out["startup_art"] = None
    if art is not None:
        if not isinstance(art, dict) or not isinstance(art.get("settings"), dict):
            raise PackageError("Invalid startup art in package.")
        s = art["settings"]
        kind = s.get("kind")
        sub = {v: k for k, v in ART_DIRS.items()}.get(kind)
        try:
            size, dur = int(s.get("size", 40)), float(s.get("duration", 3))
        except (TypeError, ValueError):
            raise PackageError("Invalid startup art settings in package.")
        if sub is None or s.get("when") not in ("new", "login", "always", "off") or not 0 <= size <= 400 \
                or not 0.5 <= dur <= 30 or not isinstance(s.get("file", ""), str):
            raise PackageError("Invalid startup art settings in package.")
        f = s.get("file", "")
        if f and f"files/art/{sub}/{f}" not in names:
            raise PackageError("The package's startup art file is missing.")
        if not f and not s.get("random"):
            raise PackageError("Invalid startup art settings in package.")
        settings = {"kind": kind, "file": f, "random": bool(s.get("random")), "when": s["when"], "size": size,
                    "duration": int(dur) if dur == int(dur) else dur}
        files = art.get("files", [])
        out["startup_art"] = {"settings": settings, "files": [x for x in files if isinstance(x, str)][:500]}
    cs = m.get("claude_settings", {})
    if not isinstance(cs, dict) or set(cs) - {"model", "default_mode", "protect_env"}:
        raise PackageError("Invalid Claude settings in package.")
    from wizard.claude import settings as claude_settings
    try:
        claude_settings.apply({}, cs, claude_catalog)
    except claude_settings.SettingsError as e:
        raise PackageError(f"Invalid Claude settings in package: {e}")
    out["claude_settings"] = cs
    my_dirs = sorted({n.split("/")[3] for n in names if n.startswith("files/plugins/my/")})
    my = m.get("my_plugins", [])
    if not isinstance(my, list) or not all(isinstance(x, str) and x in my_dirs for x in my):
        raise PackageError("Invalid own plugins list in package.")
    out["my_plugins"] = my
    lib = m.get("library") or {}
    out["library"] = {
        "themes": sorted(n.split("/")[2] for n in names if n.startswith("files/themes/")),
        "art": {sub: sorted(n.split("/")[3] for n in names if n.startswith(f"files/art/{sub}/")) for sub in ART_DIRS},
        "my_plugins": my_dirs,
    }
    if not isinstance(lib, dict):
        raise PackageError("Invalid library in package.")
    w = m.get("warnings", [])
    out["warnings"] = [x[:300] for x in w if isinstance(x, str)][:20] if isinstance(w, list) else []
    return out


def open_package(data: bytes, dest: Path, tool_ids: set, claude_catalog: dict) -> dict:
    """Check and extract a package into dest (which must not exist). Returns the checked manifest."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError):
        raise PackageError("This file isn't a zsh wizard package (not a zip archive).")
    with z:
        infos = z.infolist()
        if len(infos) > MAX_ENTRIES:
            raise PackageError("The package has too many files.")
        total = 0
        wanted = []
        for i in infos:
            rel = _check_path(i.filename)
            if not rel:
                continue
            mode = (i.external_attr >> 16) & 0o170000
            if mode and not stat.S_ISREG(mode):
                raise PackageError(f"The package contains a link or special file: {i.filename!r}")
            if i.file_size > MAX_FILE:
                raise PackageError(f"A file in the package is too large: {i.filename!r}")
            total += i.file_size
            if total > MAX_TOTAL:
                raise PackageError("The package is too large once unpacked.")
            wanted.append(i)
        names = {i.filename for i in wanted}
        if "manifest.json" not in names:
            raise PackageError("This file isn't a zsh wizard package (no manifest).")
        try:
            raw = json.loads(z.read("manifest.json").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise PackageError("The package's manifest isn't valid JSON.")
        manifest = validate_manifest(raw, names, tool_ids, claude_catalog)
        dest.mkdir(parents=True)
        root = dest.resolve()
        for i in wanted:
            out = (dest / i.filename).resolve()
            if root not in out.parents:
                raise PackageError(f"Unsafe path in package: {i.filename!r}")
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(out, "wb") as f:
                left = MAX_FILE + 1
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    left -= len(chunk)
                    if left < 0:  # the header lied about the size
                        raise PackageError(f"A file in the package is too large: {i.filename!r}")
                    f.write(chunk)
            if i.filename.startswith("files/themes/"):
                try:
                    json.loads(out.read_text("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    raise PackageError(f"The theme {out.name} in the package isn't valid JSON.")
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return manifest


def summary(manifest: Mapping[str, Any]) -> Dict[str, Any]:
    lib = manifest.get("library") or {}
    t = manifest["theme"]
    return {
        "created": manifest.get("created", ""), "tools": manifest["tools"],
        "default_shell_zsh": manifest["default_shell_zsh"], "plugins": manifest["plugins"],
        "community_plugins": sorted(manifest["community_plugins"]), "my_plugins": lib.get("my_plugins", []),
        "my_plugins_on": manifest["my_plugins"], "path": [e["value"] for e in manifest["path"]],
        "aliases": sorted(manifest["aliases"]), "env": sorted(manifest["env"]), "secrets": manifest["secrets"],
        "theme": t.get("omp") or (f"ZSH_THEME={t['zsh_theme']}" if t.get("zsh_theme") else ""),
        "themes": lib.get("themes", []), "art": lib.get("art", {}),
        "startup_art": manifest["startup_art"]["settings"]["file"] if manifest["startup_art"] else None,
        "claude_settings": manifest["claude_settings"],
    }
