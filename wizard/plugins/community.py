"""The curated catalog, the full community list (awesome-zsh-plugins) and
GitHub repo stats, all cached under ~/.zsh-wizard/cache/."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from wizard.paths import WizardPaths
from wizard.plugins.inventory import valid_name, valid_repo
from wizard.plugins.net import FetchError

Fetch = Callable[..., bytes]

AWESOME_URL = "https://raw.githubusercontent.com/unixorn/awesome-zsh-plugins/main/README.md"
_ENTRY_RE = re.compile(r"^- \[([^\]]+)\]\((https://github\.com/([^/\s)]+/[^/\s)#]+))/?\)\s*-?\s*(.*)$")
GITHUB_TTL = 6 * 3600
README_TTL = 24 * 3600


def load_catalog(repo_root: Path) -> dict:
    return json.loads((repo_root / "assets" / "catalog" / "plugins.json").read_text())


def _plain(md: str) -> str:
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    return re.sub(r"[*_`]+", "", s).strip()


def parse_awesome(md: str) -> List[Dict[str, str]]:
    """Entries of the '## Plugins' section as {name, repo, description}."""
    out: List[Dict[str, str]] = []
    seen = set()
    in_plugins = False
    for line in md.splitlines():
        if line.startswith("## "):
            in_plugins = line.strip() == "## Plugins"
            continue
        if not in_plugins:
            continue
        m = _ENTRY_RE.match(line.strip())
        if not m:
            continue
        repo = m.group(3)
        if repo.endswith(".git"):
            repo = repo[:-4]
        if not valid_repo(repo) or repo.lower() in seen:
            continue
        seen.add(repo.lower())
        out.append({"name": m.group(1).strip(), "repo": repo, "url": f"https://github.com/{repo}",
                    "description": _plain(m.group(4))[:300]})
    return out


def _read_json(p: Path) -> Optional[dict]:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _write_json(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(p)


def community_list(paths: WizardPaths, fetch: Fetch, refresh: bool = False) -> dict:
    cache = paths.cache / "community-plugins.json"
    cached = None if refresh else _read_json(cache)
    if cached and isinstance(cached.get("items"), list):
        return cached
    md = fetch(AWESOME_URL).decode("utf-8", "replace")
    items = parse_awesome(md)
    if not items:
        raise FetchError("the community list had no plugins (format changed?)")
    data = {"fetched_at": int(time.time()), "source": "unixorn/awesome-zsh-plugins", "items": items}
    _write_json(cache, data)
    return data


def github_stats(paths: WizardPaths, fetch: Fetch, repo: str) -> dict:
    if not valid_repo(repo):
        raise ValueError("invalid repo")
    cache_p = paths.cache / "github-stats.json"
    cache = _read_json(cache_p) or {}
    hit = cache.get(repo)
    now = int(time.time())
    if hit and now - hit.get("at", 0) < GITHUB_TTL:
        return hit["data"]
    raw = json.loads(fetch(f"https://api.github.com/repos/{repo}", accept="application/vnd.github+json"))
    data = {
        "stars": raw.get("stargazers_count"),
        "pushed_at": (raw.get("pushed_at") or "")[:10],
        "description": (raw.get("description") or "")[:300],
        "archived": bool(raw.get("archived")),
        "url": f"https://github.com/{repo}",
    }
    cache[repo] = {"at": now, "data": data}
    _write_json(cache_p, cache)
    return data


def remote_readme(paths: WizardPaths, fetch: Fetch, repo: str) -> str:
    if not valid_repo(repo):
        raise ValueError("invalid repo")
    p = paths.cache / "readmes" / (repo.replace("/", "__") + ".md")
    try:
        if time.time() - p.stat().st_mtime < README_TTL:
            return p.read_text(errors="replace")
    except OSError:
        pass
    last: Optional[Exception] = None
    for name in ("README.md", "readme.md", "README"):
        try:
            text = fetch(f"https://raw.githubusercontent.com/{repo}/HEAD/{name}").decode("utf-8", "replace")
        except FetchError as e:
            last = e
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return text
    raise FetchError(str(last) if last else "no README found")


__all__ = ["load_catalog", "parse_awesome", "community_list", "github_stats", "remote_readme",
           "valid_name", "AWESOME_URL"]
