"""The art folders: listing, saving uploads and downloads, deleting."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wizard.paths import WizardPaths

KINDS = ("gif", "image", "text")
MAX_MEDIA = 20 * 1024 * 1024
MAX_TEXT = 256 * 1024
_EXT = {"gif": ".gif", "png": ".png", "jpg": ".jpg", "webp": ".webp"}
_SAFE_RE = re.compile(r"[^A-Za-z0-9._ -]+")


class ArtError(ValueError):
    pass


def folder(paths: WizardPaths, kind: str) -> Path:
    if kind == "gif":
        return paths.art_gifs
    if kind == "image":
        return paths.art_images
    if kind == "text":
        return paths.art_text
    raise ArtError(f"Unknown art type: {kind!r}")


def sniff(data: bytes) -> Optional[str]:
    """'gif' | 'png' | 'jpg' | 'webp' from magic bytes, else None."""
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def kind_for(fmt: str) -> str:
    return "gif" if fmt == "gif" else "image"


def is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def safe_name(name: str, ext: str) -> str:
    base = os.path.basename(name.replace("\\", "/"))
    stem = base.rsplit(".", 1)[0] if "." in base else base
    stem = _SAFE_RE.sub("-", stem).strip(" .-")[:80] or "art"
    return stem + ext


def unique(d: Path, name: str) -> str:
    stem, ext = os.path.splitext(name)
    cand, i = name, 2
    while (d / cand).exists():
        cand = f"{stem}-{i}{ext}"
        i += 1
    return cand


def resolve(paths: WizardPaths, kind: str, name: str) -> Path:
    """A file in an art folder, by exact name (no paths, no case tricks)."""
    d = folder(paths, kind)
    try:
        names = os.listdir(d)
    except FileNotFoundError:
        names = []
    if not name or name not in names or "/" in name or "\\" in name:
        raise ArtError("No such art file")
    p = d / name
    if not p.is_file() or p.is_symlink():
        raise ArtError("No such art file")
    return p


def listing(paths: WizardPaths) -> Dict[str, List[Dict[str, object]]]:
    out: Dict[str, List[Dict[str, object]]] = {}
    for kind in KINDS:
        d = folder(paths, kind)
        items = []
        if d.is_dir():
            for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
                if p.name.startswith(".") or not p.is_file() or p.is_symlink():
                    continue
                st = p.stat()
                items.append({"name": p.name, "size": st.st_size, "mtime": int(st.st_mtime)})
        out[kind] = items
    return out


def save_bytes(paths: WizardPaths, data: bytes, name: str, kind: Optional[str] = None) -> Tuple[str, str]:
    """Validate by content, pick the folder, store under a safe unique name. -> (kind, name)."""
    fmt = sniff(data)
    if fmt is not None:
        if len(data) > MAX_MEDIA:
            raise ArtError("That file is larger than 20 MB.")
        k = kind_for(fmt)
        if kind in ("gif", "image") and kind != k:
            k = kind_for(fmt)  # trust the content, not the tab it was dropped on
        ext = _EXT[fmt]
    else:
        if kind != "text" and not (name.lower().endswith((".txt", ".ans", ".asc"))):
            raise ArtError("That isn't a GIF, PNG, JPG, WebP or text file.")
        if len(data) > MAX_TEXT or not is_text(data):
            raise ArtError("Text art must be a UTF-8 text file under 256 KB.")
        k, ext = "text", ".txt"
    d = folder(paths, k)
    d.mkdir(parents=True, exist_ok=True)
    final = unique(d, safe_name(name or "art", ext))
    tmp = d / f".{final}.part"
    tmp.write_bytes(data)
    os.replace(tmp, d / final)
    return k, final


def delete(paths: WizardPaths, kind: str, name: str) -> None:
    resolve(paths, kind, name).unlink()
