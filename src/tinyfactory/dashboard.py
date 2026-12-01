from __future__ import annotations

from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from .config import Config
from .db import Store

HTML = (Path(__file__).parent / "dashboard.html").read_text()


def create_app(cfg: Config, store: Store) -> Starlette:
    async def index(_: Request):
        return HTMLResponse(HTML)

    async def tasks(_: Request):
        return JSONResponse({"tasks": store.tasks(), "workspace": str(cfg.workspace),
                             "model": cfg.implement_options.get("model")})

    async def task(request: Request):
        key = request.path_params["key"]
        t = store.get(key)
        if t is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return JSONResponse({"task": t, "events": store.events(key)})

    return Starlette(routes=[Route("/", index), Route("/api/tasks", tasks), Route("/api/tasks/{key}", task)])
