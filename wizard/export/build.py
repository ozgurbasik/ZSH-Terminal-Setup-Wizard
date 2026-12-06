"""Build a portable setup.sh that recreates this setup on another machine.

The script has two parts:
- bash (readable, one commented function per tool): OS checks, Python 3,
  package installs with the same catalog commands as the Setup screen;
- an embedded payload (zip, base64) holding the wizard's own .zshrc parser and
  editor plus the files to copy (theme, startup art, your plugins). Python does
  detection, the diff and all file edits, exactly as the app does.

What the setup consists of is written in plain JSON near the top of the script
so it can be read before running. Secrets are never included: only their names,
and the script asks for each one (hidden input, skippable).
"""

from __future__ import annotations

import base64
import io
import json
import os
import shlex
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from wizard.art import library as art_lib
from wizard.art import settings as art_settings
from wizard.claude import settings as claude_settings
from wizard.paths import WizardPaths
from wizard.plugins.inventory import Inventory
from wizard.storage import read_secret_names
from wizard.zshrc.parser import is_secret_name, parse

# Modules the target needs (stdlib only). Paths relative to the repo root.
MODULES = [
    "wizard/__init__.py", "wizard/paths.py", "wizard/storage.py",
    "wizard/zshrc/__init__.py", "wizard/zshrc/model.py", "wizard/zshrc/scanner.py", "wizard/zshrc/parser.py",
    "wizard/zshrc/editor.py", "wizard/zshrc/masking.py", "wizard/zshrc/locate.py",
    "wizard/plugins/__init__.py", "wizard/plugins/inventory.py", "wizard/plugins/install.py",
    "wizard/art/__init__.py", "wizard/art/library.py", "wizard/art/settings.py",
    "wizard/claude/__init__.py", "wizard/claude/settings.py",
    "wizard/export/__init__.py", "wizard/export/engine.py", "wizard/export/cli.py", "wizard/export/apply.py",
]
LARGE = 5 * 1024 * 1024
MAX_MY_FILE = 256 * 1024
PAYLOAD_MARK = "__ZSH_WIZARD_PAYLOAD_BELOW__"


def walk_files(root: Path):
    """Files under root, in order, following links: a linked file or folder in the
    wizard's folders is part of the setup, so what it points to is included.
    Broken links are skipped, and a folder reached twice (a link loop) is walked once."""
    seen = set()
    for top, dirs, names in os.walk(root, followlinks=True):
        real = os.path.realpath(top)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        dirs.sort()
        for n in sorted(names):
            f = Path(top) / n
            if f.is_file():
                yield f


def home_var(value: str, home: Path) -> str:
    h = str(home).rstrip("/")
    if h and (value == h or value.startswith(h + "/")):
        return "$HOME" + value[len(h):]
    if value == "~" or value.startswith("~/"):
        return "$HOME" + value[1:]
    return value


def _expand(value: str, home: Path) -> Optional[Path]:
    v = value.strip("'\"")
    for pre in ("$HOME", "${HOME}", "~"):
        if v == pre or v.startswith(pre + "/"):
            v = str(home) + v[len(pre):]
    return Path(v) if v.startswith("/") and "$" not in v else None


def collect(paths: WizardPaths, home: Path, repo_root: Path, zshrc: bytes, rows: List[Dict[str, Any]],
            inv: Inventory, claude_path: Path) -> Tuple[dict, Dict[str, bytes]]:
    """(manifest, files to embed {payload path: bytes})."""
    p = parse(zshrc)
    files: Dict[str, bytes] = {}
    warnings: List[str] = []
    by_id = {r["id"]: r for r in rows}

    tools = [r["id"] for r in rows if r["installed"] and r["group"] != "plugins" and r["id"] != "default-shell"]

    community: Dict[str, str] = {}
    for c in inv.custom:
        if c.get("repo") and c.get("managed") != "my":
            community[str(c["name"])] = str(c["repo"])
    my: List[str] = []
    for m in inv.my:
        if not m.get("linked"):
            continue
        d = paths.plugins_my / str(m["name"])
        for f in walk_files(d):
            if f.stat().st_size <= MAX_MY_FILE and ".git" not in f.relative_to(d).parts:
                files[f"files/plugins/my/{m['name']}/{f.relative_to(d).as_posix()}"] = f.read_bytes()
        my.append(str(m["name"]))

    secrets = sorted(set(read_secret_names(paths)) | {v.name for v in p.env_vars if v.is_secret})
    env = {v.name: home_var(v.value, home) for v in p.env_vars if not v.is_secret and not is_secret_name(v.name)}

    theme: Dict[str, Any] = {}
    if p.omp is not None and not p.omp.commented:
        f = _expand(p.omp.config_path, home)
        if f is not None and f.is_file():
            try:
                json.loads(f.read_text("utf-8"))
                files[f"files/themes/{f.name}"] = f.read_bytes()
                theme["omp"] = f.name
            except (OSError, ValueError):
                warnings.append(f"The prompt theme {p.omp.config_path} isn't valid JSON, so it isn't included.")
        else:
            warnings.append(f"The prompt theme file {p.omp.config_path} wasn't found, so it isn't included.")
    if p.theme is not None and not p.theme.commented and p.theme.name:
        theme["zsh_theme"] = p.theme.name

    art: Optional[Dict[str, Any]] = None
    if p.art_lines:
        s = art_settings.load(paths)
        chosen = []
        folder = art_lib.folder(paths, s["kind"])
        if s["random"]:
            chosen = sorted(x for x in folder.iterdir() if x.is_file() and not x.name.startswith(".")) if folder.is_dir() else []
        elif s["file"]:
            f = folder / s["file"]
            chosen = [f] if f.is_file() else []
        for f in chosen:
            files[f"files/art/{folder.name}/{f.name}"] = f.read_bytes()
        art = {"settings": s, "files": [f.name for f in chosen]}
        files["files/scripts/" + art_settings.SCRIPT_NAME] = (repo_root / "assets" / art_settings.SCRIPT_NAME).read_bytes()

    claude: Dict[str, Any] = {}
    st = claude_settings.read(claude_path)
    if st["valid"] and st["data"]:
        cat = json.loads((repo_root / "assets" / "catalog" / "claude.json").read_text("utf-8"))
        sm = claude_settings.summary(st["data"], cat)
        if sm.get("model"):
            claude["model"] = sm["model"]
        if sm.get("default_mode") in {m["id"] for m in cat["permission_modes"]}:
            claude["default_mode"] = sm["default_mode"]
        if sm.get("protect_env"):
            claude["protect_env"] = True

    manifest = {
        "format": 1,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "tools": tools,
        "default_shell_zsh": bool(by_id.get("default-shell", {}).get("installed")),
        "plugins": list(p.plugins.names) if p.plugins else [],
        "community_plugins": community,
        "my_plugins": my,
        "path": [{"value": home_var(e.value, home), "position": e.position} for e in p.path_entries],
        "aliases": {a.name: home_var(a.value, home) for a in p.aliases},
        "env": env,
        "secrets": secrets,
        "theme": theme,
        "startup_art": art,
        "claude_settings": claude,
        "warnings": warnings,
    }
    return manifest, files


# --- bash ---------------------------------------------------------------------------

def _sh_cmd(entry: dict) -> str:
    cmd = entry["cmd"]
    return ("sudo " if entry.get("sudo") else "") + cmd


def _detect_sh(item: dict) -> str:
    d = item["detect"]
    sp = d.get("special")
    if sp == "oh_my_zsh":
        return '[ -f "${ZSH:-$HOME/.oh-my-zsh}/oh-my-zsh.sh" ]'
    if sp == "nerd_font":
        return ('find "$HOME/Library/Fonts" /Library/Fonts "$HOME/.local/share/fonts" "$HOME/.fonts" '
                '/usr/share/fonts /usr/local/share/fonts -maxdepth 3 -iname "*nerd*" 2>/dev/null | grep -q .')
    cmds = d.get("cmd", [])
    return " || ".join(f"command -v {shlex.quote(c)} >/dev/null 2>&1" for c in cmds) or "false"


def _install_sh(item: dict) -> str:
    """Body of install_<id>: try the catalog install entries in the platform's key order."""
    inst = item["install"]
    lines = ['  local k', '  for k in $ZW_KEYS; do', '    case "$k" in']
    for key in ("mac", "brew", "wsl", "apt", "linux", "any"):
        if key not in inst:
            continue
        e = inst[key]
        if "manual" in e:
            body = f"zw_manual {shlex.quote(e['manual'])} {shlex.quote(e.get('cmd') or '')}; return $?"
        else:
            pre = "zw_apt_update && " if key == "apt" else ""
            body = f"{pre}{_sh_cmd(e)}; return $?"
        if key == "brew":
            body = 'command -v brew >/dev/null 2>&1 || { echo "  Homebrew is needed first."; return 1; }; ' + body
        lines.append(f"      {key}) {body} ;;")
    lines += ['    esac', '  done', '  echo "  No installer for this system."', '  return 1']
    return "\n".join(lines)


def tool_functions(catalog: dict, ids: List[str]) -> str:
    out = []
    for item in catalog["items"]:
        if item["id"] not in ids:
            continue
        fn = item["id"].replace("-", "_")
        out.append(f"# {item['name']}: {item['desc']}")
        out.append(f"has_{fn}() {{ {_detect_sh(item)}; }}")
        out.append(f"install_{fn}() {{\n{_install_sh(item)}\n}}\n")
    return "\n".join(out)


SCRIPT = r'''#!/usr/bin/env bash
# =============================================================================
#  setup.sh: recreate a zsh setup made with ZSH Terminal Setup Wizard
#  Made {created}.
#
#  Usage:   bash setup.sh [--dry-run] [--yes] [--replace] [--no-install]
#                          [--abs-paths=comment|skip|add]
#
#    --dry-run     show what would change, change nothing
#    --yes         don't ask for confirmation (secrets are still asked for
#                  when there is a terminal)
#    --replace     make plugins, PATH entries and aliases match exactly
#                  (by default ones already on this machine are kept)
#    --no-install  only edit config files; don't install any programs
#    --abs-paths   PATH entries, variables and aliases that use absolute paths
#                  missing on this machine: comment (default: add them as
#                  comment lines to fix by hand), skip, or add (as they are)
#
#  What it does:
#    1. Checks the system (macOS, or Debian/Ubuntu/WSL) and Python 3.
#    2. Compares this machine with the setup below and shows the differences.
#    3. After you confirm: backs up .zshrc and the other files it touches,
#       installs missing programs, edits existing lines in place (adding new
#       ones in a marked "zsh-wizard" block), checks the result with zsh -n,
#       and restores the backup automatically if that check fails.
#
#  No passwords, API keys or tokens are in this file. If the setup uses any,
#  you are asked for them (hidden input), or you can skip them.
#  Run it as bash setup.sh (not piped), since it reads its own payload.
# =============================================================================
set -euo pipefail

ZW_DRY=0; ZW_YES=0; ZW_REPLACE=0; ZW_NO_INSTALL=0; ZW_ABS=comment
for a in "$@"; do
  case "$a" in
    --dry-run) ZW_DRY=1 ;;
    --yes|-y) ZW_YES=1 ;;
    --replace) ZW_REPLACE=1 ;;
    --no-install) ZW_NO_INSTALL=1 ;;
    --abs-paths=comment|--abs-paths=skip|--abs-paths=add) ZW_ABS="${{a#--abs-paths=}}" ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a (see --help)" >&2; exit 2 ;;
  esac
done

say()  {{ printf '%s\n' "$*"; }}
die()  {{ printf 'setup.sh: %s\n' "$*" >&2; exit 1; }}
ask()  {{ # ask "question" -> 0 for yes. Without a terminal the answer is no.
  [ "$ZW_YES" = 1 ] && return 0
  [ -r /dev/tty ] || return 1
  local r; printf '%s [y/N] ' "$1" > /dev/tty; read -r r < /dev/tty || return 1
  case "$r" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}}

# --- 1. System check ----------------------------------------------------------
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
case "$(uname -s)" in
  Darwin) ZW_OS=mac; ZW_KEYS="mac brew any" ;;
  Linux)
    if grep -qi microsoft /proc/version 2>/dev/null || [ -n "${{WSL_DISTRO_NAME:-}}" ]; then ZW_OS=wsl; else ZW_OS=linux; fi
    if ! command -v apt-get >/dev/null 2>&1 || ! grep -qiE '^(ID|ID_LIKE)=.*(debian|ubuntu)' /etc/os-release 2>/dev/null; then
      die "This script supports macOS and Debian/Ubuntu (including WSL). This system isn't one of them."
    fi
    if [ "$ZW_OS" = wsl ]; then ZW_KEYS="wsl apt linux any"; else ZW_KEYS="apt linux any"; fi ;;
  *) die "Unsupported system: $(uname -s). This script supports macOS and Debian/Ubuntu (including WSL)." ;;
esac
say "System: $ZW_OS"

if ! command -v python3 >/dev/null 2>&1; then
  if [ "$ZW_OS" = mac ]; then
    say "Python 3 is needed. macOS installs it with the Command Line Tools (Homebrew needs them too)."
    xcode-select --install || true
    die "Finish the Command Line Tools install, then run this script again."
  fi
  ask "Python 3 is needed. Install it with apt-get?" || die "Python 3 is needed."
  sudo apt-get update && sudo apt-get install -y --no-install-recommends python3
fi

# --- 2. Unpack the payload (the wizard's .zshrc editor and your files) ---------
ZW_TMP="$(mktemp -d)"
trap 'rm -rf "$ZW_TMP"' EXIT
sed -n "/^{mark}\$/,\$p" "$0" | tail -n +2 | python3 -I -c '
import base64, io, sys, zipfile
zipfile.ZipFile(io.BytesIO(base64.b64decode(sys.stdin.read()))).extractall(sys.argv[1])
' "$ZW_TMP"
[ -f "$ZW_TMP/wizard/export/apply.py" ] || die "The payload at the end of this file is missing or damaged."

# --- The setup ------------------------------------------------------------------
# Everything this script sets up. Paths use $HOME so they fit any machine.
cat > "$ZW_TMP/manifest.json" <<'ZW_MANIFEST'
{manifest}
ZW_MANIFEST

zw_apply() {{ python3 -I "$ZW_TMP/wizard/export/apply.py" "$ZW_TMP" "$@"; }}

# --- Programs -----------------------------------------------------------------------
# One function per program, with the same install commands as the wizard's
# Setup screen. has_X checks whether it's installed; install_X installs it.
ZW_APT_UPDATED=0
zw_apt_update() {{ [ "$ZW_APT_UPDATED" = 1 ] || {{ sudo apt-get update && ZW_APT_UPDATED=1; }}; }}
zw_manual() {{ # needs you at the keyboard: print the steps, offer to run the command
  say "  $1"
  [ -n "$2" ] && say "    $2"
  case "$2" in http*|"") return 1 ;; esac
  if [ -r /dev/tty ] && ask "  Run it now?"; then bash -c "$2" < /dev/tty; else return 1; fi
}}

{tools}
ZW_TOOLS="{tool_ids}"
ZW_MISSING=""
for t in $ZW_TOOLS; do
  f="${{t//-/_}}"
  "has_$f" || ZW_MISSING="$ZW_MISSING $t"
done

# --- 3. Show the differences ---------------------------------------------------------
say ""
if [ -n "$ZW_MISSING" ]; then
  if [ "$ZW_NO_INSTALL" = 1 ]; then say "Programs not installed (skipped, --no-install):$ZW_MISSING"
  else say "Programs to install:$ZW_MISSING"; fi
else
  say "Programs: everything is already installed."
fi
ZW_FLAGS="--abs-paths=$ZW_ABS"; [ "$ZW_REPLACE" = 1 ] && ZW_FLAGS="$ZW_FLAGS --replace"
zw_apply plan $ZW_FLAGS
if [ "$ZW_DRY" = 1 ]; then say ""; say "Dry run: nothing was changed."; exit 0; fi
say ""
ask "Apply these changes?" || {{ say "Nothing was changed."; exit 0; }}

# --- 4. Install programs ---------------------------------------------------------------
ZW_FAILED=""
if [ "$ZW_NO_INSTALL" = 0 ]; then
  for t in $ZW_MISSING; do
    f="${{t//-/_}}"
    say ""; say "==> Installing $t"
    if NONINTERACTIVE=1 RUNZSH=no CHSH=no "install_$f"; then
      [ "$t" = homebrew ] && for b in /opt/homebrew/bin/brew /usr/local/bin/brew {linuxbrew}; do
        [ -x "$b" ] && eval "$("$b" shellenv)" && break; done
      "has_$f" || say "  (installed; it may need a new terminal to be found)"
    else
      ZW_FAILED="$ZW_FAILED $t"; say "  ✗ $t failed"
    fi
  done
fi

# --- 5. Config files: .zshrc, plugins, theme, startup art, secrets, Claude -----------
zw_apply apply $ZW_FLAGS || ZW_FAILED="$ZW_FAILED config"

# --- 6. Default shell -------------------------------------------------------------------
if [ "{default_shell}" = 1 ] && [ "$ZW_DRY" = 0 ]; then
  ZW_ZSH="$(command -v zsh || true)"
  ZW_CUR="$(basename "${{SHELL:-}}")"
  if [ -n "$ZW_ZSH" ] && [ "$ZW_CUR" != zsh ]; then
    if [ "$ZW_YES" = 0 ] && ask "Make zsh your default shell (chsh)?"; then
      grep -qxF "$ZW_ZSH" /etc/shells || echo "$ZW_ZSH" | sudo tee -a /etc/shells >/dev/null
      chsh -s "$ZW_ZSH" || ZW_FAILED="$ZW_FAILED default-shell"
    else
      say "To make zsh your default shell later: chsh -s $ZW_ZSH"
    fi
  fi
fi

say ""
if [ -n "$ZW_FAILED" ]; then say "Done, with problems:$ZW_FAILED (see above)."; exit 1; fi
say "Done. Open a new terminal window to see your setup."
exit 0

# Below: the payload (zip, base64). It holds the wizard's .zshrc parser and
# editor (Python, standard library only) and your theme, art and plugin files.
{mark}
'''


def payload(repo_root: Path, files: Mapping[str, bytes]) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for m in MODULES:
            z.writestr(m, (repo_root / m).read_bytes())
        z.writestr("assets/catalog/claude.json", (repo_root / "assets/catalog/claude.json").read_bytes())
        z.writestr("assets/zshrc-template.zsh", (repo_root / "assets/zshrc-template.zsh").read_bytes())
        z.writestr("assets/" + art_settings.SCRIPT_NAME, (repo_root / "assets" / art_settings.SCRIPT_NAME).read_bytes())
        for name, data in sorted(files.items()):
            z.writestr(name, data)
    b = base64.b64encode(buf.getvalue()).decode("ascii")
    return "\n".join(b[i:i + 76] for i in range(0, len(b), 76)) + "\n"


def render(repo_root: Path, manifest: dict, files: Mapping[str, bytes]) -> str:
    catalog = json.loads((repo_root / "assets" / "catalog" / "tools.json").read_text("utf-8"))
    ids = [i["id"] for i in catalog["items"] if i["id"] in manifest["tools"]]
    text = json.dumps(manifest, indent=2, ensure_ascii=False)
    if "\nZW_MANIFEST\n" in "\n" + text + "\n":
        raise ValueError("manifest can't contain the heredoc marker")
    script = SCRIPT.format(
        created=manifest["created"], mark=PAYLOAD_MARK, manifest=text, tools=tool_functions(catalog, ids),
        tool_ids=" ".join(ids), linuxbrew=os.path.join("/home", "linuxbrew", ".linuxbrew", "bin", "brew"),
        default_shell="1" if manifest["default_shell_zsh"] else "0",
    )
    return script + payload(repo_root, files)


def summary(manifest: dict, files: Mapping[str, bytes]) -> Dict[str, Any]:
    size = sum(len(v) for v in files.values())
    t = manifest["theme"]
    return {
        "tools": manifest["tools"], "default_shell_zsh": manifest["default_shell_zsh"],
        "plugins": manifest["plugins"], "community_plugins": sorted(manifest["community_plugins"]),
        "my_plugins": manifest["my_plugins"], "path": [e["value"] for e in manifest["path"]],
        "aliases": sorted(manifest["aliases"]), "env": sorted(manifest["env"]), "secrets": manifest["secrets"],
        "theme": t.get("omp") or (f"ZSH_THEME={t['zsh_theme']}" if t.get("zsh_theme") else ""),
        "startup_art": manifest["startup_art"]["files"] if manifest["startup_art"] else None,
        "claude_settings": manifest["claude_settings"], "warnings": manifest["warnings"],
        "embedded_bytes": size, "large": size > LARGE,
    }
