"""~/.claude/settings.json: read it, change a few common keys, save with a backup.

Only the keys the user changes are touched; everything else in the file is kept
as it is. A file that isn't valid JSON is never rewritten.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from wizard.paths import WizardPaths
from wizard.storage import _atomic_write

SCHEMA = "https://json.schemastore.org/claude-code-settings.json"
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/\[\]-]{0,199}$")


class SettingsError(ValueError):
    """Shown to the user as is."""


def settings_path(home: Path, env: Mapping[str, str]) -> Path:
    d = env.get("CLAUDE_CONFIG_DIR")
    if d and d.startswith("/"):
        return Path(d) / "settings.json"
    return home / ".claude" / "settings.json"


def file_hash(data: Optional[bytes]) -> str:
    return hashlib.sha256(data or b"").hexdigest()[:16]


def read(path: Path) -> Dict[str, Any]:
    """{exists, valid, data, hash, error}"""
    if not path.exists():
        return {"exists": False, "valid": True, "data": {}, "hash": file_hash(None), "error": ""}
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("the top level isn't an object")
    except (ValueError, UnicodeDecodeError) as e:
        return {"exists": True, "valid": False, "data": None, "hash": file_hash(raw), "error": str(e)}
    return {"exists": True, "valid": True, "data": data, "hash": file_hash(raw), "error": ""}


def dump(data: Dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def apply(data: Dict[str, Any], changes: Mapping[str, Any], catalog: dict) -> Dict[str, Any]:
    """A copy of data with the requested changes.

    changes may hold:
      model: str (set) or "" (remove)
      default_mode: a mode id from the catalog, or "" (remove)
      protect_env: bool (add / remove the deny rules for .env files)
    """
    out = json.loads(json.dumps(data))
    if "model" in changes:
        v = changes["model"]
        if not isinstance(v, str) or (v and not _MODEL_RE.match(v)):
            raise SettingsError("Invalid model name.")
        if v:
            out["model"] = v
        else:
            out.pop("model", None)
    perms = out.get("permissions")
    if perms is not None and not isinstance(perms, dict):
        raise SettingsError("\"permissions\" in your settings isn't an object, so it was left alone.")
    if "default_mode" in changes:
        v = changes["default_mode"]
        modes = {m["id"] for m in catalog["permission_modes"]}
        if not isinstance(v, str) or (v and v not in modes):
            raise SettingsError("Invalid permission mode.")
        if v:
            out.setdefault("permissions", {})["defaultMode"] = v
        elif isinstance(perms, dict):
            perms.pop("defaultMode", None)
    if "protect_env" in changes:
        v = changes["protect_env"]
        if not isinstance(v, bool):
            raise SettingsError("Invalid value for protect_env.")
        rules: List[str] = catalog["env_deny_rules"]
        p = out.setdefault("permissions", {}) if v else (out.get("permissions") or {})
        deny = p.get("deny", [])
        if not isinstance(deny, list):
            raise SettingsError("\"permissions.deny\" in your settings isn't a list, so it was left alone.")
        if v:
            p["deny"] = deny + [r for r in rules if r not in deny]
        elif "deny" in p:
            p["deny"] = [r for r in deny if r not in rules]
            if not p["deny"]:
                del p["deny"]
    if isinstance(out.get("permissions"), dict) and not out["permissions"] and "permissions" not in data:
        del out["permissions"]
    if out and "$schema" not in out and not data:
        out = {"$schema": SCHEMA, **out}
    return out


def summary(data: Optional[Dict[str, Any]], catalog: dict) -> Dict[str, Any]:
    if data is None:
        return {}
    perms = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}
    deny = perms.get("deny") if isinstance(perms.get("deny"), list) else []
    env = data.get("env") if isinstance(data.get("env"), dict) else {}
    return {
        "model": data.get("model") if isinstance(data.get("model"), str) else "",
        "default_mode": perms.get("defaultMode") if isinstance(perms.get("defaultMode"), str) else "",
        "protect_env": all(r in deny for r in catalog["env_deny_rules"]),
        "allow_count": len(perms.get("allow") or []) if isinstance(perms.get("allow"), list) else 0,
        "deny_count": len(deny),
        "env_names": sorted(k for k in env if isinstance(k, str)),
        "other_keys": sorted(k for k in data if k not in ("$schema", "model", "permissions", "env")),
    }


def masked_text(data: Dict[str, Any]) -> str:
    """The file as JSON with the values in "env" masked, for showing in the UI."""
    shown = json.loads(json.dumps(data))
    if isinstance(shown.get("env"), dict):
        shown["env"] = {k: "••••" for k in shown["env"]}
    for k in ("apiKeyHelper", "awsCredentialExport", "awsAuthRefresh", "gcpAuthRefresh"):
        if isinstance(shown.get(k), str):
            shown[k] = "••••"
    return dump(shown)


def diff(before: Dict[str, Any], after: Dict[str, Any]) -> str:
    a = masked_text(before).splitlines() if before else []
    b = masked_text(after).splitlines()
    return "\n".join(difflib.unified_diff(a, b, "settings.json", "settings.json (new)", lineterm="", n=2))


def backup_dir(paths: WizardPaths) -> Path:
    # Its own folder: these backups must not show up as .zshrc backups.
    return paths.backups / "claude-settings"


def save(paths: WizardPaths, path: Path, base_hash: str, after: Dict[str, Any]) -> Optional[Path]:
    """Write after if the file still has base_hash. Returns the backup made, if any."""
    raw = path.read_bytes() if path.exists() else None
    if file_hash(raw) != base_hash:
        raise SettingsError("settings.json changed since it was loaded. Reload and try again.")
    if path.is_symlink():
        path = Path(os.path.realpath(path))
    backup = None
    mode = 0o600
    if raw is not None:
        bd = backup_dir(paths)
        bd.mkdir(parents=True, exist_ok=True)
        backup = bd / f"{datetime.now().strftime('%Y-%m-%d-%H%M%S-%f')}-settings.json"
        fd = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        mode = path.stat().st_mode & 0o777
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, dump(after).encode("utf-8"), mode)
    return backup
