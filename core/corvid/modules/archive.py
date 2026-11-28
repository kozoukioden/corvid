"""Archive: what did a page look like before, and preserve it as evidence now.

* Wayback Machine: availability, first/last capture, capture count, recent
  snapshots (de-duplicated by content digest), Save Page Now.
* archive.today / Ghostarchive links.
* Local evidence capture: the page is fetched, stored with its headers and a
  SHA-256, and listed with a UTC timestamp — usable in reports.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote

from ..store import ARCHIVE
from ..tasks import Ctx, task
from ..util import get_json

_ID = re.compile(r"^\d{8}T\d{6}Z_[0-9a-f]{12}$")


def _ts(wb: str | None) -> str | None:
    if not wb or len(wb) < 8:
        return None
    s = wb.ljust(14, "0")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}"


@task("archive.lookup")
async def archive_lookup(params: dict, ctx: Ctx):
    url = params["url"].strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    enc = quote(url, safe="")
    first, _ = await get_json(ctx.net, f"https://web.archive.org/cdx/search/cdx?url={enc}&output=json&fl=timestamp,statuscode&limit=1", timeout=30)
    last, _ = await get_json(ctx.net, f"https://web.archive.org/cdx/search/cdx?url={enc}&output=json&fl=timestamp,statuscode&limit=-1", timeout=30)
    snaps, _ = await get_json(ctx.net, f"https://web.archive.org/cdx/search/cdx?url={enc}&output=json"
                              f"&fl=timestamp,statuscode,digest,mimetype&collapse=digest&limit=-60", timeout=40)
    rows = snaps[1:] if isinstance(snaps, list) and len(snaps) > 1 else []
    items = [{"timestamp": r[0], "date": _ts(r[0]), "status": r[1], "mime": r[3],
              "url": f"https://web.archive.org/web/{r[0]}/{url}"} for r in reversed(rows)]
    yield {"type": "archive.wayback", "url": url,
           "first": _ts(first[1][0]) if isinstance(first, list) and len(first) > 1 else None,
           "last": _ts(last[1][0]) if isinstance(last, list) and len(last) > 1 else None,
           "changes": len(rows), "snapshots": items,
           "calendar": f"https://web.archive.org/web/*/{url}"}
    yield {"type": "archive.links", "links": {
        "archive.today": f"https://archive.ph/newest/{url}",
        "archive.today (search)": f"https://archive.ph/{url}",
        "Ghostarchive": f"https://ghostarchive.org/search?term={enc}",
        "Wayback calendar": f"https://web.archive.org/web/*/{url}*",
    }}
    yield {"type": "done"}


@task("archive.save")
async def archive_save(params: dict, ctx: Ctx):
    url = params["url"].strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    r = await ctx.net.fetch("GET", url, retries=1, timeout=30, keep_bytes=True)
    if r.error or not r.content:
        yield {"type": "error", "message": f"could not fetch page: {r.error or r.status}"}
        return
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    sha = hashlib.sha256(r.content).hexdigest()
    cid = f"{now.strftime('%Y%m%dT%H%M%SZ')}_{sha[:12]}"
    (ARCHIVE / f"{cid}.html").write_bytes(r.content)
    title = re.search(r"<title[^>]*>(.*?)</title>", r.text or "", re.S | re.I)
    meta = {"id": cid, "url": url, "final_url": r.final_url, "status": r.status, "captured_utc": now.isoformat(),
            "sha256": sha, "bytes": len(r.content), "title": (title.group(1).strip()[:200] if title else None),
            "headers": {k: v for k, v in r.headers.items() if k.lower() in (
                "server", "content-type", "last-modified", "date", "etag", "x-powered-by", "via", "cf-ray")}}
    wayback = None
    if params.get("wayback", True):
        w = await ctx.net.fetch("GET", f"https://web.archive.org/save/{url}", retries=0, timeout=90)
        loc = w.headers.get("content-location") or w.headers.get("Content-Location")
        if loc:
            wayback = "https://web.archive.org" + loc
        elif w.status == 200 and "/web/" in (w.final_url or ""):
            wayback = w.final_url
        meta["wayback_status"] = w.status or w.error
    meta["wayback"] = wayback
    (ARCHIVE / f"{cid}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    yield {"type": "archive.saved", **meta, "path": str(ARCHIVE / f"{cid}.html")}
    yield {"type": "done"}


@task("archive.list")
async def archive_list(params: dict, ctx: Ctx):
    items = []
    if ARCHIVE.exists():
        for p in sorted(ARCHIVE.glob("*.json"), reverse=True)[:300]:
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
                m["path"] = str(p.with_suffix(".html"))
                items.append(m)
            except (OSError, ValueError):
                continue
    yield {"type": "archive.items", "items": items}
    yield {"type": "done"}


@task("archive.get")
async def archive_get(params: dict, ctx: Ctx):
    cid = params.get("id", "")
    if not _ID.match(cid):
        yield {"type": "error", "message": "bad id"}
        return
    p = ARCHIVE / f"{cid}.html"
    raw = p.read_bytes() if p.exists() else b""
    ok = hashlib.sha256(raw).hexdigest()
    meta = json.loads((ARCHIVE / f"{cid}.json").read_text(encoding="utf-8")) if (ARCHIVE / f"{cid}.json").exists() else {}
    yield {"type": "archive.page", "id": cid, "html": raw.decode("utf-8", "replace")[:3_000_000],
           "intact": ok == meta.get("sha256"), "meta": meta}
    yield {"type": "done"}
