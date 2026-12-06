"""How Claude Code connects (Claude account, API key, Bedrock, Vertex AI, Foundry).

The connection is a set of environment variables (names from the official
Claude Code docs, kept in assets/catalog/claude.json). They are exported from
.zshrc like any other variable; keys and tokens go to the secrets file. This
module only reads the current state and turns a choice into ordinary editor ops,
so the change is reviewed, backed up and verified like every other .zshrc edit.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Mapping, Optional

from wizard.zshrc.model import ParsedZshrc
from wizard.zshrc.parser import is_secret_name


class ConnectionError_(ValueError):
    """Shown to the user as is."""


_VALUE_RE = re.compile(r"^[^\n\r\0]*$")
_RESOURCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,62}$")


def load_catalog(repo_root: Path) -> dict:
    return json.loads((repo_root / "assets" / "catalog" / "claude.json").read_text("utf-8"))


def managed_names(catalog: dict) -> List[str]:
    out: List[str] = []
    for m in catalog["methods"]:
        for n in list(m["set"]) + [f["name"] for f in m["fields"]]:
            if n not in out:
                out.append(n)
    for p in catalog["pins"]:
        out.append(p["name"])
    return out


def secret_names_of(catalog: dict) -> set:
    return {f["name"] for m in catalog["methods"] for f in m["fields"] if f.get("secret")}


def _is_secret(catalog: dict, name: str) -> bool:
    return name in secret_names_of(catalog) or is_secret_name(name)


def _assigned_elsewhere(parsed: ParsedZshrc, name: str) -> bool:
    """A line sets the variable, but not in a form the wizard can edit (e.g. inside an if)."""
    known = {v.index for v in parsed.env_vars}
    pat = re.compile(r"(^|[\s;])(export\s+)?" + re.escape(name) + r"=")
    for ln in parsed.scanned.lines:
        if ln.index in known or ln.text.lstrip().startswith("#"):
            continue
        if pat.search(ln.text):
            return True
    return False


def current(catalog: dict, parsed: ParsedZshrc, secret_names: List[str],
            settings_env: Mapping[str, object]) -> dict:
    """What is set now, where, and which method that means. Secret values are never returned."""
    vars_: Dict[str, dict] = {}
    for name in managed_names(catalog):
        live = [v for v in parsed.env_vars if v.name == name]
        info: dict = {"where": []}
        if live:
            info["where"].append("zshrc")
            if not (_is_secret(catalog, name) or live[-1].is_secret):
                info["value"] = live[-1].value
        if name in secret_names:
            info["where"].append("secrets")
        if name in settings_env:
            info["where"].append("claude_settings")
            if not _is_secret(catalog, name) and isinstance(settings_env[name], str):
                info.setdefault("value", settings_env[name])
        if _assigned_elsewhere(parsed, name):
            info["where"].append("other")
        if info["where"]:
            vars_[name] = info
    method = "account"
    flags = {"CLAUDE_CODE_USE_FOUNDRY": "foundry", "CLAUDE_CODE_USE_VERTEX": "vertex", "CLAUDE_CODE_USE_BEDROCK": "bedrock"}
    on = [m for flag, m in flags.items() if flag in vars_ and vars_[flag].get("value", "1") not in ("", "0", "false")]
    if on:
        method = on[0]
    elif "ANTHROPIC_API_KEY" in vars_:
        method = "api_key"
    return {"method": method, "conflict": len(on) > 1, "vars": vars_}


def plan(catalog: dict, parsed: ParsedZshrc, secret_names: List[str], method_id: object,
         values: object) -> List[dict]:
    """Editor ops that switch to method_id with these field values.

    A secret field left empty keeps the saved secret if there is one. Variables
    of other methods that the wizard can edit are removed.
    """
    methods = {m["id"]: m for m in catalog["methods"]}
    if not isinstance(method_id, str) or method_id not in methods:
        raise ConnectionError_("Choose how to connect.")
    if not isinstance(values, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()):
        raise ConnectionError_("Invalid values.")
    m = methods[method_id]
    fields = list(m["fields"]) + (list(catalog["pins"]) if m.get("pins") else [])
    allowed = {f["name"] for f in fields}
    extra = set(values) - allowed
    if extra:
        raise ConnectionError_(f"{sorted(extra)[0]} isn't used by {m['label']}.")
    in_zshrc = {v.name for v in parsed.env_vars}
    have = in_zshrc | set(secret_names)

    want: Dict[str, str] = dict(m["set"])
    for f in fields:
        v = values.get(f["name"], "").strip()
        if not _VALUE_RE.match(v):
            raise ConnectionError_(f"{f['label']} can't contain line breaks.")
        if f["name"] == "ANTHROPIC_FOUNDRY_RESOURCE" and v and not _RESOURCE_RE.match(v):
            raise ConnectionError_("Foundry resource name: just the name, like my-resource (not a URL).")
        if f["name"] == "ANTHROPIC_FOUNDRY_BASE_URL" and v and not v.startswith("https://"):
            raise ConnectionError_("Foundry base URL must start with https://")
        if v:
            want[f["name"]] = v
        elif f.get("secret") and f["name"] in have:
            want[f["name"]] = None  # type: ignore[assignment]  # keep the saved secret
        elif f.get("required"):
            raise ConnectionError_(f"{m['label']} needs {f['label']}.")
    groups: Dict[str, List[str]] = {}
    for f in fields:
        if f.get("one_of"):
            groups.setdefault(f["one_of"], []).append(f["name"])
    for names in groups.values():
        chosen = [n for n in names if n in want]
        if not chosen:
            labels = " or ".join(next(f["label"] for f in fields if f["name"] == n).lstrip("…or ") for n in names)
            raise ConnectionError_(f"{m['label']} needs {labels}.")
        if len(chosen) > 1:
            raise ConnectionError_(f"Give only one of: {', '.join(chosen)}.")

    ops: List[dict] = []
    for name, value in want.items():
        if value is None:
            continue
        live = [v for v in parsed.env_vars if v.name == name]
        if live and not live[-1].is_secret and live[-1].value == value:
            continue
        ops.append({"op": "env.set", "name": name, "value": value})
    for name in managed_names(catalog):
        if name in want or name not in have:
            continue
        ops.append({"op": "env.remove", "name": name})
    return ops
