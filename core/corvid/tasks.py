"""Task registry.

Every capability (username scan, email lookup, geolocation, ...) is an async
generator `fn(params, ctx)` that yields JSON-serialisable events. The desktop
UI, the CLI, the autopilot agent and the MCP server all drive the same tasks.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .config import Settings
from .net import Net

Event = dict[str, Any]
TaskFn = Callable[[dict, "Ctx"], AsyncIterator[Event]]
TASKS: dict[str, TaskFn] = {}


def task(name: str):
    def deco(fn: TaskFn) -> TaskFn:
        TASKS[name] = fn
        return fn
    return deco


@dataclass
class Ctx:
    settings: Settings
    net: Net
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    _ai: Any = None

    @property
    def cancelled(self) -> bool:
        return self.cancel.is_set()

    @property
    def ai(self):
        if self._ai is None:
            from .ai import AIRouter
            self._ai = AIRouter(self.settings, self.net)
        return self._ai


def make_net(settings: Settings, **over) -> Net:
    return Net(concurrency=over.get("concurrency", settings.concurrency),
               per_host=over.get("per_host", settings.per_host),
               timeout=over.get("timeout", settings.timeout), proxy=settings.proxy,
               doh=settings.doh)


async def run_task(name: str, params: dict, ctx: Ctx, emit: Callable[[Event], Awaitable[None]]) -> None:
    load_modules()
    fn = TASKS.get(name)
    if fn is None:
        await emit({"type": "error", "message": f"unknown task {name!r}"})
        return
    try:
        async for ev in fn(params, ctx):
            await emit(ev)
            if ctx.cancelled:
                await emit({"type": "cancelled"})
                return
    except asyncio.CancelledError:
        raise
    except Exception as e:  # report, never crash the server
        await emit({"type": "error", "message": f"{type(e).__name__}: {e}"})


_loaded = False


def load_modules() -> None:
    global _loaded
    if _loaded:
        return
    import importlib

    from . import ai, modules  # noqa: F401 - ai registers ai.* tasks
    for name in modules.ALL:
        importlib.import_module(f"{modules.__name__}.{name}")
    _loaded = True


async def collect(name: str, params: dict, ctx: Ctx, on_event: Callable[[Event], Awaitable[None]] | None = None) -> list[Event]:
    """Run a task in-process and return its events (used by autopilot, monitor, MCP)."""
    load_modules()
    fn = TASKS[name]
    out: list[Event] = []
    async for ev in fn(params, ctx):
        out.append(ev)
        if on_event:
            await on_event(ev)
        if ctx.cancelled:
            break
    return out
