"""Site database updates without an app update.

The repository's nightly GitHub Action re-validates every detector against its
known/unknown usernames and publishes a fresh `sites.json`. The app downloads
it from `settings.sites_url`, validates the schema and keeps it in DATA_DIR;
`sites.load_db()` prefers it when it is newer than the bundled copy.
"""

from __future__ import annotations

import json

from .. import sites as S
from ..config import DATA_DIR
from ..tasks import Ctx, task
from ..util import jparse


@task("sites.info")
async def sites_info(params: dict, ctx: Ctx):
    db = S.load_db()
    yield {"type": "sites.info", "generated": db.get("generated"), "source": db.get("_source"), "count": db.get("count"),
           "active": db.get("active"), "profiles": S.profile_counts(), "url": ctx.settings.sites_url,
           "tags": sorted({t for s in db["sites"] for t in s.get("tags", [])})[:200]}
    yield {"type": "done"}


@task("sites.update")
async def sites_update(params: dict, ctx: Ctx):
    url = ctx.settings.sites_url
    cur = S.load_db()
    r = await ctx.net.fetch("GET", url, retries=1, timeout=60)
    data = jparse(r)
    if not S.valid_db(data):
        yield {"type": "sites.update", "ok": False, "message": f"no valid database at {url} (HTTP {r.status or r.error})"}
        yield {"type": "done"}
        return
    newer = str(data.get("generated", "")) > str(cur.get("generated", ""))
    if newer or params.get("force"):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "sites.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        S.reload_db()
    db = S.load_db()
    yield {"type": "sites.update", "ok": True, "updated": newer, "generated": db.get("generated"), "count": db.get("count"),
           "active": db.get("active"), "source": db.get("_source")}
    yield {"type": "done"}
