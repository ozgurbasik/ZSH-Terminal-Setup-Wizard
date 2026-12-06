"""The setup checklist: what is installed, and the exact commands to install the rest.

Only commands from the catalog (assets/catalog/tools.json) are ever run. The
plan for a selection is built here and shown to the user before anything runs.
"""

from __future__ import annotations

import json
import os
import pwd
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional

from wizard.paths import WizardPaths
from wizard.plugins.install import clone_command
from wizard.plugins.inventory import OmzDirs, scan
from wizard.setup.platform import Platform
from wizard.theme.fonts import nerd_fonts


class PlanError(ValueError):
    """Shown to the user as is."""


def load_catalog(repo_root: Path) -> dict:
    return json.loads((repo_root / "assets" / "catalog" / "tools.json").read_text("utf-8"))


@dataclass
class Step:
    item: str
    label: str  # what is shown, exactly what runs (sudo shown as a prefix)
    cmd: Optional[str] = None  # shell command run with bash -c
    sudo: bool = False
    plugin: Optional[str] = None  # "owner/repo" cloned in-process with the plugin installer


@dataclass
class Plan:
    steps: List[Step] = field(default_factory=list)
    items: List[str] = field(default_factory=list)

    @property
    def needs_sudo(self) -> bool:
        return any(s.sudo for s in self.steps)


def login_shell(user_shell: Optional[str] = None) -> str:
    if user_shell is not None:
        return user_shell
    try:
        return pwd.getpwuid(os.getuid()).pw_shell or ""
    except KeyError:
        return os.environ.get("SHELL", "")


class Checklist:
    def __init__(self, catalog: dict, platform: Platform, paths: WizardPaths, home: Path,
                 omz: Callable[[], OmzDirs], user_shell: Optional[str] = None,
                 which: Optional[Callable[[str], Optional[str]]] = None, username: Optional[str] = None) -> None:
        self.catalog = catalog
        self.platform = platform
        self.paths = paths
        self.home = home
        self.omz = omz
        self.user_shell = user_shell
        self.username = username or pwd.getpwuid(os.getuid()).pw_name
        if which is None:
            import shutil
            which = lambda n: shutil.which(n, path=os.pathsep.join(platform.search_path))  # noqa: E731
        self.which = which
        self.by_id = {i["id"]: i for i in catalog["items"]}
        self._omz: Optional[OmzDirs] = None
        self._inv = None

    def _omz_dirs(self) -> OmzDirs:
        if self._omz is None:  # one Checklist per request: scan once, not once per row
            self._omz = self.omz()
        return self._omz

    def _installed_plugin(self, name: str) -> bool:
        o = self._omz_dirs()
        if not o.installed:
            return False
        if self._inv is None:
            self._inv = scan(self.paths, o)
        return self._inv.installed(name)

    # --- detection ---------------------------------------------------------------

    def detect(self, item: dict) -> Dict[str, object]:
        d = item["detect"]
        sp = d.get("special")
        if sp == "default_shell":
            sh = login_shell(self.user_shell)
            return {"installed": os.path.basename(sh) == "zsh", "detail": sh or "unknown"}
        if sp == "oh_my_zsh":
            o = self._omz_dirs()
            return {"installed": o.installed, "detail": str(o.zsh) if o.installed else ""}
        if sp == "nerd_font":
            fonts = nerd_fonts(self.home)
            return {"installed": bool(fonts), "detail": ", ".join(fonts[:2])}
        if sp == "plugin":
            return {"installed": self._installed_plugin(d["name"]), "detail": ""}
        for name in d.get("cmd", []):
            p = self.which(name)
            if p:
                return {"installed": True, "detail": p}
        return {"installed": False, "detail": ""}

    def _install_entry(self, item: dict) -> Optional[dict]:
        inst = item["install"]
        if "special" in inst or "plugin" in inst:
            return inst
        for k in self.platform.install_keys():
            if k in inst:
                e = inst[k]
                if k == "brew" and self.platform.pkg != "brew":
                    return {"blocked": "Install Homebrew first."}
                return e
        return None

    def overview(self) -> List[Dict[str, object]]:
        out = []
        for item in self.catalog["items"]:
            if item.get("platforms") and self.platform.os not in item["platforms"]:
                continue
            det = self.detect(item)
            entry = self._install_entry(item)
            row: Dict[str, object] = {
                "id": item["id"], "name": item["name"], "group": item["group"], "desc": item["desc"],
                "installed": det["installed"], "detail": det["detail"], "requires": item.get("requires", []),
                "confirm": item.get("confirm"),
                "note": item.get("note_linux") if self.platform.os != "mac" and item.get("note_linux") else item.get("note"),
            }
            if entry is None:
                row["available"] = False
                row["blocked"] = "Not available for this system yet."
            elif "blocked" in entry:
                row["available"] = False
                row["blocked"] = entry["blocked"]
            elif "manual" in entry:
                row["available"] = False
                row["manual"] = entry["manual"]
                row["manual_cmd"] = entry.get("cmd")
            else:
                row["available"] = True
                row["commands"] = [s.label for s in self._steps(item, entry)]
                row["sudo"] = any(s.sudo for s in self._steps(item, entry))
            out.append(row)
        return out

    # --- planning ------------------------------------------------------------------

    def _steps(self, item: dict, entry: dict) -> List[Step]:
        if entry.get("special") == "default_shell":
            # zsh may be installed earlier in the same run; apt puts it in /usr/bin.
            z = self.which("zsh") or ("/usr/bin/zsh" if self.platform.pkg == "apt" else "/bin/zsh")
            zq, uq = shlex.quote(z), shlex.quote(self.username)
            cmd = f"test -x {zq} && {{ grep -qxF {zq} /etc/shells || echo {zq} >> /etc/shells; }} && chsh -s {zq} {uq}"
            return [Step(item["id"], "sudo bash -c " + shlex.quote(cmd), cmd, sudo=True)]
        if "plugin" in entry:
            o = self._omz_dirs()
            dest = (o.custom / "plugins" / item["id"]) if o.custom else Path("$ZSH_CUSTOM/plugins") / item["id"]
            clone = shlex.join(clone_command(entry["plugin"], self.paths.plugins_community / item["id"]))
            return [Step(item["id"], f"{clone}  (then linked into {dest})",
                         plugin=entry["plugin"])]
        cmds = entry["cmd"] if isinstance(entry["cmd"], list) else [entry["cmd"]]
        sudo = bool(entry.get("sudo"))
        return [Step(item["id"], ("sudo " if sudo else "") + c, c, sudo) for c in cmds]

    def plan(self, ids: List[str]) -> Plan:
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise PlanError("Pick at least one item.")
        rows = {r["id"]: r for r in self.overview()}
        unknown = [i for i in ids if i not in rows]
        if unknown:
            raise PlanError(f"Unknown item: {unknown[0]}")
        chosen = set(ids)
        for i in ids:
            if not rows[i]["available"]:
                raise PlanError(f"{rows[i]['name']} can't be installed from here.")
            for req in rows[i]["requires"]:
                if req in rows and not rows[req]["installed"] and req not in chosen:
                    raise PlanError(f"{rows[i]['name']} needs {rows[req]['name']}. Select it too.")
        # Catalog order puts prerequisites (zsh, git, oh-my-zsh) before the things that need them.
        order = [i["id"] for i in self.catalog["items"] if i["id"] in chosen]
        plan = Plan(items=order)
        steps = []
        for i in order:
            item = self.by_id[i]
            steps += self._steps(item, self._install_entry(item))  # type: ignore[arg-type]
        if any(s.sudo and s.cmd and s.cmd.startswith("apt-get install") for s in steps):
            plan.steps.append(Step("apt-update", "sudo apt-get update", "apt-get update", sudo=True))
        plan.steps += steps
        return plan
