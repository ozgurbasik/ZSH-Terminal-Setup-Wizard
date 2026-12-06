"""Apply an exported setup (manifest + files) to this machine. Standard library only.

Used by setup.sh (embedded), by `python -m wizard unpack`, and by the app's
Import screen, so all three behave the same:
- .zshrc: the app's own editor (edits in place, new lines in the wizard block),
  then the app's safe save (backup, atomic write, zsh -n, automatic rollback);
- themes, art, your plugins and settings are copied into ~/.zsh-wizard;
- Claude settings.json is merged (only the keys in the setup change).
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional

from wizard.art import settings as art_settings
from wizard.claude import settings as claude_settings
from wizard.paths import WizardPaths
from wizard.plugins import install as plugin_install
from wizard.plugins.inventory import omz_dirs, scan
from wizard.storage import (SECRETS_LABEL, VerifyError, create_backup, default_zsh_check, file_hash,
                            read_secret_names, safe_save, write_secrets)
from wizard.zshrc.editor import ChangeError, _dq, _sq, apply_changes
from wizard.zshrc.locate import default_zsh_probe, locate_zshrc
from wizard.zshrc.masking import masked_diff
from wizard.zshrc.parser import parse

ART_SUBDIRS = ("gifs", "images", "text")
ABS_MODES = ("comment", "skip", "add")
FOLDERS_HEAD = "# zsh-wizard folders (your themes, art and plugins live here):"
NOT_HERE = "# [zsh-wizard: not found on this machine: {}] "
_URL_RE = re.compile(r"[A-Za-z][\w+.-]*://\S*")
_ABS_RE = re.compile(r"(?<![\w$}~.])/[^\s'\":;|&()<>`]+")


def missing_abs(value: str) -> List[str]:
    """Absolute paths in a value (outside $HOME, URLs ignored) that don't exist here."""
    out = []
    for m in _ABS_RE.finditer(_URL_RE.sub(" ", value)):
        if m.group(0) not in out and not Path(m.group(0)).exists():
            out.append(m.group(0))
    return out


def expand(value: str, home: Path) -> str:
    for pre in ("$HOME", "${HOME}"):
        if value == pre or value.startswith(pre + "/"):
            return str(home) + value[len(pre):]
    return value


class Target:
    """This machine, compared with (and changed to match) a manifest.

    files_dir holds the setup's files (themes/, art/<kind>/, plugins/my/<name>/,
    and for setup.sh scripts/). assets_dir is where the zshrc template, the
    Claude catalog and the startup-art script come from. Only setup.sh passes
    trust_scripts=True: a package's own copy of the startup-art script is
    never used, the app's is.
    """

    def __init__(self, manifest: dict, files_dir: Path, assets_dir: Path, replace: bool = False,
                 home: Optional[Path] = None, env: Optional[Mapping[str, str]] = None,
                 paths: Optional[WizardPaths] = None, zsh_probe: Callable = default_zsh_probe,
                 zsh_check: Callable = default_zsh_check, git: Optional[Callable] = None,
                 trust_scripts: bool = False, include_my_plugins: bool = True, abs_paths: str = "comment") -> None:
        if abs_paths not in ABS_MODES:
            raise ValueError(f"abs_paths must be one of {ABS_MODES}")
        self.abs_mode = abs_paths
        self.m = manifest
        self.files = files_dir
        self.assets = assets_dir
        self.replace = replace
        self.env = dict(env if env is not None else os.environ)
        self.home = home or Path(self.env.get("HOME") or Path.home())
        self.paths = paths or WizardPaths(self.home / ".zsh-wizard")
        self.zsh_check = zsh_check
        self.git = git
        self.trust_scripts = trust_scripts
        self.include_my = include_my_plugins
        self.loc = locate_zshrc(self.env, self.home, zsh_probe)
        real = self.loc.real_path
        self.exists = real.exists()
        on_disk = real.read_bytes() if self.exists else None
        self.data = on_disk if on_disk is not None else (assets_dir / "zshrc-template.zsh").read_bytes()
        self.hash = file_hash(on_disk or b"")
        self.parsed = parse(self.data)
        self.secret_names = set(read_secret_names(self.paths))
        self.lines: List[str] = []
        self.kept: List[str] = []
        self.not_here: List[Dict[str, object]] = []  # entries pointing at absolute paths missing here

    def _home_var(self, p: Path) -> str:
        try:
            return "$HOME/" + p.relative_to(self.home).as_posix()
        except ValueError:
            return str(p)

    def folder_note(self) -> List[str]:
        """Comment lines saying where the wizard keeps things (added once)."""
        if FOLDERS_HEAD.encode() in self.data:
            return []
        pp = self.paths
        rows = [("prompt themes", self._home_var(pp.themes)),
                ("startup art", self._home_var(pp.root / "art") + "/{gifs,images,text}"),
                ("own plugins", self._home_var(pp.plugins_my)),
                ("scripts", self._home_var(pp.scripts)),
                ("secrets", self._home_var(pp.secrets_file))]
        return [FOLDERS_HEAD] + [f"#   {k:<14}{v}" for k, v in rows]

    def _not_here(self, kind: str, name: str, value: str, line: str, missing: List[str]) -> Optional[str]:
        """Record an entry that points at missing absolute paths; return its comment line, if any."""
        item = {"kind": kind, "name": name, "value": value, "missing": missing, "new": True}
        self.not_here.append(item)
        if self.abs_mode != "comment":
            return None
        text = NOT_HERE.format(", ".join(missing)) + line
        if text.encode() in self.data:  # commented out by an earlier run
            item["new"] = False
            return None
        return text

    # --- .zshrc ops ------------------------------------------------------------------

    def ops(self, secrets: Mapping[str, str]) -> List[dict]:
        self.lines, self.kept, self.not_here = [], [], []
        p, m, out = self.parsed, self.m, []
        notes: List[str] = []
        cur = list(p.plugins.names) if p.plugins else []
        if m["plugins"]:
            want = list(m["plugins"]) if self.replace else cur + [n for n in m["plugins"] if n not in cur]
            if want != cur:
                out.append({"op": "plugins.set", "names": want})
                add = [n for n in want if n not in cur]
                gone = [n for n in cur if n not in want]
                parts = (["add " + " ".join(add)] if add else []) + (["remove " + " ".join(gone)] if gone else [])
                self.lines.append("plugins: " + ", ".join(parts))
            extra = [n for n in cur if n not in m["plugins"]]
            if extra and not self.replace:
                self.kept.append("plugins " + " ".join(extra))

        have = {e.value for e in p.path_entries}
        want_vals = [e["value"] for e in m["path"]]
        add_p = [e for e in m["path"] if e["value"] not in have and expand(e["value"], self.home) not in have]
        if self.abs_mode != "add":
            keep_p = []
            for e in add_p:
                miss = missing_abs(e["value"]) if e["value"].startswith("/") else []
                if not miss:
                    keep_p.append(e)
                    continue
                line = ("export PATH=" + _dq("$PATH:" + e["value"]) if e["position"] == "append"
                        else "export PATH=" + _dq(e["value"] + ":$PATH"))
                note = self._not_here("PATH", e["value"], e["value"], line, miss)
                if note:
                    notes.append(note)
            add_p = keep_p
        for e in add_p:
            out.append({"op": "path.add", "value": e["value"], "position": e["position"]})
        if add_p:
            n = len(add_p)
            self.lines.append(f"PATH: add {n} entr{'y' if n == 1 else 'ies'} (" + ", ".join(e["value"] for e in add_p) + ")")
            missing = [e["value"] for e in add_p if e["value"].startswith(("/", "$HOME"))
                       and not Path(expand(e["value"], self.home)).exists()]
            if missing:
                self.lines.append("  note: these folders don't exist here (yet): " + ", ".join(missing))
        others = [e for e in p.path_entries if e.value not in want_vals]
        if others:
            if self.replace:
                out += [{"op": "path.remove", "id": e.id} for e in others]
                self.lines.append("PATH: remove " + ", ".join(e.value for e in others))
            else:
                self.kept.append(f"{len(others)} PATH entr{'y' if len(others) == 1 else 'ies'}")

        cur_alias = {a.name: a.value for a in p.aliases}
        changed = [n for n, v in m["aliases"].items() if cur_alias.get(n) != v]
        if self.abs_mode != "add":
            for n in list(changed):
                miss = missing_abs(m["aliases"][n])
                if miss:
                    changed.remove(n)
                    note = self._not_here("alias", n, m["aliases"][n], f"alias {n}={_sq(m['aliases'][n])}", miss)
                    if note:
                        notes.append(note)
        out += [{"op": "alias.set", "name": n, "value": m["aliases"][n]} for n in changed]
        if changed:
            self.lines.append("aliases: set " + ", ".join(changed))
        extra = [n for n in cur_alias if n not in m["aliases"]]
        if extra:
            if self.replace:
                out += [{"op": "alias.remove", "name": n} for n in extra]
                self.lines.append("aliases: remove " + ", ".join(extra))
            else:
                self.kept.append("aliases " + ", ".join(extra))

        cur_env = {v.name: v.value for v in p.env_vars if not v.is_secret}
        changed = [n for n, v in m["env"].items() if cur_env.get(n) != v]
        if self.abs_mode != "add":
            for n in list(changed):
                miss = missing_abs(m["env"][n])
                if miss:
                    changed.remove(n)
                    note = self._not_here("variable", n, m["env"][n], f"export {n}={_dq(m['env'][n])}", miss)
                    if note:
                        notes.append(note)
        out += [{"op": "env.set", "name": n, "value": m["env"][n]} for n in changed]
        if changed:
            self.lines.append("environment: set " + ", ".join(changed))
        for n, v in secrets.items():
            out.append({"op": "env.set", "name": n, "value": v})
        if secrets:
            self.lines.append("secrets: save " + ", ".join(secrets))

        omp = m["theme"].get("omp")
        if omp:
            cfg = "$HOME/.zsh-wizard/themes/" + omp
            now = p.omp.config_path if p.omp and not p.omp.commented else None
            if now != cfg:
                out.append({"op": "theme.omp_set", "config": cfg})
                was = now or (f"ZSH_THEME={p.theme.name}" if p.theme and not p.theme.commented else "none")
                self.lines.append(f"theme: {was} → {omp} (oh-my-posh)")
        elif m["theme"].get("zsh_theme"):
            now = p.theme.name if p.theme and not p.theme.commented else None
            if now != m["theme"]["zsh_theme"]:
                self.lines.append(f"theme: set ZSH_THEME=\"{m['theme']['zsh_theme']}\" in your .zshrc by hand (left as is)")

        if m["startup_art"] and not p.art_lines:
            out.append({"op": "startup_art.on", "replace": []})
            self.lines.append("startup art: turn on (" + (", ".join(m["startup_art"]["files"]) or "random") + ")")

        listed = [x for x in self.not_here if x["new"]]
        if listed:
            what = ", ".join(f"{x['name']}" if x["kind"] == "PATH" else f"{x['kind']} {x['name']}" for x in listed)
            self.lines.append(("not found here, added as comments to fix by hand: " if self.abs_mode == "comment"
                               else "not found here, left out: ") + what)
        folders = self.folder_note()
        if folders:
            self.lines.append("folders: note where themes, art and plugins live (comment)")
        if folders or notes:
            out.insert(0, {"op": "note.add", "lines": folders + notes})
        return out

    # --- files -----------------------------------------------------------------------

    def _file_lines(self) -> List[str]:
        out = []
        lib = self.m.get("library") or {}
        themes = lib.get("themes") or ([self.m["theme"]["omp"]] if self.m["theme"].get("omp") else [])
        if themes:
            out.append(f"themes: copy {len(themes)} ({', '.join(themes[:6])}{'…' if len(themes) > 6 else ''})")
        art = lib.get("art") or {}
        n_art = sum(len(v) for v in art.values())
        if n_art:
            out.append(f"art library: copy {n_art} file{'s' if n_art != 1 else ''}")
        mine = lib.get("my_plugins") or self.m["my_plugins"]
        if mine:
            out.append(("your own plugins: copy " if self.include_my else "your own plugins: skipped ") + ", ".join(mine))
        if self.m["community_plugins"]:
            out.append("community plugins (git clone if missing): " + ", ".join(sorted(self.m["community_plugins"])))
        if self.m["claude_settings"]:
            cs = claude_settings.read(claude_settings.settings_path(self.home, self.env))
            if not cs["valid"]:
                out.append("Claude settings: settings.json isn't valid JSON, left as is")
            else:
                after = claude_settings.apply(cs["data"], dict(self.m["claude_settings"]), self._claude_catalog())
                if after != cs["data"]:
                    out.append("Claude settings.json: " + ", ".join(f"{k}={v}" for k, v in self.m["claude_settings"].items()))
        return out

    def _claude_catalog(self) -> dict:
        return json.loads((self.assets / "catalog" / "claude.json").read_text("utf-8"))

    def secrets_needed(self) -> List[str]:
        return [n for n in self.m["secrets"] if n not in self.secret_names]

    def plan(self) -> Dict[str, object]:
        """What would change. Raises ChangeError if the .zshrc changes can't be made."""
        ops = self.ops({})
        diff = ""
        if ops:
            res = apply_changes(self.parsed, ops, self.home)
            diff = masked_diff(self.data, res.data, ".zshrc")
        return {
            "zshrc": str(self.loc.path), "exists": self.exists, "hash": self.hash,
            "lines": list(self.lines), "files": self._file_lines(), "kept": list(self.kept),
            "not_here": list(self.not_here), "abs_paths": self.abs_mode,
            "secrets_needed": self.secrets_needed(), "warnings": list(self.m.get("warnings", [])),
            "diff": diff,
        }

    def copy_files(self) -> List[str]:
        done = []
        src = self.files
        if (src / "themes").is_dir():
            self.paths.themes.mkdir(parents=True, exist_ok=True)
            n = 0
            for f in sorted((src / "themes").iterdir()):
                dest = self.paths.themes / f.name
                if dest.exists():
                    if dest.read_bytes() == f.read_bytes():
                        continue
                    create_backup(self.paths, dest, "theme-" + f.name)
                shutil.copyfile(f, dest)
                n += 1
            if n:
                done.append(f"✓ {n} theme{'s' if n != 1 else ''} copied")
        n, kept = 0, []
        for sub in ART_SUBDIRS:
            d = src / "art" / sub
            if not d.is_dir():
                continue
            target = self.paths.root / "art" / sub
            target.mkdir(parents=True, exist_ok=True)
            for f in sorted(d.iterdir()):
                dest = target / f.name
                if dest.exists():
                    if dest.read_bytes() != f.read_bytes():
                        kept.append(f.name)
                    continue
                shutil.copyfile(f, dest)
                n += 1
        if n:
            done.append(f"✓ {n} art file{'s' if n != 1 else ''} copied")
        if kept:
            done.append("✓ kept your own art files with the same names: " + ", ".join(kept))
        art = self.m["startup_art"]
        if art:
            script = src / "scripts" / art_settings.SCRIPT_NAME
            if not (self.trust_scripts and script.is_file()):
                script = self.assets / art_settings.SCRIPT_NAME
            sp = self.paths.scripts / art_settings.SCRIPT_NAME
            sp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(script, sp)
            s = art["settings"]
            art_settings._write(self.paths.config / "art.json", json.dumps(s, indent=2) + "\n")
            art_settings._write(self.paths.config / "art.zsh", art_settings.render_zsh(self.paths, s, self.home))
            done.append("✓ startup art settings")
        mine = src / "plugins" / "my"
        if self.include_my and mine.is_dir():
            for d in sorted(mine.iterdir()):
                dest = self.paths.plugins_my / d.name
                if d.is_dir() and not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(d, dest)
                    done.append(f"✓ your plugin {d.name} copied")
        return done

    def plugins(self, zshrc: bytes) -> List[str]:
        res = []
        p = parse(zshrc)
        zvars = {v.name: v.value for v in p.env_vars if not v.is_secret}
        omz = omz_dirs(self.home, self.env, zvars)
        link_my = self.m["my_plugins"] if self.include_my else []
        if not omz.installed:
            if self.m["community_plugins"] or link_my:
                res.append("✗ plugins: oh-my-zsh isn't installed, so plugins weren't added")
            return res
        inv = scan(self.paths, omz)
        for name, repo in sorted(self.m["community_plugins"].items()):
            if inv.installed(name):
                continue
            try:
                if self.git is not None:
                    plugin_install.install(self.paths, omz, name, repo, inv.builtin_names, self.git)
                else:
                    plugin_install.install(self.paths, omz, name, repo, inv.builtin_names)
                res.append(f"✓ plugin {name} (git clone)")
            except (plugin_install.InstallError, OSError) as e:
                res.append(f"✗ plugin {name}: {e}")
        for name in link_my:
            if not inv.installed(name) and (self.paths.plugins_my / name).is_dir():
                try:
                    plugin_install.link_my(self.paths, omz, name, inv.builtin_names)
                    res.append(f"✓ your plugin {name} linked")
                except (plugin_install.InstallError, OSError) as e:
                    res.append(f"✗ your plugin {name}: {e}")
        return res

    def apply(self, secrets: Mapping[str, str]) -> Dict[str, object]:
        """Make the changes. Returns {"ok", "report"}."""
        report: List[str] = []
        try:
            ops = self.ops(dict(secrets))
            result = apply_changes(self.parsed, ops, self.home) if ops else None
        except ChangeError as e:
            return {"ok": False, "report": [f"✗ .zshrc: {e}. Nothing was changed."]}
        report += self.copy_files()
        zshrc = self.data
        if result is not None:
            if result.secrets:
                if self.paths.secrets_file.exists():
                    create_backup(self.paths, self.paths.secrets_file, SECRETS_LABEL)
                write_secrets(self.paths, result.secrets)
                report.append("✓ secrets saved to ~/.zsh-wizard/config/secrets.zsh")
            try:
                r = safe_save(self.loc, result.data, self.hash, self.paths, self.zsh_check)
                report.append("✓ .zshrc updated" + (f" (backup {r.backup_id})" if r.backup_id else "")
                              + ("" if r.verified else f" ({r.warning})"))
                zshrc = result.data
            except VerifyError as e:
                report.append(f"✗ .zshrc: zsh -n failed, the backup was restored: {e}")
        else:
            report.append("✓ .zshrc already matches")
        report += self.plugins(zshrc)
        if self.m["claude_settings"]:
            sp = claude_settings.settings_path(self.home, self.env)
            cs = claude_settings.read(sp)
            if not cs["valid"]:
                report.append("✗ Claude settings.json isn't valid JSON, left as is")
            else:
                after = claude_settings.apply(cs["data"], dict(self.m["claude_settings"]), self._claude_catalog())
                if after != cs["data"]:
                    claude_settings.save(self.paths, sp, cs["hash"], after)
                    report.append("✓ Claude settings.json updated")
        return {"ok": not any(r.startswith("✗") for r in report), "report": report}
