from __future__ import annotations

import secrets
import shutil
from pathlib import Path
from typing import Mapping

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from wizard.paths import WizardPaths
from wizard.plugins.install import default_git
from wizard.plugins.net import fetch as default_fetch
from wizard.server.api import build_router
from wizard.storage import default_zsh_check
from wizard.zshrc.locate import default_zsh_probe


def create_app(
    token: str,
    port: int,
    paths: WizardPaths,
    home: Path,
    env: Mapping[str, str],
    repo_root: Path,
    zsh_check=default_zsh_check,
    zsh_probe=default_zsh_probe,
    fetch=default_fetch,
    git=default_git,
    which=shutil.which,
    setup_exec=None,
    platform=None,
    user_shell=None,
) -> FastAPI:
    paths.ensure_tree()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    web = repo_root / "web"

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host", "") not in allowed_hosts:
            return JSONResponse({"detail": "forbidden host"}, status_code=403)
        if request.url.path.startswith("/api/"):
            sent = request.headers.get("x-wizard-token", "")
            if not secrets.compare_digest(sent.encode(), token.encode()):
                return JSONResponse({"detail": "unauthorized"}, status_code=401)
        return await call_next(request)

    app.include_router(build_router(paths, home, env, repo_root, zsh_check, zsh_probe, fetch, git, which,
                                   setup_exec, platform, user_shell))

    @app.get("/")
    def index():
        return FileResponse(web / "index.html")

    app.mount("/static", StaticFiles(directory=str(web)), name="static")
    return app
