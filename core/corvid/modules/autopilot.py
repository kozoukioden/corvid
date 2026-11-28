"""Autopilot: give it anything — a handle, an e-mail, or a sentence like
"find everything on john doe from izmir, his mail is jd@x.com" — and it runs
the investigation like an analyst would:

  parse seeds -> run the right module per seed -> resolve identity ->
  follow pivots (other handles, e-mails, domains found in linked profiles) ->
  repeat up to `depth` -> write everything into a case -> AI case summary.
"""

from __future__ import annotations

import ipaddress
import re
import time

import phonenumbers

from ..ai import AIUnavailable
from ..tasks import TASKS, Ctx, load_modules, task
from .cases import add_items, ensure_case

EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"https?://[^\s,;]+")
DOMAIN = re.compile(r"\b(?:[a-z0-9-]{1,63}\.)+(?:com|net|org|io|dev|me|co|tr|com\.tr|info|app|ai|xyz|gov|edu|de|uk|ru|fr)\b", re.I)
HANDLE = re.compile(r"(?<![\w@])@([A-Za-z0-9_.]{2,30})")
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
QUOTED = re.compile(r"[\"“”']([^\"“”']{3,60})[\"“”']")
NAME_HINT = re.compile(r"(?:named|called|name is|adı|isimli|isminde|named:)\s+([A-ZÇĞİÖŞÜ][\wçğıöşü]+(?:\s+[A-ZÇĞİÖŞÜ][\wçğıöşü]+){1,2})")
CAPS_NAME = re.compile(r"\b([A-ZÇĞİÖŞÜ][a-zçğıöşü]{1,20}\s+[A-ZÇĞİÖŞÜ][a-zçğıöşü]{1,20}(?:\s+[A-ZÇĞİÖŞÜ][a-zçğıöşü]{1,20})?)\b")
USER_HINT = re.compile(r"(?:username|user name|handle|kullanıcı adı|nick|nickname)\s*[:=]?\s*@?([A-Za-z0-9_.]{2,30})", re.I)
FROM_HINT = re.compile(r"\b(?:from|lives in|located in|based in|living in)\s+([A-Za-zÇĞİÖŞÜçğıöşü]{3,25})"
                       r"|\b([A-ZÇĞİÖŞÜ][a-zçğıöşü]{2,20})(?:'(?:da|de|ta|te|dan|den)|\s+(?:da|de)\s+yaşayan)", re.I)
FIND_NAME = re.compile(r"(?:find|investigate|look up|search for|who is|araştır|bul)\s+(?:everything\s+(?:on|about)\s+)?"
                       r"([a-zçğıöşü]{2,20}\s+[a-zçğıöşü]{2,20})(?=\s+(?:from|in|who|with|and)\b|[,.]|$)", re.I)
STOP = {"accounts", "everything", "the", "person", "this", "all", "profile", "profiles", "kişiyi", "hesaplarını"}


def detect_kind(s: str) -> str:
    s = s.strip()
    if EMAIL.fullmatch(s):
        return "email"
    try:
        ipaddress.ip_address(s)
        return "ip"
    except ValueError:
        pass
    if re.fullmatch(r"\+?[\d\s().-]{7,20}", s) and len(re.sub(r"\D", "", s)) >= 7:
        return "phone"
    if re.fullmatch(r"https?://\S+", s):
        return "url"
    if " " in s and re.fullmatch(r"[\w'’.\- ]{3,60}", s):
        return "name"
    if DOMAIN.fullmatch(s):
        return "domain"
    return "username"


def heuristic_parse(text: str) -> dict:
    seeds: list[dict] = []

    def add(kind, value):
        value = value.strip().strip(".,;")
        if value and not any(x["value"].lower() == value.lower() for x in seeds):
            seeds.append({"kind": kind, "value": value})
    t = text
    for m in EMAIL.findall(t):
        add("email", m)
    t2 = EMAIL.sub(" ", t)
    for m in URL.findall(t2):
        add("url", m)
    t2 = URL.sub(" ", t2)
    for m in phonenumbers.PhoneNumberMatcher(t2, "TR"):
        add("phone", phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.E164))
    for m in IPV4.findall(t2):
        add("ip", m)
    for m in HANDLE.findall(t2):
        add("username", m)
    for m in USER_HINT.findall(t2):
        add("username", m)
    for m in DOMAIN.findall(t2):
        if not any(m.lower() in x["value"].lower() for x in seeds):
            add("domain", m)
    for m in NAME_HINT.findall(t2) or QUOTED.findall(t2):
        add("name" if " " in m else "username", m)
    lm = FROM_HINT.search(t2)
    loc = None
    if lm:
        loc = (lm.group(1) or lm.group(2) or "").strip()
        loc = loc[:1].upper() + loc[1:] if loc else None
    if not any(s["kind"] == "name" for s in seeds):
        fm = FIND_NAME.search(t2)
        if fm and not (set(fm.group(1).lower().split()) & STOP):
            add("name", " ".join(w.capitalize() for w in fm.group(1).split()))
    if not any(s["kind"] == "name" for s in seeds):
        for m in CAPS_NAME.findall(t2):
            if not loc or loc not in m:
                add("name", m)
                break
    if not seeds and len(text.split()) == 1:
        add(detect_kind(text), text)
    return {"seeds": seeds, "location": loc, "context": None}


async def parse_query(text: str, ctx: Ctx) -> dict:
    res = heuristic_parse(text)
    if len(text.split()) >= 4 and ctx.ai.configured():
        prompt = ("Extract OSINT search seeds from the request. Return JSON {\"seeds\":[{\"kind\":"
                  "\"username|email|phone|name|domain|ip|url\",\"value\":\"...\"}],\"location\":str|null,"
                  "\"context\":str|null (job, school, interests that help disambiguate)}. Request:\n" + text)
        try:
            r = await ctx.ai.complete(prompt, tier="bulk", json_mode=True, max_tokens=500)
            j = r.get("json") or {}
            for s in j.get("seeds") or []:
                if isinstance(s, dict) and s.get("value") and s.get("kind") in ("username", "email", "phone", "name", "domain", "ip", "url"):
                    if not any(x["value"].lower() == str(s["value"]).lower() for x in res["seeds"]):
                        res["seeds"].append({"kind": s["kind"], "value": str(s["value"])})
            res["location"] = res["location"] or j.get("location")
            res["context"] = j.get("context")
            res["ai"] = r["provider"]
        except AIUnavailable:
            pass
    return res


@task("nlq.parse")
async def nlq_parse(params: dict, ctx: Ctx):
    yield {"type": "nlq", **(await parse_query(params["text"], ctx))}
    yield {"type": "done"}


async def _run(name, params, ctx, sink):
    load_modules()
    async for ev in TASKS[name](params, ctx):
        await sink(ev)
        if ctx.cancelled:
            break


@task("autopilot.run")
async def autopilot_run(params: dict, ctx: Ctx):
    t0 = time.monotonic()
    text = (params.get("text") or "").strip()
    parsed = await parse_query(text, ctx) if text else {"seeds": params.get("seeds") or []}
    seeds = parsed["seeds"]
    if not seeds:
        yield {"type": "error", "message": "no usable seed found — try a username, e-mail, phone, name or domain"}
        return
    depth_max = int(params.get("depth", 2))
    max_seeds = int(params.get("max_seeds", 10))
    profile = params.get("profile", "quick")
    title = params.get("case_name") or (seeds[0]["value"] if seeds else text[:60])
    case_id = await ensure_case(f"Autopilot · {title}", params.get("case_id"))
    yield {"type": "auto.plan", "seeds": seeds, "location": parsed.get("location"), "context": parsed.get("context"),
           "case_id": case_id, "depth": depth_max}

    queue = [(s, 0) for s in seeds]
    done: set[str] = set()
    accounts: list[dict] = []
    breaches: dict[str, dict] = {}
    stealers: list[dict] = []
    places: list[dict] = []
    facts: list[str] = []
    nodes: list[dict] = []
    edges: list[dict] = []
    buf: list[dict] = []

    async def sink(ev):
        buf.append(ev)

    while queue and len(done) < max_seeds and not ctx.cancelled:
        seed, depth = queue.pop(0)
        key = f"{seed['kind']}:{seed['value'].lower()}"
        if key in done:
            continue
        done.add(key)
        kind, value = seed["kind"], seed["value"]
        yield {"type": "auto.step", "seed": seed, "depth": depth, "status": "running", "n": len(done)}
        nodes.append({"kind": kind if kind != "url" else "url", "value": value, "label": value,
                      "data": {"seed": depth == 0, "depth": depth}})
        if seed.get("from"):
            edges.append({"src": seed["from"], "dst": f"{kind}:{value}", "kind": "pivot"})
        found = 0
        buf.clear()
        if kind == "username":
            last = 0.0
            load_modules()
            async for ev in TASKS["username.scan"]({"username": value, "profile": profile}, ctx):
                if ev["type"] == "result":
                    found += 1
                    accounts.append({**ev, "seed": value})
                    yield {"type": "auto.account", "seed": value, **ev}
                elif ev["type"] == "progress" and time.monotonic() - last > 1.0:
                    last = time.monotonic()
                    yield {"type": "auto.progress", "seed": value, "done": ev["done"], "total": ev["total"]}
                if ctx.cancelled:
                    break
        elif kind == "email":
            await _run("email.lookup", {"email": value}, ctx, sink)
            await _run("leaks.check", {"query": value, "kind": "email"}, ctx, sink)
            for ev in buf:
                if ev["type"] == "email.account" and ev["status"] == "registered":
                    found += 1
                    d = ev.get("details") or {}
                    acc = {"site": ev["service"].lower(), "name": ev["service"], "url": d.get("profile") or f"https://{ev['site']}",
                           "confidence": 0.95, "verified": True, "seed": value,
                           "profile": {"name": d.get("name"), "avatar": d.get("avatar"), "bio": d.get("bio"),
                                       "location": d.get("location"), "links": [a.get("url") for a in d.get("accounts", []) if a.get("url")] + d.get("links", []),
                                       "emails": [value]}}
                    accounts.append(acc)
                    yield {"type": "auto.account", **acc}
                elif ev["type"] == "email.meta":
                    for u in (ev.get("pivots") or {}).get("usernames", [])[:2]:
                        if depth + 1 <= depth_max:
                            queue.append(({"kind": "username", "value": u, "from": f"email:{value}"}, depth + 1))
                    if (ev.get("pivots") or {}).get("domain") and depth + 1 <= depth_max:
                        queue.append(({"kind": "domain", "value": ev["pivots"]["domain"], "from": f"email:{value}"}, depth + 1))
                elif ev["type"] == "leaks.breach":
                    breaches[ev["name"]] = ev
                    nodes.append({"kind": "breach", "value": ev["name"], "data": {"date": ev.get("date"), "data": ev.get("data"),
                                                                                   "domain": ev.get("domain")}})
                    edges.append({"src": f"email:{value}", "dst": f"breach:{ev['name']}", "kind": "exposed_in"})
                    found += 1
                elif ev["type"] == "leaks.stealer":
                    stealers.append(ev)
                    facts.append(f"{value}: infostealer infection on {ev.get('date')} ({ev.get('os')})")
            yield {"type": "auto.leaks", "seed": value, "breaches": [b for b in breaches.values()],
                   "stealers": len(stealers)}
        elif kind == "phone":
            await _run("phone.lookup", {"phone": value, "web": True}, ctx, sink)
            for ev in buf:
                if ev["type"] == "phone.meta" and ev.get("valid"):
                    found += 1
                    facts.append(f"phone {ev.get('international')}: {ev.get('line_type')}, {ev.get('carrier') or 'unknown carrier'}, {ev.get('location') or ev.get('region')}")
                    if ev.get("location"):
                        places.append({"text": f"{ev['location']}", "source": "phone"})
                    nodes[-1]["data"].update({k: ev.get(k) for k in ("carrier", "line_type", "region", "location")})
                elif ev["type"] == "search.results":
                    yield {"type": "auto.web", "seed": value, "results": ev.get("results", [])[:10]}
        elif kind == "name":
            await _run("name.lookup", {"name": value, "context": parsed.get("location") or ""}, ctx, sink)
            web = [r for ev in buf if ev["type"] == "search.results" for r in ev.get("results", [])]
            found += len(web)
            yield {"type": "auto.web", "seed": value, "results": web[:20]}
            for ev in buf:
                if ev["type"] == "name.variants" and depth + 1 <= depth_max:
                    for u in ev.get("items", [])[:3]:
                        queue.append(({"kind": "username", "value": u, "from": f"name:{value}"}, depth + 1))
        elif kind == "domain":
            await _run("domain.lookup", {"domain": value}, ctx, sink)
            for ev in buf:
                if ev["type"] == "domain.rdap" and ev.get("data"):
                    nodes[-1]["data"].update({"registered": ev["data"].get("registered"), "expires": ev["data"].get("expires")})
                    facts.append(f"domain {value} registered {ev['data'].get('registered')}")
                elif ev["type"] == "domain.subdomains":
                    found += len(ev.get("items", []))
                    nodes[-1]["data"]["subdomains"] = len(ev.get("items", []))
                elif ev["type"] == "ip.info" and ev.get("city"):
                    places.append({"text": f"{ev.get('city')}, {ev.get('country')}", "source": f"hosting of {value}"})
            yield {"type": "auto.domain", "seed": value, "events": [e for e in buf if e["type"] != "done"]}
        elif kind == "ip":
            await _run("ip.lookup", {"ip": value}, ctx, sink)
            for ev in buf:
                if ev["type"] == "ip.info":
                    found += 1
                    nodes[-1]["data"].update({k: ev.get(k) for k in ("country", "city", "isp", "org", "asn")})
                    if ev.get("lat") is not None:
                        places.append({"text": f"{ev.get('city')}, {ev.get('country')}", "source": f"ip {value}"})
        elif kind == "url":
            await _run("archive.lookup", {"url": value}, ctx, sink)
            found += sum(1 for e in buf if e["type"] == "archive.wayback")
        yield {"type": "auto.step", "seed": seed, "depth": depth, "status": "done", "found": found}

        # after each username round: resolve identity and follow pivots
        if kind in ("username", "email") and accounts:
            ident = []
            async for ev in TASKS["identity.resolve"]({"accounts": accounts, "seed": value, "use_ai": False}, ctx):
                if ev["type"] == "identity.result":
                    ident.append(ev)
            if ident:
                res = ident[0]
                yield {"type": "auto.identity", **{k: res[k] for k in ("groups", "summary", "pivots", "faces")}}
                if depth + 1 <= depth_max:
                    for u in res["pivots"]["usernames"][:5]:
                        queue.append(({"kind": "username", "value": u["value"], "from": f"{kind}:{value}"}, depth + 1))
                    for e in res["pivots"]["emails"][:3]:
                        queue.append(({"kind": "email", "value": e, "from": f"{kind}:{value}"}, depth + 1))
                    for d in res["pivots"]["domains"][:2]:
                        queue.append(({"kind": "domain", "value": d, "from": f"{kind}:{value}"}, depth + 1))
                    if res["pivots"]["usernames"] or res["pivots"]["emails"]:
                        yield {"type": "auto.pivot", "from": value, "pivots": res["pivots"]}

    # final identity with AI adjudication
    identity = None
    if accounts and not ctx.cancelled:
        yield {"type": "auto.stage", "stage": "identity"}
        async for ev in TASKS["identity.resolve"]({"accounts": accounts, "seed": seeds[0]["value"],
                                                   "use_ai": params.get("use_ai", True)}, ctx):
            if ev["type"] == "identity.result":
                identity = ev
        if identity:
            yield {"type": "auto.identity", **{k: identity[k] for k in ("groups", "summary", "pivots", "faces", "ai")}}
            for loc in identity["summary"]["locations"]:
                places.append({"text": loc, "source": "profiles"})
    # write the case
    grp = {}
    if identity:
        for g, items in identity["groups"].items():
            for it in items:
                grp[it["key"]] = g
    person = f"person:{(identity or {}).get('summary', {}).get('names', [None])[0] or seeds[0]['value']}" if identity else None
    if person:
        nodes.append({"kind": "person", "value": person.split(":", 1)[1], "data": {"names": identity["summary"]["names"],
                                                                                  "locations": identity["summary"]["locations"]}})
    for a in accounts:
        key = a.get("url") or a.get("site")
        g = grp.get(str(key), "possible")
        p = a.get("profile") or {}
        nodes.append({"kind": "account", "value": a["url"], "label": f"{a.get('name')} · {g}",
                      "data": {"url": a["url"], "site": a.get("name"), "group": g, "confidence": a.get("confidence"),
                               "name": p.get("name"), "bio": p.get("bio"), "location": p.get("location"),
                               "created": p.get("created"), "avatar": p.get("avatar")}})
        edges.append({"src": f"username:{a['seed']}" if not EMAIL.fullmatch(a.get("seed", "")) else f"email:{a['seed']}",
                      "dst": f"account:{a['url']}", "kind": "found"})
        if person and g in ("confirmed", "probable"):
            edges.append({"src": person, "dst": f"account:{a['url']}", "kind": "owns" if g == "confirmed" else "probably_owns",
                          "weight": 1 if g == "confirmed" else 0.6})
        for e in p.get("emails") or []:
            nodes.append({"kind": "email", "value": e.lower()})
            edges.append({"src": f"account:{a['url']}", "dst": f"email:{e.lower()}", "kind": "lists"})
        if p.get("location"):
            nodes.append({"kind": "location", "value": p["location"]})
            edges.append({"src": f"account:{a['url']}", "dst": f"location:{p['location']}", "kind": "located_at"})
    for s in stealers:
        nodes.append({"kind": "stealer", "value": f"{s.get('date')} {s.get('computer') or ''}".strip(), "data": s})
    stats = await add_items(case_id, nodes, edges)

    summary = None
    if params.get("use_ai", True) and ctx.ai.configured() and not ctx.cancelled:
        yield {"type": "auto.stage", "stage": "summary"}
        brief = {
            "seeds": seeds, "location_hint": parsed.get("location"), "context": parsed.get("context"),
            "identity": (identity or {}).get("summary"),
            "confirmed": [(x["name"], x["url"]) for x in (identity or {}).get("groups", {}).get("confirmed", [])][:30],
            "probable": [(x["name"], x["url"]) for x in (identity or {}).get("groups", {}).get("probable", [])][:20],
            "other_namesakes": len((identity or {}).get("groups", {}).get("other", [])),
            "breaches": [(b["name"], b.get("date"), b.get("data", [])[:6]) for b in breaches.values()][:25],
            "stealers": len(stealers), "facts": facts[:30], "places": [p["text"] for p in places][:15],
        }
        lang = "Turkish" if params.get("lang") == "tr" else "English"
        prompt = (f"Write an OSINT case summary in {lang} from these findings. Be factual, cite which platform each claim "
                  "comes from, separate confirmed facts from likely ones, and flag uncertainty. Return JSON: "
                  "{\"headline\": str, \"summary\": str (2-4 short paragraphs), \"key_facts\": [str], "
                  "\"confidence\": \"low|medium|high\", \"next_steps\": [str]}\n\nFINDINGS:\n" + str(brief)[:14000])
        try:
            r = await ctx.ai.complete(prompt, tier="smart", json_mode=True, max_tokens=1800)
            summary = {**(r.get("json") or {}), "provider": r["provider"], "model": r["model"]}
            if summary.get("summary"):
                from ..store import q
                await q("UPDATE cases SET notes=? WHERE id=?", (f"{summary.get('headline', '')}\n\n{summary['summary']}", case_id), write=True)
        except AIUnavailable as e:
            summary = {"error": str(e)}
    yield {"type": "auto.done", "case_id": case_id, "seeds_run": len(done), "accounts": len(accounts),
           "breaches": len(breaches), "stealers": len(stealers), "places": places[:30], "facts": facts,
           "summary": summary, "added": stats, "elapsed": round(time.monotonic() - t0, 1)}
    yield {"type": "done"}
