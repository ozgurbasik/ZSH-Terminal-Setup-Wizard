"""Exact prompt previews, drawn by oh-my-posh itself.

The draft theme is written to a temp file and ``oh-my-posh print`` runs in a
small sandbox home (``~/.zsh-wizard/cache/theme-preview``) holding a sample git
project, so the path and git segments show something realistic and nothing of
the user's real folders.

Segments of type ``command`` run a program. The preview never runs them: they
are swapped for a text placeholder before oh-my-posh sees the theme.
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from wizard.paths import WizardPaths
from wizard.theme.library import dump

Runner = Callable[[List[str], Dict[str, str]], subprocess.CompletedProcess]
_ZSH_WRAP_RE = re.compile(r"%\{|%\}")
_VERSION_RE = re.compile(r"\d+\.\d+(?:\.\d+)?")
PROJECT = "my-project"


def default_run(args: List[str], env: Dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, timeout=10, env=env)


def version(exe: Optional[str], run: Runner = default_run) -> Optional[str]:
    if not exe:
        return None
    try:
        r = run([exe, "version"], dict(os.environ))
    except (OSError, subprocess.SubprocessError):
        return None
    m = _VERSION_RE.search(r.stdout.decode("utf-8", "replace") if isinstance(r.stdout, bytes) else str(r.stdout))
    return m.group(0) if m else None


def safe_copy(theme: Dict[str, Any]) -> Dict[str, Any]:
    """The theme with every program-running segment replaced by a placeholder."""
    t = copy.deepcopy(theme)
    for b in t.get("blocks", []):
        for s in b.get("segments", []) if isinstance(b, dict) else []:
            if isinstance(s, dict) and s.get("type") == "command":
                s["type"] = "text"
                s["template"] = " ⚙ command "
                s.pop("properties", None)
    for key in ("tooltips",):
        t.pop(key, None)
    return t


def sandbox(paths: WizardPaths, git: Optional[str]) -> Path:
    """The preview home, with a sample project that is a git repo when git exists."""
    home = paths.cache / "theme-preview"
    project = home / PROJECT
    project.mkdir(parents=True, exist_ok=True)
    if git and not (project / ".git").exists():
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        try:
            subprocess.run([git, "init", "-q"], cwd=project, capture_output=True, timeout=10, env=env)
            subprocess.run([git, "symbolic-ref", "HEAD", "refs/heads/main"], cwd=project,
                           capture_output=True, timeout=10, env=env)
            (project / "README.md").write_text("Sample project for the prompt preview.\n")
        except (OSError, subprocess.SubprocessError):
            pass
    return home


def _clean(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace")
    return _ZSH_WRAP_RE.sub("", text).replace("%%", "%")


def render(theme: Dict[str, Any], exe: str, paths: WizardPaths, env: Mapping[str, str],
           width: int = 100, git: Optional[str] = None, run: Runner = default_run) -> Dict[str, Any]:
    """{"primary": ansi, "right": ansi, "transient": ansi} or {"error": text}."""
    home = sandbox(paths, git if git is not None else shutil.which("git"))
    width = max(40, min(int(width), 240))
    fd, tmp = tempfile.mkstemp(dir=str(home), prefix="draft-", suffix=".omp.json")
    with os.fdopen(fd, "wb") as f:
        f.write(dump(safe_copy(theme)))
    run_env = {
        "HOME": str(home), "PATH": env.get("PATH", "/usr/bin:/bin"), "TERM": "xterm-256color",
        "LANG": env.get("LANG", "en_US.UTF-8"), "USER": env.get("USER", "you"),
        "LOGNAME": env.get("LOGNAME", env.get("USER", "you")), "COLORTERM": "truecolor",
        "POSH_THEME": tmp,
    }
    out: Dict[str, Any] = {}
    try:
        for kind in ("primary", "right", "transient"):
            args = [exe, "print", kind, "--config", tmp, "--shell", "zsh", "--pwd", str(home / PROJECT),
                    "--terminal-width", str(width), "--status", "0", "--execution-time", "1530"]
            try:
                r = run(args, run_env)
            except subprocess.TimeoutExpired:
                return {"error": "oh-my-posh took too long to draw this theme."}
            except OSError as e:
                return {"error": f"Couldn't run oh-my-posh ({e.strerror or e})."}
            if r.returncode != 0:
                err = _clean(r.stderr or r.stdout or b"").strip()[:400]
                return {"error": "oh-my-posh couldn't draw this theme" + (f": {err}" if err else ".")}
            out[kind] = _clean(r.stdout or b"")
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return out
