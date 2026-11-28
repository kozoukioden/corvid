"""Case files: the evidence graph behind the Case Board, timeline and reports.

A case holds typed nodes (person, account, email, phone, username, domain, ip,
location, breach, image, document, note) and typed edges (owns, links_to,
same_as, exposed_in, located_at, ...). Every module can push findings here.
"""

from __future__ import annotations

import json

from ..store import jload, now, q
from ..tasks import Ctx, task

KINDS = ("person", "account", "email", "phone", "username", "name", "domain", "ip", "location", "breach", "stealer",
         "image", "document", "url", "organization", "note")


async def ensure_case(name: str, case_id: int | None = None) -> int:
    if case_id:
        row = await q("SELECT id FROM cases WHERE id=?", (case_id,), one=True)
        if row:
            return row["id"]
    return await q("INSERT INTO cases(name, notes, created, updated) VALUES(?, '', ?, ?)", (name[:200], now(), now()),
                   write=True)


async def add_items(case_id: int, nodes: list[dict], edges: list[dict]) -> dict:
    """Upsert nodes (by kind+value) and edges (by endpoints+kind). Edges reference nodes by 'kind:value'."""
    ids: dict[str, int] = {}
    added = 0
    for n in nodes:
        kind = n.get("kind") if n.get("kind") in KINDS else "note"
        value = str(n.get("value") or n.get("label") or "").strip()[:500]
        if not value:
            continue
        row = await q("SELECT id, data FROM nodes WHERE case_id=? AND kind=? AND value=?", (case_id, kind, value), one=True)
        data = n.get("data") or {}
        if row:
            merged = {**jload(row["data"]), **{k: v for k, v in data.items() if v not in (None, "", [], {})}}
            await q("UPDATE nodes SET data=?, label=COALESCE(?, label) WHERE id=?",
                    (json.dumps(merged, default=str), n.get("label"), row["id"]), write=True)
            ids[f"{kind}:{value}"] = row["id"]
        else:
            nid = await q("INSERT INTO nodes(case_id, kind, value, label, data, created) VALUES(?,?,?,?,?,?)",
                          (case_id, kind, value, n.get("label") or value, json.dumps(data, default=str), now()), write=True)
            ids[f"{kind}:{value}"] = nid
            added += 1
    linked = 0
    for e in edges:
        a, b = ids.get(e.get("src")), ids.get(e.get("dst"))
        if not a or not b or a == b:
            for ref, key in ((e.get("src"), "a"), (e.get("dst"), "b")):
                if ref and ref not in ids and ":" in ref:
                    k, v = ref.split(":", 1)
                    row = await q("SELECT id FROM nodes WHERE case_id=? AND kind=? AND value=?", (case_id, k, v), one=True)
                    if row:
                        ids[ref] = row["id"]
            a, b = ids.get(e.get("src")), ids.get(e.get("dst"))
            if not a or not b or a == b:
                continue
        await q("INSERT OR IGNORE INTO edges(case_id, src, dst, kind, weight, data, created) VALUES(?,?,?,?,?,?,?)",
                (case_id, a, b, e.get("kind") or "related", float(e.get("weight") or 1),
                 json.dumps(e.get("data") or {}, default=str), now()), write=True)
        linked += 1
    await q("UPDATE cases SET updated=? WHERE id=?", (now(), case_id), write=True)
    return {"nodes": added, "edges": linked}


async def get_case(case_id: int) -> dict | None:
    c = await q("SELECT * FROM cases WHERE id=?", (case_id,), one=True)
    if not c:
        return None
    nodes = await q("SELECT * FROM nodes WHERE case_id=? ORDER BY id", (case_id,))
    edges = await q("SELECT * FROM edges WHERE case_id=? ORDER BY id", (case_id,))
    for n in nodes:
        n["data"] = jload(n["data"])
    for e in edges:
        e["data"] = jload(e["data"])
    return {**c, "nodes": nodes, "edges": edges}


@task("case.list")
async def case_list(params: dict, ctx: Ctx):
    rows = await q("SELECT c.*, (SELECT COUNT(*) FROM nodes n WHERE n.case_id=c.id) AS nodes, "
                   "(SELECT COUNT(*) FROM edges e WHERE e.case_id=c.id) AS edges FROM cases c ORDER BY updated DESC")
    yield {"type": "case.list", "cases": rows}
    yield {"type": "done"}


@task("case.create")
async def case_create(params: dict, ctx: Ctx):
    cid = await ensure_case(params.get("name") or "Untitled case")
    yield {"type": "case.created", "id": cid}
    yield {"type": "done"}


@task("case.get")
async def case_get(params: dict, ctx: Ctx):
    c = await get_case(int(params["id"]))
    if not c:
        yield {"type": "error", "message": "case not found"}
        return
    yield {"type": "case", **c}
    yield {"type": "done"}


@task("case.add")
async def case_add(params: dict, ctx: Ctx):
    cid = await ensure_case(params.get("name") or "Untitled case", params.get("id"))
    res = await add_items(cid, params.get("nodes") or [], params.get("edges") or [])
    yield {"type": "case.added", "id": cid, **res}
    yield {"type": "done"}


@task("case.update")
async def case_update(params: dict, ctx: Ctx):
    cid = int(params["id"])
    if "name" in params:
        await q("UPDATE cases SET name=?, updated=? WHERE id=?", (str(params["name"])[:200], now(), cid), write=True)
    if "notes" in params:
        await q("UPDATE cases SET notes=?, updated=? WHERE id=?", (str(params["notes"])[:100_000], now(), cid), write=True)
    for p in params.get("positions") or []:
        await q("UPDATE nodes SET x=?, y=? WHERE id=? AND case_id=?", (p["x"], p["y"], p["id"], cid), write=True)
    yield {"type": "case.updated", "id": cid}
    yield {"type": "done"}


@task("case.remove")
async def case_remove(params: dict, ctx: Ctx):
    cid = int(params["id"])
    if params.get("node"):
        nid = int(params["node"])
        await q("DELETE FROM edges WHERE case_id=? AND (src=? OR dst=?)", (cid, nid, nid), write=True)
        await q("DELETE FROM nodes WHERE case_id=? AND id=?", (cid, nid), write=True)
    elif params.get("edge"):
        await q("DELETE FROM edges WHERE case_id=? AND id=?", (cid, int(params["edge"])), write=True)
    else:
        await q("DELETE FROM edges WHERE case_id=?", (cid,), write=True)
        await q("DELETE FROM nodes WHERE case_id=?", (cid,), write=True)
        await q("DELETE FROM cases WHERE id=?", (cid,), write=True)
    yield {"type": "case.removed", "id": cid}
    yield {"type": "done"}


@task("case.timeline")
async def case_timeline(params: dict, ctx: Ctx):
    from .identity import parse_date
    c = await get_case(int(params["id"]))
    if not c:
        yield {"type": "error", "message": "case not found"}
        return
    items = []
    for n in c["nodes"]:
        d = n["data"]
        for key, label in (("created", "created"), ("date", "dated"), ("registered", "registered"),
                           ("first_seen", "first seen"), ("taken", "photo taken"), ("captured_utc", "archived")):
            pd = parse_date(d.get(key)) if d.get(key) else None
            if pd:
                items.append({"date": pd, "kind": n["kind"], "label": f"{n['label']} — {label}", "node": n["id"]})
    items.sort(key=lambda x: x["date"])
    yield {"type": "timeline", "items": items, "birth": next((i for i in items if i["kind"] == "account"), None)}
    yield {"type": "done"}
