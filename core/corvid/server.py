"""Local API server for the desktop app.

* Bound to 127.0.0.1 only, and every request must carry the per-launch token the
  desktop shell generated (header `x-corvid-token` or `?token=` for WebSockets),
  so random web pages in the user's browser cannot drive the engine.
* One WebSocket multiplexes any number of concurrent tasks:
    -> {"id": "t1", "task": "username.scan", "params": {...}}
    <- {"id": "t1", "event": {...}}            (streamed)
    -> {"id": "t1", "cancel": true}
"""

from __future__ import annotations

import asyncio
import hmac
import os
import secrets

import uvicorn
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .config import DATA_DIR, SECRET_NAMES, Settings, set_secret
from .store import save_upload
from .tasks import TASKS, Ctx, load_modules, make_net, run_task

ALLOWED_ORIGINS = ["tauri://localhost", "http://tauri.localhost", "https://tauri.localhost",
                   "http://localhost:1420", "http://127.0.0.1:1420"]


def create_app(token: str) -> FastAPI:
    state: dict = {"settings": Settings.load()}

    @asynccontextmanager
    async def lifespan(_app):
        bg = [asyncio.create_task(background(state))]
        ppid = os.environ.get("CORVID_PARENT_PID", "")
        if ppid.isdigit():
            bg.append(asyncio.create_task(watch_parent(int(ppid))))
        yield
        for t in bg:
            t.cancel()

    app = FastAPI(title="CORVID", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"],
                       allow_headers=["*"], allow_credentials=False)

    def ok_token(value: str | None) -> bool:
        return bool(value) and hmac.compare_digest(value, token)

    @app.middleware("http")
    async def auth(request: Request, call_next):
        if request.method != "OPTIONS" and request.url.path.startswith("/api"):
            if not ok_token(request.headers.get("x-corvid-token")):
                return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)

    @app.get("/api/health")
    async def health():
        load_modules()
        from .sites import profile_counts
        return {"ok": True, "version": __version__, "sites": profile_counts(), "tasks": sorted(TASKS)}

    @app.get("/api/settings")
    async def get_settings():
        return state["settings"].public()

    @app.post("/api/settings")
    async def save_settings(body: dict):
        s = state["settings"]
        for k, v in body.items():
            if k in Settings.__dataclass_fields__:
                setattr(s, k, v)
        s.save()
        state.pop("ai", None)  # provider order / models may have changed
        return s.public()

    @app.post("/api/secrets/{name}")
    async def save_secret(name: str, body: dict):
        if name not in SECRET_NAMES:
            raise HTTPException(404, "unknown secret")
        set_secret(name, (body.get("value") or "").strip() or None)
        return {"ok": True}

    @app.post("/api/upload")
    async def upload(file: UploadFile = File(...)):
        data = await file.read()
        if not data:
            raise HTTPException(400, "empty file")
        if len(data) > 60 * 1024 * 1024:
            raise HTTPException(413, "file too large (60 MB max)")
        return save_upload(data, file.filename or "")

    @app.get("/api/paths")
    async def paths():
        from .store import ARCHIVE, REPORTS, UPLOADS
        return {"data": str(DATA_DIR), "reports": str(REPORTS), "archive": str(ARCHIVE), "uploads": str(UPLOADS)}

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        if not ok_token(socket.query_params.get("token")):
            await socket.close(code=4401)
            return
        await socket.accept()
        load_modules()
        net = make_net(state["settings"])
        running: dict[str, tuple[asyncio.Task, Ctx]] = {}
        send_lock = asyncio.Lock()

        async def send(tid: str, event: dict):
            async with send_lock:
                try:
                    await socket.send_json({"id": tid, "event": event})
                except Exception:
                    pass

        async def runner(tid: str, name: str, params: dict, ctx: Ctx):
            await run_task(name, params, ctx, lambda ev: send(tid, ev))
            await send(tid, {"type": "end"})
            running.pop(tid, None)

        try:
            while True:
                msg = await socket.receive_json()
                tid = str(msg.get("id") or secrets.token_hex(4))
                if msg.get("cancel"):
                    if tid in running:
                        running[tid][1].cancel.set()
                    continue
                name = msg.get("task")
                if not name:
                    continue
                ctx = Ctx(settings=state["settings"], net=net, _ai=ai_for(state, net))
                running[tid] = (asyncio.create_task(runner(tid, name, msg.get("params") or {}, ctx)), ctx)
        except WebSocketDisconnect:
            pass
        finally:
            for t, ctx in running.values():
                ctx.cancel.set()
                t.cancel()
            await net.close()

    return app


def ai_for(state: dict, net):
    from .ai import AIRouter
    if "ai" not in state:
        state["ai"] = AIRouter(state["settings"], net)
    return state["ai"]


async def background(state: dict) -> None:
    """Warm caches so the first scan starts instantly, then run due monitors every 10 minutes."""
    try:
        await asyncio.to_thread(_warm)
    except Exception:
        pass
    await asyncio.sleep(90)
    while True:
        s = state["settings"]
        if s.monitor_enabled:
            net = make_net(s, concurrency=24)
            try:
                from .modules.monitor import run_due
                await run_due(Ctx(settings=s, net=net, _ai=None))
            except Exception:
                pass
            finally:
                await net.close()
        await asyncio.sleep(600)


def parent_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT -> still running
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


async def watch_parent(pid: int) -> None:
    """Exit when the desktop app that started us is gone (crash, task manager kill)."""
    while True:
        await asyncio.sleep(3)
        if not parent_alive(pid):
            os._exit(0)


def _warm() -> None:
    load_modules()
    from .net import domain_key
    from .sites import load_db, profile_counts
    load_db()
    profile_counts()
    domain_key("https://warm.example.co.uk/")


def run(host: str = "127.0.0.1", port: int = 47821, token: str | None = None) -> None:
    token = token or os.environ.get("CORVID_TOKEN") or secrets.token_urlsafe(24)
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("refusing to bind to a non-loopback address")
    print(f"CORVID_READY port={port}", flush=True)
    uvicorn.run(create_app(token), host=host, port=port, log_level="warning", ws_max_size=8 * 1024 * 1024)
