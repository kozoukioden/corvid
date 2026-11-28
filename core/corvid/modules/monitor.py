"""Monitoring: re-check targets on a schedule and report what changed.

  username  new accounts appearing (quick profile scan)
  email     new breaches / infostealer infections
  domain    new subdomains, changed DNS A/MX records
  url       page content changed (normalised text hash)

The engine's background scheduler (server.py) calls `run_due()`.
"""

from __future__ import annotations

import hashlib
import json
import re

from ..store import jload, now, q
from ..tasks import Ctx, collect, task

KINDS = ("username", "email", "domain", "url")


async def snapshot(kind: str, target: str, ctx: Ctx) -> dict:
    if kind == "username":
        evs = await collect("username.scan", {"username": target, "profile": "quick", "extract": False}, ctx)
        return {"accounts": sorted({e["url"] for e in evs if e.get("type") == "result"})}
    if kind == "email":
        evs = await collect("leaks.check", {"query": target, "kind": "email"}, ctx)
        return {"breaches": sorted({e["name"] for e in evs if e.get("type") == "leaks.breach"}),
                "stealers": sum(1 for e in evs if e.get("type") == "leaks.stealer")}
    if kind == "domain":
        from .infra import dns_records, subdomains
        recs = await dns_records(target)
        return {"subdomains": await subdomains(ctx.net, target), "A": sorted(recs.get("A", [])),
                "MX": sorted(recs.get("MX", []))}
    if kind == "url":
        r = await ctx.net.fetch("GET", target, retries=1, timeout=30)
        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", r.text or "", flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return {"status": r.status, "hash": hashlib.sha256(text.encode()).hexdigest(), "length": len(text)}
    return {}


def diff(kind: str, old: dict, new: dict) -> list[str]:
    if not old:
        return []
    out = []
    for key in ("accounts", "breaches", "subdomains", "A", "MX"):
        if key in new:
            added = sorted(set(new[key]) - set(old.get(key, [])))
            removed = sorted(set(old.get(key, [])) - set(new[key]))
            if added:
                out.append(f"+{len(added)} {key}: " + ", ".join(added[:8]))
            if removed and key in ("A", "MX"):
                out.append(f"-{len(removed)} {key}: " + ", ".join(removed[:8]))
    if new.get("stealers", 0) > old.get("stealers", 0):
        out.append(f"new infostealer infection(s): {new['stealers'] - old.get('stealers', 0)}")
    if kind == "url" and old.get("hash") and new.get("hash") != old.get("hash"):
        out.append(f"page content changed ({old.get('length')} → {new.get('length')} chars)")
    if kind == "url" and old.get("status") != new.get("status"):
        out.append(f"HTTP status {old.get('status')} → {new.get('status')}")
    return out


async def run_one(m: dict, ctx: Ctx) -> dict:
    old = jload(m["state"])
    new = await snapshot(m["kind"], m["target"], ctx)
    changes = diff(m["kind"], old, new)
    await q("UPDATE monitors SET state=?, last_run=? WHERE id=?", (json.dumps(new), now(), m["id"]), write=True)
    if changes:
        await q("INSERT INTO monitor_events(monitor_id, ts, summary, data) VALUES(?,?,?,?)",
                (m["id"], now(), json.dumps(changes), json.dumps(new)[:200_000]), write=True)
    return {"id": m["id"], "changes": changes, "baseline": not old}


async def run_due(ctx: Ctx) -> list[dict]:
    rows = await q("SELECT * FROM monitors WHERE enabled=1")
    out = []
    for m in rows:
        if m["last_run"] and now() - m["last_run"] < m["interval_h"] * 3600:
            continue
        if ctx.cancelled:
            break
        try:
            out.append(await run_one(m, ctx))
        except Exception:
            continue
    return out


@task("monitor.list")
async def monitor_list(params: dict, ctx: Ctx):
    rows = await q("SELECT id, kind, target, label, interval_h, enabled, last_run, created FROM monitors ORDER BY created DESC")
    events = await q("SELECT e.*, m.target, m.kind FROM monitor_events e JOIN monitors m ON m.id=e.monitor_id "
                     "ORDER BY e.ts DESC LIMIT 200")
    for e in events:
        e["summary"] = jload(e["summary"], [])
        e.pop("data", None)
    yield {"type": "monitor.list", "monitors": rows, "events": events,
           "unseen": sum(1 for e in events if not e["seen"])}
    yield {"type": "done"}


@task("monitor.add")
async def monitor_add(params: dict, ctx: Ctx):
    kind, target = params["kind"], params["target"].strip()
    if kind not in KINDS or not target:
        yield {"type": "error", "message": "bad monitor"}
        return
    mid = await q("INSERT OR IGNORE INTO monitors(kind, target, label, interval_h, created) VALUES(?,?,?,?,?)",
                  (kind, target, params.get("label") or target, float(params.get("interval_h") or 24), now()), write=True)
    m = await q("SELECT * FROM monitors WHERE kind=? AND target=?", (kind, target), one=True)
    yield {"type": "monitor.added", "id": m["id"] if m else mid}
    if m and params.get("baseline", True):
        res = await run_one(m, ctx)
        yield {"type": "monitor.ran", **res}
    yield {"type": "done"}


@task("monitor.remove")
async def monitor_remove(params: dict, ctx: Ctx):
    mid = int(params["id"])
    await q("DELETE FROM monitor_events WHERE monitor_id=?", (mid,), write=True)
    await q("DELETE FROM monitors WHERE id=?", (mid,), write=True)
    yield {"type": "monitor.removed", "id": mid}
    yield {"type": "done"}


@task("monitor.toggle")
async def monitor_toggle(params: dict, ctx: Ctx):
    await q("UPDATE monitors SET enabled=?, interval_h=COALESCE(?, interval_h) WHERE id=?",
            (1 if params.get("enabled", True) else 0, params.get("interval_h"), int(params["id"])), write=True)
    yield {"type": "monitor.updated", "id": params["id"]}
    yield {"type": "done"}


@task("monitor.run")
async def monitor_run(params: dict, ctx: Ctx):
    rows = await q("SELECT * FROM monitors WHERE id=?", (int(params["id"]),)) if params.get("id") else \
        await q("SELECT * FROM monitors WHERE enabled=1")
    for m in rows:
        yield {"type": "monitor.running", "id": m["id"], "target": m["target"]}
        yield {"type": "monitor.ran", **(await run_one(m, ctx))}
    yield {"type": "done"}


@task("monitor.seen")
async def monitor_seen(params: dict, ctx: Ctx):
    await q("UPDATE monitor_events SET seen=1", write=True)
    yield {"type": "monitor.seen"}
    yield {"type": "done"}
