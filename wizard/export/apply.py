"""Runs on the target machine, from inside setup.sh (standard library only).

    python3 -I apply.py <payload dir> plan  [--replace]
    python3 -I apply.py <payload dir> apply [--replace]

plan: prints how this machine differs from the manifest. apply: makes the
changes using the same editor as the app (edits in place, new lines in the
wizard block, backup, zsh -n check with automatic rollback).
"""

from __future__ import annotations

import getpass
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # -I leaves the script's folder off sys.path; add the payload only

from wizard.art import settings as art_settings  # noqa: E402
from wizard.claude import settings as claude_settings  # noqa: E402
from wizard.paths import WizardPaths  # noqa: E402
from wizard.plugins import install as plugin_install  # noqa: E402
from wizard.plugins.inventory import omz_dirs, scan  # noqa: E402
from wizard.storage import (SECRETS_LABEL, VerifyError, create_backup, default_zsh_check, file_hash,  # noqa: E402
                            read_secret_names, safe_save, write_secrets)
from wizard.zshrc.editor import ChangeError, apply_changes  # noqa: E402
from wizard.zshrc.locate import default_zsh_probe, locate_zshrc  # noqa: E402
from wizard.zshrc.parser import ART_LINE, parse  # noqa: E402


def expand(value: str, home: Path) -> str:
    for pre in ("$HOME", "${HOME}"):
        if value == pre or value.startswith(pre + "/"):
            return str(home) + value[len(pre):]
    return value


class Target:
    def __init__(self, manifest: dict, replace: bool) -> None:
        self.m = manifest
        self.replace = replace
        self.home = Path(os.environ.get("HOME") or Path.home())
        self.env = dict(os.environ)
        self.paths = WizardPaths(self.home / ".zsh-wizard")
        self.loc = locate_zshrc(self.env, self.home, default_zsh_probe)
        real = self.loc.real_path
        self.exists = real.exists()
        self.data = real.read_bytes() if self.exists else (ROOT / "assets" / "zshrc-template.zsh").read_bytes()
        self.hash = file_hash(real.read_bytes() if self.exists else b"")
        self.parsed = parse(self.data)
        self.secret_names = set(read_secret_names(self.paths))
        self.lines: list = []
        self.kept: list = []

    # --- .zshrc ops ------------------------------------------------------------------

    def ops(self, secrets: dict) -> list:
        p, m, out = self.parsed, self.m, []
        cur = list(p.plugins.names) if p.plugins else []
        if m["plugins"]:
            want = list(m["plugins"]) if self.replace else cur + [n for n in m["plugins"] if n not in cur]
            if want != cur:
                out.append({"op": "plugins.set", "names": want})
                add = [n for n in want if n not in cur]
                gone = [n for n in cur if n not in want]
                self.lines.append("plugins: " + ", ".join(["add " + " ".join(add)] * bool(add) + ["remove " + " ".join(gone)] * bool(gone)))
            extra = [n for n in cur if n not in m["plugins"]]
            if extra and not self.replace:
                self.kept.append("plugins " + " ".join(extra))

        have = {e.value for e in p.path_entries}
        want_vals = [e["value"] for e in m["path"]]
        add = [e for e in m["path"] if e["value"] not in have and expand(e["value"], self.home) not in have]
        for e in add:
            out.append({"op": "path.add", "value": e["value"], "position": e["position"]})
        missing = [e["value"] for e in add if not Path(expand(e["value"], self.home)).exists() and e["value"].startswith(("/", "$HOME"))]
        if add:
            self.lines.append(f"PATH: add {len(add)} entr{'y' if len(add) == 1 else 'ies'} (" + ", ".join(e["value"] for e in add) + ")")
        if missing:
            self.lines.append("  note: these folders don't exist here (yet): " + ", ".join(missing))
        others = [e for e in p.path_entries if e.value not in want_vals]
        if others:
            if self.replace:
                for e in others:
                    out.append({"op": "path.remove", "id": e.id})
                self.lines.append("PATH: remove " + ", ".join(e.value for e in others))
            else:
                self.kept.append(f"{len(others)} PATH entr{'y' if len(others) == 1 else 'ies'}")

        cur_alias = {a.name: a.value for a in p.aliases}
        changed = [n for n, v in m["aliases"].items() if cur_alias.get(n) != v]
        for n in changed:
            out.append({"op": "alias.set", "name": n, "value": m["aliases"][n]})
        if changed:
            self.lines.append("aliases: set " + ", ".join(changed))
        extra = [n for n in cur_alias if n not in m["aliases"]]
        if extra:
            if self.replace:
                for n in extra:
                    out.append({"op": "alias.remove", "name": n})
                self.lines.append("aliases: remove " + ", ".join(extra))
            else:
                self.kept.append("aliases " + ", ".join(extra))

        cur_env = {v.name: v.value for v in p.env_vars if not v.is_secret}
        changed = [n for n, v in m["env"].items() if cur_env.get(n) != v]
        for n in changed:
            out.append({"op": "env.set", "name": n, "value": m["env"][n]})
        if changed:
            self.lines.append("environment: set " + ", ".join(changed))
        for n, v in secrets.items():
            out.append({"op": "env.set", "name": n, "value": v})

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
            self.lines.append("startup art: turn on (" + ", ".join(m["startup_art"]["files"]) + ")")
        return out

    def other_lines(self) -> None:
        names = [n for n in self.m["secrets"] if n not in self.secret_names]
        if names:
            self.lines.append("secrets to enter (you can skip): " + ", ".join(names))
        if self.m["community_plugins"]:
            self.lines.append("community plugins (git clone if missing): " + ", ".join(sorted(self.m["community_plugins"])))
        if self.m["my_plugins"]:
            self.lines.append("your own plugins: " + ", ".join(self.m["my_plugins"]))
        if self.m["claude_settings"]:
            cs = claude_settings.read(claude_settings.settings_path(self.home, self.env))
            if not cs["valid"]:
                self.lines.append("Claude settings: settings.json isn't valid JSON, left as is")
            else:
                cat = json.loads((ROOT / "assets" / "catalog" / "claude.json").read_text("utf-8"))
                after = claude_settings.apply(cs["data"], self._claude_changes(), cat)
                if after != cs["data"]:
                    self.lines.append("Claude settings.json: " + ", ".join(f"{k}={v}" for k, v in self.m["claude_settings"].items()))

    def _claude_changes(self) -> dict:
        return dict(self.m["claude_settings"])

    # --- commands ----------------------------------------------------------------------

    def plan(self) -> int:
        try:
            self.ops({})
        except ChangeError as e:
            print(f"Can't plan the .zshrc changes: {e}")
            return 1
        self.other_lines()
        where = str(self.loc.path).replace(str(self.home), "~", 1)
        print(f"Config ({where}{'' if self.exists else ', will be created'}):")
        for ln in self.lines or ["nothing to change"]:
            print("  " + ln)
        if self.kept:
            print("  kept (already here, not in the setup): " + "; ".join(self.kept) + ("" if self.replace else "  [--replace removes them]"))
        for w in self.m.get("warnings", []):
            print("  note: " + w)
        return 0

    def ask_secrets(self) -> dict:
        out = {}
        names = [n for n in self.m["secrets"] if n not in self.secret_names]
        if not names:
            return out
        try:
            tty = open("/dev/tty")
            tty.close()
        except OSError:
            print("Secrets skipped (no terminal): " + ", ".join(names))
            return out
        print("\nSecrets: type each one (it isn't shown), or press Enter to skip.")
        for n in names:
            try:
                v = getpass.getpass(f"  {n}: ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            v = v.strip()
            if v and "\n" not in v:
                out[n] = v
        return out

    def copy_files(self) -> list:
        done = []
        src = ROOT / "files"
        if (src / "themes").is_dir():
            self.paths.themes.mkdir(parents=True, exist_ok=True)
            for f in (src / "themes").iterdir():
                dest = self.paths.themes / f.name
                if dest.exists() and dest.read_bytes() != f.read_bytes():
                    create_backup(self.paths, dest, "theme-" + f.name)
                shutil.copyfile(f, dest)
                done.append(f"theme {f.name}")
        art = self.m["startup_art"]
        if art:
            for sub in ("gifs", "images", "text"):
                d = src / "art" / sub
                if d.is_dir():
                    target = self.paths.root / "art" / sub
                    target.mkdir(parents=True, exist_ok=True)
                    for f in d.iterdir():
                        if not (target / f.name).exists():
                            shutil.copyfile(f, target / f.name)
            sp = self.paths.scripts / art_settings.SCRIPT_NAME
            sp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / "scripts" / art_settings.SCRIPT_NAME, sp)
            s = art["settings"]
            art_settings._write(self.paths.config / "art.json", json.dumps(s, indent=2) + "\n")
            art_settings._write(self.paths.config / "art.zsh", art_settings.render_zsh(self.paths, s, self.home))
            done.append("startup art")
        my = src / "plugins" / "my"
        for name in self.m["my_plugins"]:
            d = my / name
            dest = self.paths.plugins_my / name
            if d.is_dir() and not dest.exists():
                shutil.copytree(d, dest)
                done.append(f"your plugin {name}")
        return done

    def plugins(self, zshrc: bytes) -> list:
        res = []
        p = parse(zshrc)
        zvars = {v.name: v.value for v in p.env_vars if not v.is_secret}
        omz = omz_dirs(self.home, self.env, zvars)
        if not omz.installed:
            if self.m["community_plugins"] or self.m["my_plugins"]:
                res.append("✗ plugins: oh-my-zsh isn't installed, so plugins weren't added")
            return res
        inv = scan(self.paths, omz)
        for name, repo in sorted(self.m["community_plugins"].items()):
            if inv.installed(name):
                continue
            try:
                plugin_install.install(self.paths, omz, name, repo, inv.builtin_names)
                res.append(f"✓ plugin {name} (git clone)")
            except (plugin_install.InstallError, OSError) as e:
                res.append(f"✗ plugin {name}: {e}")
        for name in self.m["my_plugins"]:
            if not inv.installed(name) and (self.paths.plugins_my / name).is_dir():
                try:
                    plugin_install.link_my(self.paths, omz, name, inv.builtin_names)
                    res.append(f"✓ your plugin {name} linked")
                except (plugin_install.InstallError, OSError) as e:
                    res.append(f"✗ your plugin {name}: {e}")
        return res

    def apply(self) -> int:
        ok = True
        report = []
        secrets_in = self.ask_secrets()
        try:
            ops = self.ops(secrets_in)
            result = apply_changes(self.parsed, ops, self.home) if ops else None
        except ChangeError as e:
            print(f"✗ .zshrc: {e}. Nothing was changed.")
            return 1
        report += ["✓ " + d for d in self.copy_files()]
        if result is not None:
            if result.secrets:
                if self.paths.secrets_file.exists():
                    create_backup(self.paths, self.paths.secrets_file, SECRETS_LABEL)
                write_secrets(self.paths, result.secrets)
                report.append("✓ secrets saved to ~/.zsh-wizard/config/secrets.zsh")
            try:
                r = safe_save(self.loc, result.data, self.hash, self.paths, default_zsh_check)
                report.append("✓ .zshrc updated" + (f" (backup {r.backup_id})" if r.backup_id else "")
                              + ("" if r.verified else f" ({r.warning})"))
                zshrc = result.data
            except VerifyError as e:
                report.append(f"✗ .zshrc: zsh -n failed, the backup was restored: {e}")
                ok = False
                zshrc = self.data
        else:
            report.append("✓ .zshrc already matches")
            zshrc = self.data
        report += self.plugins(zshrc)
        if self.m["claude_settings"]:
            sp = claude_settings.settings_path(self.home, self.env)
            cs = claude_settings.read(sp)
            if not cs["valid"]:
                report.append("✗ Claude settings.json isn't valid JSON, left as is")
                ok = False
            else:
                cat = json.loads((ROOT / "assets" / "catalog" / "claude.json").read_text("utf-8"))
                after = claude_settings.apply(cs["data"], self._claude_changes(), cat)
                if after != cs["data"]:
                    claude_settings.save(self.paths, sp, cs["hash"], after)
                    report.append("✓ Claude settings.json updated")
        print("\nSummary:")
        for r in report:
            print("  " + r)
            ok = ok and not r.startswith("✗")
        return 0 if ok else 1


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[2] not in ("plan", "apply"):
        print(__doc__)
        return 2
    manifest = json.loads((ROOT / "manifest.json").read_text("utf-8"))
    if manifest.get("format") != 1:
        print("This setup.sh was made by a newer version of the wizard.")
        return 1
    t = Target(manifest, "--replace" in sys.argv[3:])
    return t.plan() if sys.argv[2] == "plan" else t.apply()


if __name__ == "__main__":
    sys.exit(main())
