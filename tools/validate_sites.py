"""Nightly detector validation (run by .github/workflows/validate-sites.yml).

For every site with a known username: the known name must be FOUND and the
site's unknown (or a random) name must be NOT_FOUND. Sites that fail twice in a
row are disabled; disabled sites that pass again are re-enabled. sites.json is
only rewritten when something actually changed, so the nightly job does not
commit a 6 MB file every night.

    python tools/validate_sites.py [--limit N] [--concurrency 64] [--summary out.md]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from corvid import sites as S  # noqa: E402
from corvid.config import Settings  # noqa: E402
from corvid.modules.username import check_site  # noqa: E402
from corvid.tasks import Ctx, make_net  # noqa: E402

DB = ROOT / "core" / "corvid" / "data" / "sites.json"


async def validate(limit: int | None, concurrency: int) -> dict:
    db = json.loads(DB.read_text(encoding="utf-8"))
    settings = Settings(concurrency=concurrency, per_host=2, timeout=15)
    ctx = Ctx(settings=settings, net=make_net(settings))
    todo = [s for s in db["sites"] if s.get("known")][: limit or None]
    stats = {"checked": 0, "ok": 0, "failed": 0, "blocked": 0, "disabled": 0, "enabled": 0, "changed": 0}
    failures = []
    sem = asyncio.Semaphore(concurrency)

    async def one(site):
        async with sem:
            known = site["known"][0]
            a = await check_site(site, known, ctx, verify=False, do_extract=False, retries=1)
            b = await check_site(site, site.get("unknown") or S.random_username(), ctx, verify=False,
                                 do_extract=False, retries=1)
        stats["checked"] += 1
        if a["status"] == S.UNKNOWN or b["status"] == S.UNKNOWN:
            stats["blocked"] += 1  # blocked/unreachable from CI: no verdict, keep state
            return
        good = a["status"] == S.FOUND and b["status"] == S.NOT_FOUND
        before = (site.get("disabled"), site.get("fails", 0))
        if good:
            stats["ok"] += 1
            site.pop("fails", None)
            if site.get("disabled") == "validation":
                site.pop("disabled", None)
                stats["enabled"] += 1
        else:
            stats["failed"] += 1
            failures.append((site["id"], a["status"], b["status"]))
            if site.get("disabled"):
                return  # already off: counting further fails would rewrite the file every night
            site["fails"] = site.get("fails", 0) + 1
            if site["fails"] >= 2:
                site["disabled"] = "validation"
                stats["disabled"] += 1
        if (site.get("disabled"), site.get("fails", 0)) != before:
            stats["changed"] += 1

    t0 = time.monotonic()
    await asyncio.gather(*(one(s) for s in todo))
    await ctx.net.close()
    if stats["changed"]:
        db["active"] = sum(1 for s in db["sites"] if not s.get("disabled"))
        db["generated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        DB.write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    stats["seconds"] = round(time.monotonic() - t0)
    stats["failures"] = failures[:200]
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--concurrency", type=int, default=64)
    ap.add_argument("--summary")
    a = ap.parse_args()
    st = asyncio.run(validate(a.limit, a.concurrency))
    lines = ["## Site validation", "", "| checked | ok | failed | blocked | disabled | re-enabled | changed | seconds |",
             "|---|---|---|---|---|---|---|---|",
             f"| {st['checked']} | {st['ok']} | {st['failed']} | {st['blocked']} | {st['disabled']} | {st['enabled']} "
             f"| {st['changed']} | {st['seconds']} |"]
    if st["failures"]:
        lines += ["", "<details><summary>failures</summary>", ""] + [f"- `{i}` known={x} unknown={y}" for i, x, y in st["failures"]] + ["</details>"]
    out = "\n".join(lines)
    print(out)
    if a.summary:
        Path(a.summary).write_text(out, encoding="utf-8")


if __name__ == "__main__":
    main()
