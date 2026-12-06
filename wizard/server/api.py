from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse as _JSONResponse

from wizard.paths import WizardPaths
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
)
from wizard.zshrc.editor import ChangeError, apply_changes
from wizard.zshrc.locate import ZshrcLocation, locate_zshrc, login_files
from wizard.zshrc.masking import mask_text, mask_value, masked_diff
from wizard.zshrc.parser import effective_path_order, parse, path_exists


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
) -> APIRouter:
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
        return {"diff": masked_diff(data, result.data, "zshrc"), "warnings": result.warnings,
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

    return router
