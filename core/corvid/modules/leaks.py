"""Leak Center: which breaches expose an e-mail / username / domain, what leaked,
and whether a device was infected by an infostealer.

Sources (free unless noted): XposedOrNot, LeakCheck public API, Hudson Rock
Cavalier (infostealer intel), HIBP breach catalogue (+ breached-account search
with the user's own key), Pwned Passwords (k-anonymity: only 5 hash chars leave
the machine). We show breach *metadata* — never plaintext credentials.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from urllib.parse import quote

from ..config import DATA_DIR, get_secret
from ..tasks import Ctx, task
from ..util import get_json

UA = {"user-agent": "CORVID-OSINT"}
CATALOG = DATA_DIR / "cache" / "hibp_breaches.json"

WEIGHTS = {"passwords": 3.0, "password hints": 1.5, "phone numbers": 1.5, "physical addresses": 1.5,
           "dates of birth": 1.2, "government issued ids": 3.0, "credit cards": 3.0, "partial credit card data": 2.0,
           "security questions and answers": 2.0, "ip addresses": 0.6, "names": 0.5, "usernames": 0.5,
           "email addresses": 0.3, "geographic locations": 0.8, "auth tokens": 2.5, "bank account numbers": 3.0}


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


async def hibp_catalog(net) -> dict[str, dict]:
    try:
        if CATALOG.exists() and time.time() - CATALOG.stat().st_mtime < 86400:
            rows = json.loads(CATALOG.read_text(encoding="utf-8"))
        else:
            rows, _ = await get_json(net, "https://haveibeenpwned.com/api/v3/breaches", headers=UA, timeout=30)
            if isinstance(rows, list):
                CATALOG.parent.mkdir(parents=True, exist_ok=True)
                CATALOG.write_text(json.dumps(rows), encoding="utf-8")
    except Exception:
        rows = []
    out = {}
    for b in rows or []:
        rec = {"name": b.get("Title") or b.get("Name"), "domain": b.get("Domain"), "date": b.get("BreachDate"),
               "records": b.get("PwnCount"), "data": [d.lower() for d in b.get("DataClasses", [])],
               "description": re.sub(r"<[^>]+>", "", b.get("Description") or ""), "logo": b.get("LogoPath"),
               "verified": b.get("IsVerified"), "sensitive": b.get("IsSensitive")}
        out[_key(b.get("Name", ""))] = rec
        out[_key(b.get("Title", ""))] = rec
        if b.get("Domain"):
            out.setdefault(_key(b["Domain"].split(".")[0]), rec)
    return out


async def src_xposedornot(net, email):
    data, r = await get_json(net, f"https://api.xposedornot.com/v1/breach-analytics?email={quote(email)}", timeout=25)
    if not isinstance(data, dict):
        return None
    det = ((data.get("ExposedBreaches") or {}).get("breaches_details")) or []
    out = []
    for b in det:
        out.append({"name": b.get("breach"), "domain": b.get("domain"), "date": (b.get("xposed_date") or "")[:10] or None,
                    "records": b.get("xposed_records"),
                    "data": [x.strip().lower() for x in (b.get("xposed_data") or "").split(";") if x.strip()],
                    "description": b.get("details"), "logo": b.get("logo"), "password_risk": b.get("password_risk")})
    return out


async def src_leakcheck(net, q):
    data, _ = await get_json(net, f"https://leakcheck.io/api/public?check={quote(q)}", timeout=20)
    if not isinstance(data, dict) or not data.get("success", False):
        return None if not isinstance(data, dict) else []
    fields = [f.lower() for f in data.get("fields", [])]
    srcs = sorted(data.get("sources", []), key=lambda s: s.get("date") or "", reverse=True)[:400]
    # LeakCheck reports fields for the query as a whole, not per source
    return [{"name": s.get("name"), "date": s.get("date") or None, "data": [], "fields_hint": fields} for s in srcs]


async def src_hibp(net, email):
    key = get_secret("hibp")
    if not key:
        return None
    rows, r = await get_json(net, f"https://haveibeenpwned.com/api/v3/breachedaccount/{quote(email)}?truncateResponse=false",
                             headers={**UA, "hibp-api-key": key}, timeout=20)
    if r.status == 404:
        return []
    if not isinstance(rows, list):
        return None
    return [{"name": b.get("Title"), "domain": b.get("Domain"), "date": b.get("BreachDate"), "records": b.get("PwnCount"),
             "data": [d.lower() for d in b.get("DataClasses", [])]} for b in rows]


async def src_hudsonrock(net, kind, q):
    data, _ = await get_json(net, f"https://cavalier.hudsonrock.com/api/json/v2/osint-tools/search-by-{kind}?{kind}={quote(q)}",
                             timeout=25)
    if not isinstance(data, dict):
        return None
    if kind == "domain":
        return {"domain": q, "employees": data.get("employees"), "users": data.get("users"),
                "third_parties": data.get("third_parties"), "total": data.get("total"),
                "last_employee": data.get("last_employee_compromised"), "last_user": data.get("last_user_compromised")}
    out = []
    for s in data.get("stealers", []) or []:
        out.append({"date": (s.get("date_compromised") or "")[:10] or None, "os": s.get("operating_system"),
                    "malware_path": s.get("malware_path"), "antiviruses": s.get("antiviruses"),
                    "computer": s.get("computer_name"), "ip": s.get("ip"),
                    "logins": len(s.get("top_logins") or []), "corporate": s.get("total_corporate_services"),
                    "user_services": s.get("total_user_services")})
    return out


def risk(breaches: list[dict], stealers: list[dict]) -> dict:
    score = 0.0
    for b in breaches:
        w = sum(WEIGHTS.get(d, 0.2) for d in b.get("data", [])) or 1.0
        year = int((b.get("date") or "2000")[:4] or 2000)
        recency = 1.0 + max(0, year - 2015) * 0.08
        score += w * recency
    score += 25 * len(stealers)
    level = "low" if score < 8 else "medium" if score < 25 else "high" if score < 60 else "critical"
    classes = sorted({d for b in breaches for d in b.get("data", [])}, key=lambda d: -WEIGHTS.get(d, 0.2))
    return {"score": round(score, 1), "level": level, "exposed_data": classes}


def merge(sources: dict[str, list[dict]], catalog: dict) -> list[dict]:
    merged: dict[str, dict] = {}
    for src, items in sources.items():
        for b in items or []:
            name = b.get("name") or "Unknown"
            k = _key(name)
            cat = catalog.get(k) or (catalog.get(_key((b.get("domain") or "").split(".")[0])) if b.get("domain") else None)
            cur = merged.setdefault(k, {"name": name, "sources": [], "data": []})
            for field in ("domain", "date", "records", "description", "logo", "password_risk"):
                if not cur.get(field) and b.get(field):
                    cur[field] = b[field]
            if cat:
                for field in ("domain", "date", "records", "description", "logo", "verified", "sensitive"):
                    if not cur.get(field) and cat.get(field) is not None:
                        cur[field] = cat[field]
                cur["data"] = sorted(set(cur["data"]) | set(cat["data"]))
            cur["data"] = sorted(set(cur["data"]) | set(b.get("data", [])))
            if src not in cur["sources"]:
                cur["sources"].append(src)
    return sorted(merged.values(), key=lambda b: b.get("date") or "", reverse=True)


@task("leaks.check")
async def leaks_check(params: dict, ctx: Ctx):
    q = params["query"].strip()
    kind = params.get("kind") or ("email" if "@" in q else "domain" if "." in q and " " not in q else "username")
    yield {"type": "leaks.start", "query": q, "kind": kind}
    catalog_task = asyncio.create_task(hibp_catalog(ctx.net))

    jobs = {}
    if kind == "email":
        jobs = {"XposedOrNot": src_xposedornot(ctx.net, q), "LeakCheck": src_leakcheck(ctx.net, q),
                "HIBP": src_hibp(ctx.net, q), "Hudson Rock": src_hudsonrock(ctx.net, "email", q)}
    elif kind == "username":
        jobs = {"LeakCheck": src_leakcheck(ctx.net, q), "Hudson Rock": src_hudsonrock(ctx.net, "username", q)}
    elif kind == "domain":
        jobs = {"Hudson Rock": src_hudsonrock(ctx.net, "domain", q)}

    async def wrap(name, coro):
        try:
            return name, await asyncio.wait_for(coro, 40)
        except Exception:
            return name, None

    results = {}
    for fut in asyncio.as_completed([wrap(n, c) for n, c in jobs.items()]):
        name, res = await fut
        results[name] = res
        status = "unavailable" if res is None else ("hit" if res else "clean")
        if name == "HIBP" and res is None and not get_secret("hibp"):
            status = "needs key"
        count = len(res) if isinstance(res, list) else (res.get("total") if isinstance(res, dict) else 0)
        yield {"type": "leaks.source", "source": name, "status": status, "count": count}

    stealers = results.pop("Hudson Rock", None)
    catalog = await catalog_task
    if kind == "domain":
        yield {"type": "leaks.domain", "data": stealers}
        yield {"type": "done"}
        return
    stealers = stealers or []
    breaches = merge({k: v for k, v in results.items() if isinstance(v, list)}, catalog)
    for b in breaches:
        yield {"type": "leaks.breach", **b}
    for s in stealers:
        yield {"type": "leaks.stealer", **s}
    yield {"type": "leaks.summary", "breaches": len(breaches), "stealers": len(stealers), **risk(breaches, stealers)}
    yield {"type": "done"}


@task("leaks.password")
async def leaks_password(params: dict, ctx: Ctx):
    """k-anonymity password check: only the first 5 SHA-1 hex chars are sent."""
    h = hashlib.sha1(params["password"].encode()).hexdigest().upper()  # noqa: S324 - HIBP protocol
    r = await ctx.net.fetch("GET", f"https://api.pwnedpasswords.com/range/{h[:5]}", headers={"add-padding": "true", **UA})
    count = 0
    for line in (r.text or "").splitlines():
        suf, _, n = line.partition(":")
        if suf.strip() == h[5:]:
            count = int(n.strip() or 0)
            break
    yield {"type": "leaks.password", "pwned": count > 0, "count": count, "ok": r.ok}
    yield {"type": "done"}
