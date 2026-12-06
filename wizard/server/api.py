from __future__ import annotations

import dataclasses
import json
import os
import re
import shlex
import secrets as secrets_mod
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse as _JSONResponse
from fastapi.responses import Response

from wizard.art import giphy as art_giphy
from wizard.art import library as art_lib
from wizard.art import settings as art_settings
from wizard.art import textart
from wizard.claude import connection as claude_conn
from wizard.claude import settings as claude_settings
from wizard.export import build as export_build
from wizard.export import package as export_pkg
from wizard.export.engine import Target as ExportTarget
from wizard.paths import WizardPaths
from wizard.setup import checklist as setup_checklist
from wizard.setup import platform as setup_platform
from wizard.setup import runner as setup_runner
from wizard.theme import fonts as theme_fonts
from wizard.theme import library as theme_lib
from wizard.theme import render as theme_render
from wizard.plugins import community as plugin_community
from wizard.plugins import install as plugin_install
from wizard.plugins.inventory import omz_dirs, readme_path, scan, valid_name, valid_repo
from wizard.plugins.net import FetchError
from wizard.storage import (
    SECRETS_LABEL,
    SecretsBackupError,
    StaleFileError,
    VerifyError,
    create_backup,
    file_hash,
    list_backups,
    read_secret_names,
    restore_backup,
    restore_secrets,
    safe_save,
    secret_changes,
    snapshot_secrets,
    write_secrets,
    _read_secrets,
)
from wizard.zshrc.editor import ChangeError, apply_changes
from wizard.zshrc.locate import ZshrcLocation, locate_zshrc, login_files
from wizard.zshrc.masking import mask_text, mask_value, masked_diff
from wizard.zshrc.parser import ART_CMD_RE, effective_path_order, parse, path_exists


def _clean(o: Any) -> Any:
    """Make every string valid UTF-8 (masking has already happened)."""
    if isinstance(o, str):
        return o.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    if isinstance(o, list):
        return [_clean(x) for x in o]
    if isinstance(o, dict):
        return {_clean(k): _clean(v) for k, v in o.items()}
    return o


class JSONResponse(_JSONResponse):
    def render(self, content: Any) -> bytes:
        return super().render(_clean(content))


_HIDDEN = "This value is hidden for safety — type the full new value to change it."


def _err(status: int, detail: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"detail": mask_text(detail), **extra}, status_code=status)


def build_router(
    paths: WizardPaths,
    home: Path,
    env: Mapping[str, str],
    repo_root: Path,
    zsh_check: Callable,
    zsh_probe: Callable,
    fetch: Callable = None,
    git: Callable = None,
    which: Callable = shutil.which,
    setup_exec: Optional[Callable] = None,
    platform: Optional[Any] = None,
    user_shell: Optional[str] = None,
) -> APIRouter:
    if fetch is None:
        from wizard.plugins.net import fetch
    git = git or plugin_install.default_git
    router = APIRouter(prefix="/api", default_response_class=JSONResponse)
    template = repo_root / "assets" / "zshrc-template.zsh"

    def display_path(p: Path) -> str:
        try:
            return "~/" + p.relative_to(home).as_posix()
        except ValueError:
            return str(p)

    def secret_updates(secrets: Dict[str, Optional[str]]) -> Dict[str, Optional[str]]:
        """Only the updates that change the secrets file (no deletes of absent names)."""
        names = {c["name"] for c in secret_changes(paths, secrets)}
        return {k: v for k, v in secrets.items() if k in names}

    def other_files(secrets: Dict[str, Optional[str]]) -> List[Dict[str, Any]]:
        changes = secret_changes(paths, secrets)
        if not changes:
            return []
        return [{"path": display_path(paths.secrets_file), "label": "Secrets file",
                 "changes": changes}]

    def loc() -> ZshrcLocation:
        return locate_zshrc(env, home, zsh_probe)

    def current(l: ZshrcLocation) -> Tuple[bytes, str]:
        """(bytes the state is built from, hash safe_save will compare against).

        The file is read exactly once so data and hash always agree."""
        on_disk = l.real_path.read_bytes() if l.real_path.exists() else None
        data = on_disk if on_disk is not None else template.read_bytes()
        return data, file_hash(on_disk or b"")

    def build_state(l: ZshrcLocation) -> dict:
        data, base_hash = current(l)
        p = parse(data)
        login = []
        for f in login_files(l):
            try:
                lp = parse(f.read_bytes())
            except OSError:
                continue
            for e in lp.path_entries:
                login.append({
                    "file": str(f), "value": e.value, "position": e.position,
                    "exists": path_exists(e.value, home),
                })
        env_vars = [
            {"id": v.id, "name": v.name,
             "value": mask_value(v.value) if v.is_secret else v.value,
             "value_masked": bool(v.is_secret),
             "is_secret": v.is_secret, "location": "zshrc"}
            for v in p.env_vars
        ]
        for name in read_secret_names(paths):
            env_vars.append({"id": f"secret:{name}", "name": name, "value": "••••",
                             "value_masked": True, "is_secret": True, "location": "secrets"})
        return {
            "zshrc": {"path": str(l.path), "real_path": str(l.real_path),
                      "is_symlink": l.is_symlink, "exists": l.exists},
            "base_hash": base_hash,
            "path_entries": [
                {"id": e.id, "value": e.value, "position": e.position,
                 "exists": path_exists(e.value, home), "in_wizard_block": e.in_wizard_block}
                for e in p.path_entries
            ],
            "effective_order": effective_path_order(p.path_entries),
            "aliases": [{"id": a.id, "name": a.name, "value": mask_text(a.value),
                         "value_masked": mask_text(a.value) != a.value,
                         "in_wizard_block": a.in_wizard_block} for a in p.aliases],
            "env_vars": env_vars,
            "other": [{"start": o.start, "end": o.end, "text": mask_text(o.text)} for o in p.other],
            "plugins": list(p.plugins.names) if p.plugins else None,
            "theme": dataclasses.asdict(p.theme) if p.theme else None,
            "omp": dataclasses.asdict(p.omp) if p.omp else None,
            "login_path_entries": login,
        }

    async def body_of(request: Request) -> Optional[Dict[str, Any]]:
        try:
            b = await request.json()
        except Exception:
            return None
        return b if isinstance(b, dict) else None

    @router.get("/state")
    def get_state():
        return build_state(loc())

    async def _prepare(request: Request):
        """Shared preview/apply front half. Returns (error_response | None, ctx)."""
        b = await body_of(request)
        if b is None or not isinstance(b.get("base_hash"), str) or not isinstance(b.get("changes"), list):
            return _err(422, "Invalid request body"), None
        for ch in b["changes"]:
            if (isinstance(ch, dict) and ch.get("op") in ("alias.set", "env.set")
                    and isinstance(ch.get("value"), str) and "••••" in ch["value"]):
                return JSONResponse({"detail": _HIDDEN}, status_code=422), None
        l = loc()
        data, cur_hash = current(l)
        if cur_hash != b["base_hash"]:
            return JSONResponse({"detail": "stale"}, status_code=409), None
        try:
            result = apply_changes(parse(data), b["changes"], home)
        except ChangeError as e:
            return _err(422, str(e)), None
        return None, (l, data, result, b["base_hash"])

    @router.post("/preview")
    async def preview(request: Request):
        err, ctx = await _prepare(request)
        if err:
            return err
        _, data, result, _ = ctx
        changes = (await body_of(request) or {}).get("changes") or []
        return {"diff": masked_diff(data, result.data, "zshrc"),
                "warnings": result.warnings + plugin_warnings(data, changes) + theme_warnings(changes),
                "other_files": other_files(result.secrets)}

    @router.post("/apply")
    async def apply(request: Request):
        err, ctx = await _prepare(request)
        if err:
            return err
        l, _, result, base_hash = ctx
        updates = secret_updates(result.secrets)
        snapshot: Optional[bytes] = None
        if updates:
            # The secrets file is part of the save: back it up, and put it back
            # exactly as it was if anything after this point fails.
            snapshot = snapshot_secrets(paths)
            try:
                if snapshot is not None:
                    create_backup(paths, paths.secrets_file, SECRETS_LABEL)
                write_secrets(paths, updates)
            except ValueError as e:
                restore_secrets(paths, snapshot)
                return _err(422, str(e))
            except OSError as e:
                restore_secrets(paths, snapshot)
                return _err(500, f"Couldn't write the secrets file — nothing was changed ({e.strerror or e})")
        try:
            res = safe_save(l, result.data, base_hash, paths, zsh_check)
        except BaseException as e:
            if updates:
                try:
                    restore_secrets(paths, snapshot)
                except Exception as re_err:
                    msg = re_err.strerror if isinstance(re_err, OSError) and re_err.strerror else str(re_err)
                    return _err(500, "Saving failed, and the secrets file "
                                     f"{display_path(paths.secrets_file)} couldn't be put back ({msg}). "
                                     "A copy from before this save is in "
                                     f"{display_path(paths.backups)}.")
            if isinstance(e, StaleFileError):
                return JSONResponse({"detail": "stale"}, status_code=409)
            if isinstance(e, VerifyError):
                return JSONResponse(
                    {"detail": "zsh syntax check failed — nothing was changed",
                     "stderr": mask_text(e.stderr)},
                    status_code=422,
                )
            if isinstance(e, Exception):
                msg = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
                return _err(500, f"Saving failed: {msg}")
            raise
        return {"backup_id": res.backup_id, "verified": res.verified,
                "warning": res.warning, "state": build_state(loc())}

    @router.get("/backups")
    def backups():
        return [{"id": b.id, "label": b.label, "created": b.created.isoformat()}
                for b in list_backups(paths)]

    @router.post("/backups/{backup_id}/restore")
    def restore(backup_id: str):
        l = loc()
        try:
            restore_backup(paths, backup_id, l.path)
        except SecretsBackupError:
            return _err(422, "This is a backup of the secrets file, not of .zshrc, so it can't be "
                             "restored here. Copy it back to "
                             f"{display_path(paths.secrets_file)} by hand if you need it.")
        except (ValueError, FileNotFoundError):
            return JSONResponse({"detail": "not found"}, status_code=404)
        return {"state": build_state(loc())}

    @router.post("/path/check")
    async def path_check(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("value"), str):
            return _err(422, "Invalid request body")
        return {"exists": path_exists(b["value"], home)}

    # --- plugins ---------------------------------------------------------------

    catalog = plugin_community.load_catalog(repo_root)
    catalog_by_name = {c["name"]: c for c in catalog["plugins"]}

    def omz_for(data: bytes):
        p = parse(data)
        zvars = {v.name: v.value for v in p.env_vars if not v.is_secret}
        return omz_dirs(home, env, zvars), p

    def inventory():
        data, _ = current(loc())
        omz, p = omz_for(data)
        return scan(paths, omz), p

    def plugin_warnings(data: bytes, changes: List[Any]) -> List[str]:
        names = None
        for ch in changes:
            if isinstance(ch, dict) and ch.get("op") == "plugins.set" and isinstance(ch.get("names"), list):
                names = [n for n in ch["names"] if isinstance(n, str)]
        if names is None:
            return []
        omz, _ = omz_for(data)
        out: List[str] = []
        if not omz.installed:
            return ["oh-my-zsh doesn't seem to be installed, so these plugins won't load until it is."]
        inv = scan(paths, omz)
        missing = [n for n in names if not inv.installed(n)]
        if missing:
            out.append("Not installed yet, so oh-my-zsh will report \"plugin not found\": " + ", ".join(missing))
        lasts = [n for n in names if catalog_by_name.get(n, {}).get("last")]
        if len(lasts) > 1:
            out.append("Use only one of " + " and ".join(lasts) + "; they do the same job and conflict.")
        elif lasts and names[-1] != lasts[0]:
            out.append(f"{lasts[0]} should be last in the list so it can see everything loaded before it.")
        for n in names:
            for tool in catalog_by_name.get(n, {}).get("needs", []):
                if which(tool) is None:
                    out.append(f"The {n} plugin needs the '{tool}' program, which isn't installed.")
        return out

    @router.get("/plugins")
    def plugins_overview():
        inv, p = inventory()
        omz = inv.omz
        return {
            "omz": {"installed": omz.installed,
                    "zsh": display_path(omz.zsh) if omz.zsh else None,
                    "custom": display_path(omz.custom) if omz.custom else None},
            "enabled": list(p.plugins.names) if p.plugins else None,
            "catalog": [dict(c, url=f"https://github.com/{c['repo']}") if c.get("repo") else c
                        for c in catalog["plugins"]],
            "stars_snapshot": catalog.get("stars_snapshot"),
            "builtin": inv.builtin,
            "custom": [dict(c, url=f"https://github.com/{c['repo']}" if c.get("repo") else None)
                       for c in inv.custom],
            "my": inv.my,
            "folders": {"my": display_path(paths.plugins_my),
                        "community": display_path(paths.plugins_community)},
            "has_git": which("git") is not None,
            "missing_tools": sorted({t for c in catalog["plugins"] for t in c.get("needs", [])
                                     if which(t) is None}),
        }

    @router.get("/plugins/readme")
    def plugin_readme(name: str = "", repo: str = ""):
        if name and not valid_name(name):
            return _err(422, "Invalid plugin name")
        if repo and not valid_repo(repo):
            return _err(422, "Invalid repository")
        inv, _ = inventory()
        omz = inv.omz
        if name:
            for root in (omz.custom / "plugins" if omz.custom else None,
                         omz.zsh / "plugins" if omz.zsh else None, paths.plugins_my):
                if root is None:
                    continue
                rp = readme_path(root / name)
                if rp is not None:
                    try:
                        return {"text": rp.read_text(errors="replace")[:200_000], "source": "local"}
                    except OSError:
                        pass
        if repo:
            try:
                return {"text": plugin_community.remote_readme(paths, fetch, repo)[:200_000],
                        "source": "github"}
            except FetchError as e:
                return _err(502, f"Couldn't download the README ({e}). Are you offline?")
        return {"text": "", "source": None}

    @router.get("/plugins/community")
    def plugins_community(refresh: int = 0):
        try:
            return plugin_community.community_list(paths, fetch, refresh=bool(refresh))
        except FetchError as e:
            return _err(502, f"Couldn't download the community plugin list ({e}). Are you offline?")

    @router.get("/plugins/github")
    def plugin_github(repo: str = ""):
        if not valid_repo(repo):
            return _err(422, "Invalid repository")
        try:
            return plugin_community.github_stats(paths, fetch, repo)
        except (FetchError, ValueError) as e:
            return _err(502, f"Couldn't reach GitHub ({e}).")

    def _install_args(b: Optional[Dict[str, Any]]):
        if b is None or not isinstance(b.get("name"), str) or not isinstance(b.get("repo"), str):
            return None
        return b["name"], b["repo"]

    @router.post("/plugins/install")
    async def plugin_install_route(request: Request):
        b = await body_of(request)
        args = _install_args(b)
        if args is None:
            return _err(422, "Invalid request body")
        inv, _ = inventory()
        try:
            if b.get("dry_run"):
                plan = plugin_install.plan_install(paths, inv.omz, *args, inv.builtin_names)
            else:
                plan = plugin_install.install(paths, inv.omz, *args, inv.builtin_names, git)
        except plugin_install.InstallError as e:
            return _err(422, str(e))
        except OSError as e:
            return _err(500, f"Install failed: {e.strerror or e}")
        return {"name": plan.get("name", args[0]), "command": shlex.join(plan["command"]),
                "dest": display_path(Path(plan["dest"])),
                "link": display_path(Path(plan["link"]))}

    @router.post("/plugins/uninstall")
    async def plugin_uninstall_route(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("name"), str):
            return _err(422, "Invalid request body")
        inv, p = inventory()
        try:
            plugin_install.uninstall(paths, inv.omz, b["name"], list(p.plugins.names) if p.plugins else [])
        except plugin_install.InstallError as e:
            return _err(422, str(e))
        except OSError as e:
            return _err(500, f"Uninstall failed: {e.strerror or e}")
        return {"ok": True}

    @router.post("/plugins/my")
    async def plugin_my_route(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("name"), str) or b.get("action") not in ("create", "link"):
            return _err(422, "Invalid request body")
        inv, _ = inventory()
        fn = plugin_install.create_my if b["action"] == "create" else plugin_install.link_my
        try:
            r = fn(paths, inv.omz, b["name"], inv.builtin_names)
        except plugin_install.InstallError as e:
            return _err(422, str(e))
        except OSError as e:
            return _err(500, f"Failed: {e.strerror or e}")
        return {"dest": display_path(Path(r["dest"])), "link": display_path(Path(r["link"]))}

    # --- startup art -------------------------------------------------------------

    art_sites = json.loads((repo_root / "assets" / "catalog" / "art-sites.json").read_text())
    _MEDIA_TYPES = {".gif": "image/gif", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
                    ".txt": "text/plain; charset=utf-8"}
    _ART_FILE_RE = re.compile(r"""(?:^|\s)["']?((?:~|\$HOME|\$\{HOME\}|/)[^\s"']*\.(?:gif|png|jpe?g|webp|txt|ans|asc))["']?""", re.I)

    def _expand_home(v: str) -> Optional[Path]:
        v = re.sub(r"^(~|\$HOME|\$\{HOME\})(?=/)", str(home), v)
        return Path(v) if v.startswith("/") and "$" not in v else None

    def art_lines(p) -> List[Dict[str, Any]]:
        out = []
        for ln in p.scanned.lines:
            t = ln.text.strip()
            if (not ln.top_level or ln.foreign_block is not None or t.startswith("#")
                    or ln.index in p.art_lines or not ART_CMD_RE.search(ln.text)):
                continue
            m = _ART_FILE_RE.search(ln.text)
            f = _expand_home(m.group(1)) if m else None
            out.append({"index": ln.index, "text": mask_text(ln.text),
                        "file": f.name if f else None, "file_exists": bool(f and f.is_file())})
        return out

    @router.get("/art")
    def art_overview():
        data, _ = current(loc())
        p = parse(data)
        return {
            "library": art_lib.listing(paths),
            "settings": art_settings.load(paths),
            "enabled": bool(p.art_lines),
            "existing": art_lines(p),
            "terminal": art_settings.terminal_info(env, which),
            "folders": {"gif": display_path(paths.art_gifs), "image": display_path(paths.art_images),
                        "text": display_path(paths.art_text)},
            "sites": art_sites,
            "fonts": textart.FONTS,
            "colors": textart.COLORS,
            "giphy_key": art_giphy.KEY_NAME in read_secret_names(paths),
        }

    @router.get("/art/file")
    def art_file(kind: str = "", name: str = ""):
        try:
            f = art_lib.resolve(paths, kind, name)
        except art_lib.ArtError as e:
            return _err(404, str(e))
        return Response(f.read_bytes(), media_type=_MEDIA_TYPES.get(f.suffix.lower(), "application/octet-stream"),
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @router.post("/art/upload")
    async def art_upload(request: Request, kind: str = "", name: str = ""):
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > art_lib.MAX_MEDIA:
            return _err(413, "That file is larger than 20 MB.")
        data = await request.body()
        if not data:
            return _err(422, "The file is empty.")
        try:
            k, n = art_lib.save_bytes(paths, data, name, kind or None)
        except art_lib.ArtError as e:
            return _err(422, str(e))
        return {"kind": k, "name": n}

    @router.post("/art/download")
    async def art_download(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("url"), str):
            return _err(422, "Invalid request body")
        url = art_giphy.media_url(b["url"])
        if not url.startswith("https://") or len(url) > 2000:
            return _err(422, "Paste a link that starts with https://")
        try:
            data = fetch(url, timeout=30, max_bytes=art_lib.MAX_MEDIA)
        except FetchError as e:
            return _err(502, f"Couldn't download that link ({e}).")
        base = url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1] or "download"
        if "giphy.com" in url:
            base = "giphy-" + base
        try:
            k, n = art_lib.save_bytes(paths, data, base, "text" if base.lower().endswith(".txt") else None)
        except art_lib.ArtError as e:
            return _err(422, f"{e} (Use a direct link to the file, not to a web page.)")
        return {"kind": k, "name": n}

    @router.post("/art/import")
    async def art_import(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("index"), int):
            return _err(422, "Invalid request body")
        data, _ = current(loc())
        match = [x for x in art_lines(parse(data)) if x["index"] == b["index"]]
        if not match:
            return _err(409, "That line changed. Reload and try again.")
        m = _ART_FILE_RE.search(parse(data).scanned.lines[b["index"]].text)
        f = _expand_home(m.group(1)) if m else None
        if f is None or not f.is_file():
            return _err(422, "The file in that line wasn't found.")
        if f.stat().st_size > art_lib.MAX_MEDIA:
            return _err(422, "That file is larger than 20 MB.")
        try:
            k, n = art_lib.save_bytes(paths, f.read_bytes(), f.name, "text" if f.suffix.lower() in (".txt", ".ans", ".asc") else None)
        except art_lib.ArtError as e:
            return _err(422, str(e))
        return {"kind": k, "name": n}

    @router.post("/art/delete")
    async def art_delete(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("kind"), str) or not isinstance(b.get("name"), str):
            return _err(422, "Invalid request body")
        s = art_settings.load(paths)
        if s["kind"] == b["kind"] and s["file"] == b["name"]:
            return _err(422, "This is your current startup art. Pick another one first.")
        try:
            art_lib.delete(paths, b["kind"], b["name"])
        except art_lib.ArtError as e:
            return _err(404, str(e))
        return {"ok": True}

    @router.post("/art/settings")
    async def art_save_settings(request: Request):
        b = await body_of(request)
        if b is None:
            return _err(422, "Invalid request body")
        try:
            return {"settings": art_settings.save(paths, b, home, repo_root)}
        except art_lib.ArtError as e:
            return _err(422, str(e))
        except OSError as e:
            return _err(500, f"Couldn't save the settings ({e.strerror or e}).")

    @router.post("/art/text")
    async def art_text(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("text"), str):
            return _err(422, "Invalid request body")
        try:
            art = textart.render(b["text"], str(b.get("font", "ansi_shadow")), str(b.get("color", "none")),
                                 b.get("hex") if isinstance(b.get("hex"), str) else None)
        except textart.TextArtError as e:
            return _err(422, str(e))
        out: Dict[str, Any] = {"art": art}
        if b.get("save"):
            name = b.get("name") if isinstance(b.get("name"), str) and b.get("name") else b["text"]
            k, n = art_lib.save_bytes(paths, art.encode("utf-8"), name + ".txt", "text")
            out.update(kind=k, name=n)
        return out

    @router.post("/art/giphy/key")
    async def giphy_key(request: Request):
        b = await body_of(request)
        if b is None:
            return _err(422, "Invalid request body")
        key = b.get("key")
        if key is not None and not art_giphy.valid_key(key):
            return _err(422, "That doesn't look like a Giphy API key.")
        try:
            write_secrets(paths, {art_giphy.KEY_NAME: key})
        except (OSError, ValueError) as e:
            return _err(500, "Couldn't save the key.")
        return {"giphy_key": key is not None}

    @router.get("/art/giphy/search")
    def giphy_search(q: str = "", offset: int = 0):
        key = _read_secrets(paths).get(art_giphy.KEY_NAME)
        if not key:
            return _err(422, "Add your free Giphy API key first.")
        try:
            return art_giphy.search(key, q, offset, fetch)
        except FetchError as e:
            return _err(502, str(e))

    # --- prompt theme ------------------------------------------------------------

    segment_catalog = json.loads((repo_root / "assets" / "catalog" / "omp-segments.json").read_text("utf-8"))
    _version_cache: Dict[str, Optional[str]] = {}

    def omp_version(exe: Optional[str]) -> Optional[str]:
        if exe and exe not in _version_cache:
            _version_cache[exe] = theme_render.version(exe)
        return _version_cache.get(exe) if exe else None

    def theme_ctx():
        data, _ = current(loc())
        p = parse(data)
        active = theme_lib.expand(p.omp.config_path, home, env) if p.omp else None
        return p, active, theme_lib.official_dir(env, which, home)

    def source_of(f: Path, official: Optional[Path]) -> str:
        for src, folder in theme_lib.folders(paths, repo_root, official).items():
            if folder is not None and f.parent == folder:
                return src
        return "other"

    def writable(f: Optional[Path], official: Optional[Path]) -> bool:
        return bool(f and f.name.endswith(".json") and f.is_file() and not f.is_symlink()
                    and source_of(f, official) in ("mine", "other")
                    and os.access(f, os.W_OK))

    def theme_warnings(changes: List[Any]) -> List[str]:
        out: List[str] = []
        for ch in changes:
            if isinstance(ch, dict) and ch.get("op") == "theme.omp_set" and isinstance(ch.get("config"), str):
                if which("oh-my-posh") is None:
                    out.append("oh-my-posh isn't installed, so this theme won't show until it is "
                               "(see ohmyposh.dev for the one-line install).")
                f = theme_lib.expand(ch["config"], home, env)
                if f is not None and not f.is_file():
                    out.append(f"The theme file {display_path(f)} doesn't exist yet.")
        return out

    @router.get("/theme")
    def theme_overview():
        p, active, official = theme_ctx()
        exe = which("oh-my-posh")
        act = None
        if p.omp:
            act = {"config_path": mask_text(p.omp.config_path), "commented": p.omp.commented,
                   "file": display_path(active) if active else None,
                   "name": active.name if active else p.omp.config_path.rsplit("/", 1)[-1],
                   "exists": bool(active and active.is_file()),
                   "source": source_of(active, official) if active else "other",
                   "writable": writable(active, official)}
        return {
            "omp": {"installed": exe is not None, "version": omp_version(exe)},
            "active": act,
            "zsh_theme": dataclasses.asdict(p.theme) if p.theme else None,
            "themes": theme_lib.listing(paths, repo_root, official),
            "folders": {"mine": display_path(paths.themes),
                        "official": display_path(official) if official else None},
            "nerd_fonts": theme_fonts.nerd_fonts(home),
            "segments": segment_catalog["segments"],
            "install": {
                "omp": ("brew install jandedobbeleer/oh-my-posh/oh-my-posh" if which("brew")
                        else "curl -s https://ohmyposh.dev/install.sh | bash -s"),
                "font": "oh-my-posh font install meslo" if exe else
                        ("brew install --cask font-meslo-lg-nerd-font" if which("brew") else None),
                "docs": "https://ohmyposh.dev/docs/segments/",
            },
        }

    @router.get("/theme/load")
    def theme_load(id: str = ""):
        _, active, official = theme_ctx()
        try:
            f = theme_lib.resolve(id, paths, repo_root, official, active)
            theme = theme_lib.load(f)
        except theme_lib.ThemeError as e:
            return _err(422, str(e))
        return {"id": id, "theme": theme, "file": f.name, "label": theme_lib.label(f.name),
                "source": "active" if id == "active" else id.split(":", 1)[0],
                "writable": writable(f, official) if id == "active" else id.startswith("mine:")}

    @router.post("/theme/render")
    async def theme_render_route(request: Request):
        b = await body_of(request)
        if b is None:
            return _err(422, "Invalid request body")
        exe = which("oh-my-posh")
        if exe is None:
            return _err(422, "oh-my-posh isn't installed, so only the quick preview is available.")
        try:
            theme = theme_lib.check(b.get("theme"))
        except theme_lib.ThemeError as e:
            return _err(422, str(e))
        width = b.get("width") if isinstance(b.get("width"), int) and not isinstance(b.get("width"), bool) else 100
        return theme_render.render(theme, exe, paths, env, width)

    @router.post("/theme/save")
    async def theme_save(request: Request):
        b = await body_of(request)
        if b is None or b.get("target") not in ("mine", "active"):
            return _err(422, "Invalid request body")
        _, active, official = theme_ctx()
        try:
            if b["target"] == "active":
                if not writable(active, official):
                    raise theme_lib.ThemeError("Your current theme file can't be overwritten here. Save it as a new theme instead.")
                dest = active
            else:
                dest = paths.themes / theme_lib.slug(str(b.get("name") or ""))
            prev = theme_lib.save(paths, b.get("theme"), dest, overwrite=b["target"] == "active" or bool(b.get("overwrite")))
        except theme_lib.ThemeError as e:
            return _err(422, str(e))
        except OSError as e:
            return _err(500, f"Couldn't save the theme ({e.strerror or e}).")
        return {"id": "active" if b["target"] == "active" else f"mine:{dest.name}",
                "file": display_path(dest), "name": dest.name,
                "config": theme_lib.zshrc_value(dest, home),
                "backup": display_path(prev) if prev else None,
                "themes": theme_lib.listing(paths, repo_root, official)}

    @router.post("/theme/delete")
    async def theme_delete(request: Request):
        b = await body_of(request)
        if b is None or not isinstance(b.get("id"), str) or not b["id"].startswith("mine:"):
            return _err(422, "Only your own saved themes can be deleted.")
        _, active, official = theme_ctx()
        try:
            f = theme_lib.resolve(b["id"], paths, repo_root, official, active)
        except theme_lib.ThemeError as e:
            return _err(404, str(e))
        if active is not None and f == active:
            return _err(422, "This is the theme your prompt uses. Switch to another one first.")
        theme_lib.backup(paths, f)
        f.unlink()
        return {"themes": theme_lib.listing(paths, repo_root, official)}

    # --- setup checklist -------------------------------------------------------------

    setup_exec = setup_exec or setup_runner.default_exec
    plat = platform or setup_platform.detect(env, home)
    tools_catalog = setup_checklist.load_catalog(repo_root)
    jobs: Dict[str, setup_runner.Job] = {}

    def which_on_path(name: str) -> Optional[str]:
        if which is shutil.which:
            return shutil.which(name, path=os.pathsep.join(plat.search_path))
        return which(name)

    def checklist() -> setup_checklist.Checklist:
        return setup_checklist.Checklist(tools_catalog, plat, paths, home, lambda: inventory()[0].omz,
                                         user_shell=user_shell, which=which_on_path)

    def running_job() -> Optional[setup_runner.Job]:
        return next((j for j in jobs.values() if not j.done), None)

    def install_plugin_step(step, log) -> None:
        inv, _ = inventory()  # re-read: oh-my-zsh may have been installed earlier in this job
        name = step.item
        if inv.installed(name):
            log(f"{name} is already installed.")
            return
        try:
            res = plugin_install.install(paths, inv.omz, name, step.plugin, inv.builtin_names, git)
        except plugin_install.InstallError as e:
            raise RuntimeError(str(e))
        log(f"Installed to {display_path(Path(res['dest']))}, linked as {display_path(Path(res['link']))}")

    @router.get("/setup")
    def setup_overview():
        j = running_job()
        return {
            "platform": {"os": plat.os, "pretty": plat.pretty, "pkg": plat.pkg, "supported": plat.supported},
            "groups": tools_catalog["groups"],
            "items": checklist().overview(),
            "job": j.id if j else None,
        }

    @router.post("/setup/plan")
    async def setup_plan(request: Request):
        b = await body_of(request)
        if b is None:
            return _err(422, "Invalid request body")
        try:
            plan = checklist().plan(b.get("ids"))
        except setup_checklist.PlanError as e:
            return _err(422, str(e))
        return {"items": plan.items, "needs_sudo": plan.needs_sudo,
                "steps": [{"item": s.item, "label": s.label, "sudo": s.sudo} for s in plan.steps]}

    @router.post("/setup/install")
    async def setup_install(request: Request):
        b = await body_of(request)
        if b is None:
            return _err(422, "Invalid request body")
        if running_job():
            return _err(423, "An install is already running. Wait for it to finish.")
        try:
            plan = checklist().plan(b.get("ids"))
        except setup_checklist.PlanError as e:
            return _err(422, str(e))
        rows = {r["id"]: r for r in checklist().overview()}
        for i in plan.items:
            if rows[i].get("confirm") and b.get("confirm") is not True:
                return _err(422, f"Please confirm: {rows[i]['name']}.", need_confirm=True)
        password = b.get("password")
        if password is not None and (not isinstance(password, str) or "\n" in password or len(password) > 1024):
            return _err(422, "Invalid password")
        if plan.needs_sudo:
            if not setup_runner.sudo_check(None, setup_exec):
                if not password:
                    return _err(422, "Your password is needed for sudo.", need_password=True)
                if not setup_runner.sudo_check(password, setup_exec):
                    return _err(422, "That password didn't work for sudo.", need_password=True)
            else:
                password = None
        else:
            password = None
        job_env = dict(env, HOME=str(home), PATH=os.pathsep.join(plat.search_path), NONINTERACTIVE="1",
                       DEBIAN_FRONTEND="noninteractive", HOMEBREW_NO_ENV_HINTS="1", RUNZSH="no", CHSH="no")
        job = setup_runner.Job(plan, job_env, password, install_plugin_step, setup_exec)
        for old in [k for k, v in jobs.items() if v.done]:
            del jobs[old]
        jobs[job.id] = job
        job.start()
        return {"job": job.id}

    @router.get("/setup/job/{job_id}")
    def setup_job(job_id: str, since: int = 0):
        j = jobs.get(job_id)
        if j is None:
            return _err(404, "No such install job.")
        return j.snapshot(max(0, since))

    # --- Claude Code ---------------------------------------------------------------------

    claude_catalog = claude_conn.load_catalog(repo_root)

    def claude_state() -> dict:
        data, _ = current(loc())
        parsed = parse(data)
        sp = claude_settings.settings_path(home, env)
        st = claude_settings.read(sp)
        sdata = st["data"] or {}
        senv = sdata.get("env") if isinstance(sdata.get("env"), dict) else {}
        return {
            "installed": which_on_path("claude"),
            "methods": claude_catalog["methods"], "pins": claude_catalog["pins"],
            "permission_modes": claude_catalog["permission_modes"],
            "connection": claude_conn.current(claude_catalog, parsed, read_secret_names(paths), senv),
            "settings": {
                "path": display_path(sp), "exists": st["exists"], "valid": st["valid"], "error": st["error"],
                "hash": st["hash"], "summary": claude_settings.summary(st["data"], claude_catalog),
                "text": claude_settings.masked_text(st["data"]) if st["data"] else "",
            },
        }

    @router.get("/claude")
    def claude_overview():
        return claude_state()

    @router.post("/claude/connection")
    async def claude_connection(request: Request):
        b = await body_of(request)
        if b is None:
            return _err(422, "Invalid request body")
        data, _ = current(loc())
        try:
            ops = claude_conn.plan(claude_catalog, parse(data), read_secret_names(paths), b.get("method"),
                                   b.get("values", {}))
        except claude_conn.ConnectionError_ as e:
            return _err(422, str(e))
        return {"changes": ops}

    def _settings_after(b: Optional[Dict[str, Any]]):
        if b is None or not isinstance(b.get("changes"), dict):
            return None, None, _err(422, "Invalid request body")
        sp = claude_settings.settings_path(home, env)
        st = claude_settings.read(sp)
        if not st["valid"]:
            return None, None, _err(422, f"{display_path(sp)} isn't valid JSON ({st['error']}), so the wizard "
                                         "won't change it. Fix it by hand first.")
        try:
            after = claude_settings.apply(st["data"], b["changes"], claude_catalog)
        except claude_settings.SettingsError as e:
            return None, None, _err(422, str(e))
        return st, after, None

    @router.post("/claude/settings/preview")
    async def claude_settings_preview(request: Request):
        st, after, err = _settings_after(await body_of(request))
        if err is not None:
            return err
        return {"diff": claude_settings.diff(st["data"], after), "changed": after != st["data"]}

    @router.post("/claude/settings/save")
    async def claude_settings_save(request: Request):
        b = await body_of(request)
        st, after, err = _settings_after(b)
        if err is not None:
            return err
        if after == st["data"]:
            return _err(422, "Nothing to change.")
        sp = claude_settings.settings_path(home, env)
        try:
            bk = claude_settings.save(paths, sp, str(b.get("base_hash", "")), after)
        except claude_settings.SettingsError as e:
            return _err(409, str(e))
        except OSError as e:
            return _err(500, f"Couldn't write {display_path(sp)}: {e.strerror or e}")
        return {"backup": display_path(bk) if bk else None, "state": claude_state()}

    # --- Export: setup.sh --------------------------------------------------------------------

    def export_parts():
        data, _ = current(loc())
        inv, _ = inventory()
        return export_build.collect(paths, home, repo_root, data, checklist().overview(), inv,
                                    claude_settings.settings_path(home, env))

    @router.get("/export")
    def export_overview():
        manifest, files = export_parts()
        return export_build.summary(manifest, files)

    @router.post("/export/setup.sh")
    def export_script():
        manifest, files = export_parts()
        text = export_build.render(repo_root, manifest, files)
        name = "setup-" + manifest["created"].replace(" ", "-").replace(":", "") + ".sh"
        try:
            paths.exports.mkdir(parents=True, exist_ok=True)
            dest = paths.exports / name
            dest.write_text(text)
            dest.chmod(0o700)
            saved = display_path(dest)
        except OSError:
            saved = None
        return Response(text.encode(), media_type="text/x-shellscript", headers={
            "Content-Disposition": f'attachment; filename="{name}"', "X-Saved-Copy": saved or ""})

    # --- Setup packages (.zwpkg) --------------------------------------------------------------

    imports_dir = paths.cache / "imports"
    tool_ids = {i["id"] for i in tools_catalog["items"]}
    MAX_UPLOAD = 200 * 1024 * 1024

    @router.post("/package/export")
    def package_export():
        data, _ = current(loc())
        inv, _ = inventory()
        manifest, files = export_pkg.collect_full(paths, home, repo_root, data, checklist().overview(), inv,
                                                  claude_settings.settings_path(home, env))
        blob = export_pkg.pack(manifest, files)
        name = export_pkg.file_name()
        saved = ""
        try:
            paths.exports.mkdir(parents=True, exist_ok=True)
            (paths.exports / name).write_bytes(blob)
            os.chmod(paths.exports / name, 0o600)
            saved = display_path(paths.exports / name)
        except OSError:
            pass
        return Response(blob, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{name}"', "X-Saved-Copy": saved})

    def import_target(import_id: str, replace: bool, include_my: bool, abs_paths: str = "comment"):
        if not re.fullmatch(r"[a-f0-9]{16}", import_id or ""):
            return None, None
        d = imports_dir / import_id
        try:
            manifest = json.loads((d / "manifest.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None, None
        t = ExportTarget(manifest, d / "files", repo_root / "assets", replace=replace, home=home, env=env,
                         paths=paths, zsh_probe=zsh_probe, zsh_check=zsh_check, git=git,
                         include_my_plugins=include_my,
                         abs_paths=abs_paths if abs_paths in ("comment", "skip", "add") else "comment")
        return manifest, t

    def import_view(import_id: str, manifest: dict, t) -> dict:
        try:
            plan = t.plan()
        except ChangeError as e:
            return {"id": import_id, "error": f"The .zshrc changes can't be made: {e}"}
        plan["zshrc"] = display_path(Path(plan["zshrc"]))
        rows = {r["id"]: r for r in checklist().overview()}
        missing = [{"id": i, "name": rows[i]["name"], "available": rows[i]["available"]}
                   for i in manifest["tools"] if i in rows and not rows[i]["installed"]]
        return {"id": import_id, "summary": export_pkg.summary(manifest), "plan": plan, "missing_tools": missing,
                "default_shell": manifest["default_shell_zsh"] and not rows.get("default-shell", {}).get("installed")}

    @router.post("/package/import")
    async def package_import(request: Request):
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > MAX_UPLOAD:
            return _err(413, "That package is larger than 200 MB.")
        data = await request.body()
        if not data:
            return _err(422, "The file is empty.")
        shutil.rmtree(imports_dir, ignore_errors=True)  # one import at a time
        import_id = secrets_mod.token_hex(8)
        try:
            manifest = export_pkg.open_package(data, imports_dir / import_id, tool_ids, claude_catalog)
        except export_pkg.PackageError as e:
            shutil.rmtree(imports_dir / import_id, ignore_errors=True)
            return _err(422, str(e))
        _, t = import_target(import_id, False, False)
        return import_view(import_id, manifest, t)

    @router.post("/package/plan")
    async def package_plan(request: Request):
        b = await body_of(request) or {}
        manifest, t = import_target(str(b.get("id", "")), bool(b.get("replace")), bool(b.get("include_my_plugins")),
                                    str(b.get("abs_paths") or "comment"))
        if t is None:
            return _err(404, "That import has expired. Open the package again.")
        return import_view(b["id"], manifest, t)

    @router.post("/package/apply")
    async def package_apply(request: Request):
        b = await body_of(request) or {}
        manifest, t = import_target(str(b.get("id", "")), bool(b.get("replace")), bool(b.get("include_my_plugins")),
                                    str(b.get("abs_paths") or "comment"))
        if t is None:
            return _err(404, "That import has expired. Open the package again.")
        if b.get("hash") != t.hash:
            return _err(409, "Your .zshrc changed since the package was opened. Review the changes again.")
        sec = b.get("secrets") or {}
        if not isinstance(sec, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in sec.items()):
            return _err(422, "Invalid secrets")
        allowed = set(t.secrets_needed())
        sec = {k: v.strip() for k, v in sec.items() if k in allowed and v.strip() and "\n" not in v}
        res = t.apply(sec)
        shutil.rmtree(imports_dir / b["id"], ignore_errors=True)
        return {"ok": res["ok"], "report": res["report"], "state": build_state(loc())}

    return router
