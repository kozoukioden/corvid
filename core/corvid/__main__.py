"""CORVID command line.

    corvid serve                       # backend for the desktop app
    corvid username aliylmz -p quick   # terminal scan
    corvid sites stats | update
    corvid run email.lookup email=a@b.com   # any engine task, JSON events
    corvid investigate "find @handle and her mail x@y.com"
    corvid mcp                         # MCP server (stdio) for Claude / Cursor
"""

from __future__ import annotations

import asyncio
import json
import sys

import typer
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

from . import __version__

app = typer.Typer(add_completion=False, no_args_is_help=True, help="CORVID — AI-powered OSINT suite")
sites_app = typer.Typer(help="Site database tools")
app.add_typer(sites_app, name="sites")
con = Console()

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")  # Windows consoles default to cp125x
    except Exception:
        pass


@app.command()
def version():
    """Print version."""
    con.print(f"CORVID {__version__}")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 47821, token: str = typer.Option(None, envvar="CORVID_TOKEN")):
    """Run the local API server used by the desktop app."""
    from .server import run
    run(host=host, port=port, token=token)


@app.command()
def username(name: str, profile: str = typer.Option("standard", "-p", "--profile", help="quick | standard | deep"),
             nsfw: bool = False, verify: bool = True, json_out: bool = typer.Option(False, "--json")):
    """Search a username across the site database."""
    from .config import Settings
    from .tasks import Ctx, load_modules, make_net
    from .modules.username import scan

    load_modules()

    async def go():
        settings = Settings.load()
        async with make_net(settings) as net:
            ctx = Ctx(settings=settings, net=net)
            found, unknown = [], []
            prog = {"done": 0, "total": 0, "found": 0}
            table = Table(box=None, pad_edge=False, show_header=True, header_style="bold #FF8A33")
            table.add_column("SITE", min_width=22)
            table.add_column("CONF", justify="right")
            table.add_column("URL", overflow="fold")

            def render():
                t = Text.assemble(("CORVID ", "bold"), (f"@{name}  ", "#FF8A33"),
                                  (f"{prog['done']}/{prog['total']} checked · ", "dim"),
                                  (f"{prog['found']} found", "bold #FF8A33"))
                grid = Table.grid()
                grid.add_row(t)
                grid.add_row(table)
                return grid

            with Live(render(), console=con, refresh_per_second=8, transient=json_out) as live:
                async for ev in scan(name, ctx, profile=profile, nsfw=nsfw, verify=verify):
                    k = ev["type"]
                    if k == "start":
                        prog["total"] = ev["total"]
                    elif k == "progress":
                        prog.update(done=ev["done"], found=ev["found"])
                    elif k == "result":
                        found.append(ev)
                        prog["found"] = len(found)
                        table.add_row(ev["name"], f"{ev['confidence']:.2f}" + (" ✓" if ev.get("verified") else ""), ev["url"])
                    elif k == "unknown":
                        unknown.append(ev)
                    elif k == "done":
                        prog.update(done=ev["done"])
                    live.update(render())
            if json_out:
                print(json.dumps({"found": found, "unknown": unknown}, ensure_ascii=False, indent=2))
            else:
                con.print(f"[dim]{len(unknown)} sites could not be determined (blocked / rate-limited).[/dim]")

    asyncio.run(go())


@sites_app.command("stats")
def sites_stats():
    """Show site database size per scan profile."""
    from .sites import profile_counts
    for k, v in profile_counts().items():
        con.print(f"{k:9s} {v:6d}")


@sites_app.command("update")
def sites_update(force: bool = False):
    """Download the latest validated site database."""
    _run_task("sites.update", {"force": force}, pretty=False)


def _run_task(name: str, params: dict, pretty: bool = True, on=None):
    from .config import Settings
    from .tasks import Ctx, load_modules, make_net, run_task
    load_modules()

    async def go():
        settings = Settings.load()
        async with make_net(settings) as net:
            ctx = Ctx(settings=settings, net=net)

            async def emit(ev):
                if on:
                    on(ev)
                elif ev.get("type") not in ("progress",):
                    print(json.dumps(ev, ensure_ascii=False, default=str, indent=2 if pretty else None))
            await run_task(name, params, ctx, emit)
    asyncio.run(go())


@app.command("run")
def run_cmd(task_name: str, params: list[str] = typer.Argument(None, help="key=value pairs (JSON values allowed)")):
    """Run any engine task and print its events as JSON."""
    p = {}
    for kv in params or []:
        k, _, v = kv.partition("=")
        try:
            p[k] = json.loads(v)
        except ValueError:
            p[k] = v
    _run_task(task_name, p)


@app.command()
def investigate(request: str, depth: int = 1, profile: str = "quick", lang: str = "en"):
    """Autopilot: natural-language investigation, saved as a case."""
    def on(ev):
        t = ev.get("type")
        if t == "auto.plan":
            con.print(f"[bold #FF8A33]plan[/] seeds: " + ", ".join(f"{s['kind']}={s['value']}" for s in ev["seeds"]))
        elif t == "auto.step":
            con.print(f"[dim]{ev['status']:7s}[/] {ev['seed']['kind']}={ev['seed']['value']} (depth {ev['depth']})"
                      + (f" → {ev.get('found')} findings" if ev["status"] == "done" else ""))
        elif t == "auto.account":
            con.print(f"   [green]+[/] {ev.get('name')}  {ev.get('url')}")
        elif t == "auto.pivot":
            con.print(f"[#FF8A33]pivot[/] {ev['pivots']}")
        elif t == "auto.done":
            con.print(f"[bold]done[/] case #{ev['case_id']} · {ev['accounts']} accounts · {ev['breaches']} breaches · {ev['elapsed']}s")
            sm = ev.get("summary") or {}
            if sm.get("summary"):
                con.print("\n[bold]" + str(sm.get("headline", "")) + "[/]\n" + sm["summary"])
        elif t == "error":
            con.print(f"[red]{ev['message']}[/]")
    _run_task("autopilot.run", {"text": request, "depth": depth, "profile": profile, "lang": lang}, on=on)


@app.command()
def mcp():
    """Run CORVID as an MCP server over stdio."""
    from .mcp_server import main
    main()


if __name__ == "__main__":
    app()
