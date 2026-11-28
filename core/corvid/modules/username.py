"""Username search across 11,000+ sites.

Pipeline per site: regex gate -> probe (primary detector, then alternates if the
answer is UNKNOWN) -> evaluate -> false-positive baseline check with a random
username -> profile extraction. Blocked/unknown answers go to a retry queue
that runs at the end with fresh fingerprints and lower pressure.
"""

from __future__ import annotations

import asyncio
import random
import time

from .. import sites as S
from ..extract import extract
from ..tasks import Ctx, task
from ..variants import from_name, from_username


async def check_site(site: dict, username: str, ctx: Ctx, *, verify: bool = True,
                     do_extract: bool = True, retries: int = 1) -> dict:
    res = {"site": site["id"], "name": site["name"], "url": S.fill(site["url"], username),
           "tags": site.get("tags", []), "status": S.UNKNOWN, "confidence": 0.0, "reason": None, "ms": 0}
    if not S.valid_for(site, username):
        res["status"] = S.INVALID
        return res
    detectors = [site] + list(site.get("alts", []))
    for det in detectors:
        if ctx.cancelled:
            return res
        check = det["check"]
        probe = det.get("probe") or site.get("probe") or site["url"]
        body = det.get("body") if "body" in det else site.get("body")
        method = det.get("method") or site.get("method") or "GET"
        headers = det.get("headers") if "headers" in det else site.get("headers")
        url = S.fill(probe, username)
        r = await ctx.net.fetch(method, url, headers=headers,
                                body=S.fill(body, username, json_body=True) if body else None,
                                allow_redirects=check.get("type") != "redirect", retries=retries)
        status, reason, conf = S.evaluate(check, r)
        res.update(status=status, reason=reason, confidence=conf, ms=res["ms"] + r.ms)
        if status != S.UNKNOWN:
            break
    br = None
    if res["status"] == S.FOUND:
        if verify:
            base = site.get("unknown") or S.random_username()
            if base == username:
                base = S.random_username()
            if S.valid_for(site, base):
                br = await ctx.net.fetch(method, S.fill(probe, base), headers=headers,
                                         body=S.fill(body, base, json_body=True) if body else None,
                                         allow_redirects=check.get("type") != "redirect", retries=0)
                bstatus, _, _ = S.evaluate(check, br)
                if bstatus == S.FOUND:
                    res.update(status=S.UNKNOWN, reason="unreliable detector (random name also matched)",
                               confidence=0.0)
                    return res
                if bstatus == S.NOT_FOUND:
                    res["confidence"] = min(0.99, res["confidence"] + 0.1)
                    res["verified"] = True
        if do_extract and r.text:
            try:
                prof = extract(r.text, r.final_url or url)
            except Exception:
                prof = {}
            if prof and br is not None and br.text and not br.error:
                prof = strip_boilerplate(prof, br.text, br.final_url or url)
            if prof:
                res["profile"] = prof
    return res


def strip_boilerplate(prof: dict, decoy_text: str, decoy_url: str) -> dict:
    """Remove what the site shows on *every* page (footer socials, contact e-mails, site title):
    anything also present on the decoy (non-existent user) page is not about the person."""
    try:
        d = extract(decoy_text, decoy_url)
    except Exception:
        return prof
    if not d:
        return prof
    out = dict(prof)
    for k in ("links", "emails"):
        if out.get(k) and d.get(k):
            bad = {x.lower().rstrip("/") for x in d[k]}
            out[k] = [x for x in out[k] if x.lower().rstrip("/") not in bad]
            if not out[k]:
                out.pop(k)
    for k in ("name", "bio", "avatar", "website", "location"):
        if out.get(k) and d.get(k) and str(out[k]).strip().lower() == str(d[k]).strip().lower():
            out.pop(k)
    return out


async def scan(username: str, ctx: Ctx, *, profile: str = "standard", nsfw: bool = False,
               tags: list[str] | None = None, ids: list[str] | None = None, verify: bool = True):
    username = username.strip().lstrip("@")
    targets = S.select(profile, nsfw=nsfw, tags=tags, ids=ids)
    random.shuffle(targets)  # spread load across hosts
    total = len(targets)
    yield {"type": "start", "username": username, "total": total, "profile": profile}

    queue: asyncio.Queue = asyncio.Queue()
    for s in targets:
        queue.put_nowait(s)
    out: asyncio.Queue = asyncio.Queue()
    stats = {"done": 0, "found": 0, "unknown": 0, "not_found": 0, "invalid": 0}
    retry: list[dict] = []

    async def worker():
        while not ctx.cancelled:
            try:
                s = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                r = await asyncio.wait_for(check_site(s, username, ctx, verify=verify), SITE_DEADLINE)
            except asyncio.TimeoutError:
                r = {"site": s["id"], "name": s["name"], "url": S.fill(s["url"], username),
                     "status": S.UNKNOWN, "reason": "timeout", "confidence": 0.0}
            except Exception as e:
                r = {"site": s["id"], "name": s["name"], "url": S.fill(s["url"], username),
                     "status": S.UNKNOWN, "reason": f"error: {type(e).__name__}", "confidence": 0.0}
            await out.put((s, r))

    n_workers = max(8, ctx.settings.concurrency * 2)
    workers = [asyncio.create_task(worker()) for _ in range(min(n_workers, total or 1))]
    t0 = last = time.monotonic()
    finished = 0
    try:
        while finished < total and not ctx.cancelled:
            try:
                s, r = await asyncio.wait_for(out.get(), timeout=0.5)
            except asyncio.TimeoutError:
                if all(w.done() for w in workers) and out.empty():
                    break
                continue
            finished += 1
            stats["done"] = finished
            st = r["status"]
            stats[st] = stats.get(st, 0) + 1
            if st == S.FOUND:
                yield {"type": "result", **r}
            elif st == S.UNKNOWN:
                if _retryable(r.get("reason")):
                    retry.append(s)
                else:
                    yield {"type": "unknown", "site": r["site"], "name": r["name"], "url": r["url"],
                           "reason": r.get("reason")}
            now = time.monotonic()
            if now - last > 0.25:
                last = now
                yield {"type": "progress", **stats, "total": total, "elapsed": round(now - t0, 1)}
    finally:
        if ctx.cancelled:
            for w in workers:
                w.cancel()

    # retry pass: fresh fingerprints, gentler pace, hard time budget
    if retry and not ctx.cancelled:
        yield {"type": "phase", "phase": "retry", "count": len(retry)}
        await asyncio.sleep(1.0)
        sem = asyncio.Semaphore(max(4, ctx.settings.concurrency // 3))

        async def again(s):
            async with sem:
                try:
                    return s, await asyncio.wait_for(
                        check_site(s, username, ctx, verify=verify, retries=1), SITE_DEADLINE)
                except asyncio.TimeoutError:
                    return s, {"site": s["id"], "name": s["name"], "url": S.fill(s["url"], username),
                               "status": S.UNKNOWN, "reason": "timeout", "confidence": 0.0}

        stats["unknown"] -= len(retry)
        pending = {asyncio.create_task(again(s)): s for s in retry}
        deadline = time.monotonic() + RETRY_BUDGET
        while pending and not ctx.cancelled:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            done, _ = await asyncio.wait(pending, timeout=min(left, 0.5), return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                pending.pop(t)
                s, r = t.result()
                st = r["status"]
                stats[st] = stats.get(st, 0) + 1
                if st == S.FOUND:
                    yield {"type": "result", **r, "retried": True}
                elif st == S.UNKNOWN:
                    yield {"type": "unknown", "site": r["site"], "name": r["name"], "url": r["url"],
                           "reason": r.get("reason")}
        for t, s in pending.items():  # budget exhausted
            t.cancel()
            stats["unknown"] += 1
            yield {"type": "unknown", "site": s["id"], "name": s["name"], "url": S.fill(s["url"], username),
                   "reason": "retry budget exhausted"}
    yield {"type": "done", **stats, "total": total, "elapsed": round(time.monotonic() - t0, 1)}


SITE_DEADLINE = 35.0
RETRY_BUDGET = 60.0


def _retryable(reason: str | None) -> bool:
    if not reason:
        return False
    r = reason.lower()
    return r.startswith("blocked") or r.startswith("http 5") or "rate" in r or r == "timeout" or r.startswith("network")


@task("username.scan")
async def username_scan(params: dict, ctx: Ctx):
    async for ev in scan(params["username"], ctx, profile=params.get("profile", "standard"),
                         nsfw=bool(params.get("nsfw", ctx.settings.nsfw)), tags=params.get("tags"),
                         ids=params.get("sites"), verify=params.get("verify", True)):
        yield ev


@task("username.variants")
async def username_variants(params: dict, ctx: Ctx):
    if params.get("name"):
        items = from_name(params["name"], params.get("extras"))
    else:
        items = from_username(params.get("username", ""))
    yield {"type": "variants", "items": items}


@task("sites.stats")
async def sites_stats(params: dict, ctx: Ctx):
    yield {"type": "stats", **S.profile_counts()}
