"""Identity resolution: which accounts are the *same person*?

Input: accounts found by any module (username scan, e-mail lookup, ...).
For every pair we collect evidence and weigh it (log-odds style):

  strong   same face (SFace), identical profile photo (pHash), one profile links
           to the other, shared e-mail, shared personal website
  medium   matching display name, similar bio, same location
  negative different face, conflicting name / location  -> "other namesake"

Accounts joined by strong evidence form clusters; the richest cluster is the
anchor identity. Every account is then labelled

  confirmed  same person (strong chain to the anchor)
  probable   medium evidence, nothing contradicting
  possible   same handle only, no evidence either way
  other      contradicting evidence: a different person with the same handle

Ambiguous cases can be adjudicated by the AI router (one batched call). The
evidence chain behind every label is returned so the UI can show *why*.
Also here: pivots (other handles, e-mails, domains found in linked profiles),
the digital-birth timeline and the sock-puppet detector.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from .. import vision as V
from ..ai import AIUnavailable
from ..net import domain_key
from ..store import many, now
from ..tasks import Ctx, task

SOCIAL_HOSTS = {
    "twitter.com", "x.com", "instagram.com", "facebook.com", "github.com", "gitlab.com", "tiktok.com",
    "youtube.com", "linkedin.com", "reddit.com", "t.me", "telegram.me", "twitch.tv", "medium.com",
    "pinterest.com", "soundcloud.com", "vk.com", "threads.net", "bsky.app", "mastodon.social", "keybase.io",
    "steamcommunity.com", "behance.net", "dribbble.com", "patreon.com", "linktr.ee", "about.me",
    "producthunt.com", "hackerone.com", "kaggle.com", "letterboxd.com", "spotify.com", "snapchat.com",
    "eksisozluk.com", "flickr.com", "tumblr.com", "devto", "dev.to", "codepen.io", "npmjs.com", "pypi.org",
}
RESERVED = {"in", "pub", "user", "users", "u", "profile", "channel", "c", "company", "groups", "watch", "share",
            "intent", "home", "explore", "p", "status", "hashtag", "search", "about", "login", "signup", "add",
            "people", "pages", "events", "jobs", "school", "embed", "@me", "settings", "accounts", "id"}

WEIGHT_STRONG = 2.5
# shared links to these say nothing about identity (community invites, app stores, payment pages, big portals)
COMMON_HOSTS = {"discord.gg", "discord.com", "discordapp.com", "google.com", "apple.com", "microsoft.com", "wikipedia.org",
                "paypal.me", "paypal.com", "ko-fi.com", "buymeacoffee.com", "amazon.com", "steampowered.com",
                "play.google.com", "apps.apple.com", "bit.ly", "goo.gl", "t.co", "creativecommons.org", "w3.org",
                "cloudflare.com", "gravatar.com", "wordpress.org", "mozilla.org", "facebook.net", "googleapis.com"}
PERSON = re.compile(r"^[^\W\d_]{2,}(?:[ '\-][^\W\d_]{1,}){1,3}$")


NOT_NAME = {"profile", "profil", "user", "users", "sign", "up", "login", "log", "page", "search", "privacy", "gate",
            "creator", "channel", "gifs", "gif", "videos", "photos", "official", "account", "home", "welcome", "member",
            "members", "mega", "stories", "posts", "blog", "shop", "store", "music", "gaming", "games", "tv", "news",
            "media", "the", "documentaires", "kwejki", "użytkownika", "uye", "üye", "hesabı", "kullanıcı", "community",
            "forum", "portfolio", "projects", "repositories", "overview", "not", "found", "error", "loading", "app",
            "albums", "album", "freelancer", "developer", "artist", "by", "contact", "support", "help", "center",
            "centre", "terms", "cookie", "cookies", "settings", "download", "dashboard", "subscribe", "followers",
            "following", "explore", "discover", "trending", "feed", "register", "signup", "signin", "about"}


def person_like(n: str) -> bool:
    if not n or not PERSON.match(n.strip()) or not n.strip()[0].isupper():
        return False
    words = {w.lower() for w in re.split(r"[ '\-]", n) if w}
    return not (words & NOT_NAME) and not n.isupper()


def _norm_url(u: str) -> str:
    try:
        p = urlsplit(u.strip())
    except ValueError:
        return u.lower()
    return f"{(p.hostname or '').removeprefix('www.').removeprefix('m.')}{p.path.rstrip('/')}".lower()


def handle_from_link(u: str) -> tuple[str, str] | None:
    """('github.com', 'torvalds') from a social profile URL; None for non-profile links."""
    try:
        p = urlsplit(u)
    except ValueError:
        return None
    host = (p.hostname or "").removeprefix("www.").removeprefix("m.").lower()
    if host not in SOCIAL_HOSTS and domain_key(u) not in SOCIAL_HOSTS:
        return None
    segs = [s for s in p.path.split("/") if s]
    if host in ("linkedin.com",) and len(segs) >= 2 and segs[0] == "in":
        return host, segs[1].lower()
    if host == "youtube.com" and segs and segs[0].startswith("@"):
        return host, segs[0][1:].lower()
    if host == "reddit.com" and len(segs) >= 2 and segs[0] in ("u", "user"):
        return host, segs[1].lower()
    if not segs:
        return None
    h = segs[0].lstrip("@").lower()
    if h in RESERVED or len(h) < 2 or not re.match(r"^[\w.\-]{2,40}$", h):
        return None
    return host, h


GENERIC_LOCAL = {"contact", "info", "support", "service", "help", "noreply", "no-reply", "admin", "press", "privacy",
                 "abuse", "sales", "hello", "team", "legal", "webmaster", "feedback", "security", "jobs", "careers",
                 "marketing", "media", "office", "mail", "hi", "partners", "billing", "dmca", "copyright", "ads"}


def clean_name(n: str | None, handle: str = "") -> str:
    """Display name from a page title: drop site suffixes, '(@handle)', 'Profile:' prefixes and bare handles."""
    if not n or not isinstance(n, str):
        return ""
    n = re.sub(r"<!\[CDATA\[|\]\]>", "", n)
    n = re.sub(r"^(?:stories|posts|articles|videos|photos|tweets|projects|repositories)\s+(?:by|from|of)\s+", "", n.strip(), flags=re.I)
    s = re.split(r"\s+[|–—·•»:/-]\s+|\s+on\s+[A-Z][\w.]+$", n.strip())[0]
    s = re.sub(r"\(@?[\w.\-]+\)", "", s)
    s = re.sub(r"^(profil[e]?|user|kullanıcı|member|üye|perfil)\s*[:\-]\s*", "", s, flags=re.I)
    s = re.sub(r"['’]s(?:\s.*)?$", "", s)
    s = s.replace("@", "").strip(" -|:·")
    if not re.search(r"[^\W\d_]", s) or len(s) > 60:
        return ""
    from ..variants import ascii_fold
    h = re.sub(r"[^a-z0-9]", "", ascii_fold(handle or ""))
    if h and re.sub(r"[^a-z0-9]", "", ascii_fold(s)) == h:
        return ""
    return s


def _profile_text(a: dict, k: str) -> str:
    v = (a.get("profile") or {}).get(k)
    if k == "name":
        return clean_name(v, a.get("handle", ""))
    return v.strip() if isinstance(v, str) else ""


def own_emails(a: dict) -> set[str]:
    """Personal-looking e-mails on a profile (drops the site's own contact@/support@ addresses)."""
    own = domain_key(a.get("url", ""))
    out = set()
    for e in (a.get("profile") or {}).get("emails") or []:
        e = e.lower().strip()
        if "@" not in e:
            continue
        local, dom = e.split("@", 1)
        if local in GENERIC_LOCAL or domain_key("https://" + dom) == own:
            continue
        out.add(e)
    return out


def _richness(a: dict) -> float:
    p = a.get("profile") or {}
    return sum(1 for k in ("name", "bio", "avatar", "location", "website", "created", "emails", "links") if p.get(k))


# ── avatar analysis ────────────────────────────────────────────────
async def analyse_avatars(accounts: list[dict], ctx: Ctx, progress=None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    sem = asyncio.Semaphore(6)
    try:
        await V.warm_models(ctx.settings.proxy)
        faces_ok = True
    except Exception:
        faces_ok = False
    done = 0
    todo = [a for a in accounts if (a.get("profile") or {}).get("avatar")]

    async def one(a):
        nonlocal done
        url = a["profile"]["avatar"]
        rec = {"url": url, "placeholder": V.placeholder_url(url)}
        if not rec["placeholder"] and not ctx.cancelled:
            async with sem:
                r = await ctx.net.fetch("GET", url, headers={"accept": "image/*"}, retries=1, timeout=20, keep_bytes=True)
            if r.status == 200 and r.content and len(r.content) > 300:
                h = await asyncio.to_thread(V.hashes, r.content)
                if h:
                    rec.update(phash=h["phash"], dhash=h["dhash"], placeholder=h["placeholder"])
                if faces_ok and h and not h["placeholder"]:
                    try:
                        fs = await asyncio.to_thread(V.faces, r.content, ctx.settings.proxy, 640)
                    except Exception:
                        fs = []
                    rec["faces"] = len(fs)
                    if fs:
                        rec["emb"] = fs[0]["emb"]
        out[a["key"]] = rec
        done += 1
        if progress:
            await progress(done, len(todo))

    await asyncio.gather(*(one(a) for a in todo))
    # identical images on many unrelated accounts with no face = a shared stock/default picture
    by_hash: dict[str, list[str]] = {}
    for k, r in out.items():
        if r.get("phash") and not r.get("faces"):
            by_hash.setdefault(r["phash"], []).append(k)
    for ks in by_hash.values():
        if len(ks) >= 4:
            for k in ks:
                out[k]["placeholder"] = True
    return out


async def index_images(accounts: list[dict], av: dict[str, dict]) -> None:
    rows = []
    for a in accounts:
        r = av.get(a["key"])
        if not r or r.get("placeholder") or not r.get("phash"):
            continue
        rows.append((r["url"], a.get("url"), a.get("name") or a.get("site"), (a.get("profile") or {}).get("name"),
                     r["phash"], r.get("dhash"), V.emb_to_blob(r.get("emb")), now()))
    if rows:
        await many("INSERT OR REPLACE INTO images(url, account_url, site, label, phash, dhash, face, created) "
                   "VALUES (?,?,?,?,?,?,?,?)", rows)


# ── pairwise evidence ──────────────────────────────────────────────
def pair_evidence(a: dict, b: dict, av: dict[str, dict]) -> list[dict]:
    ev: list[dict] = []
    ra, rb = av.get(a["key"]) or {}, av.get(b["key"]) or {}
    # faces
    if ra.get("emb") is not None and rb.get("emb") is not None:
        s = V.face_sim(ra["emb"], rb["emb"])
        if s >= V.FACE_STRONG:
            ev.append({"kind": "face", "w": 3.0, "detail": f"same face (similarity {s:.2f})"})
        elif s >= V.FACE_SAME:
            ev.append({"kind": "face", "w": 1.6, "detail": f"probably the same face ({s:.2f})"})
        elif s < 0.18:
            ev.append({"kind": "face", "w": -2.5, "detail": f"different faces ({s:.2f})"})
    # identical avatar
    if ra.get("phash") and rb.get("phash") and not ra.get("placeholder") and not rb.get("placeholder"):
        d = V.hamming(ra["phash"], rb["phash"])
        if d <= 6:
            ev.append({"kind": "avatar", "w": 3.0, "detail": f"same profile photo (distance {d})"})
    # cross-links
    pa, pb = a.get("profile") or {}, b.get("profile") or {}
    ua, ub = _norm_url(a.get("url", "")), _norm_url(b.get("url", ""))
    la = {_norm_url(x) for x in pa.get("links") or []}
    lb = {_norm_url(x) for x in pb.get("links") or []}
    if ub and ub in la:
        ev.append({"kind": "link", "w": 3.2, "detail": f"{a.get('name')} profile links to {b.get('name')}"})
    if ua and ua in lb:
        ev.append({"kind": "link", "w": 3.2, "detail": f"{b.get('name')} profile links to {a.get('name')}"})
    # shared emails / website
    ea, eb = own_emails(a), own_emails(b)
    if ea & eb:
        ev.append({"kind": "email", "w": 3.0, "detail": "shared e-mail " + ", ".join(sorted(ea & eb))[:80]})
    wa = {domain_key(x) for x in ([pa.get("website")] if pa.get("website") else []) + list(pa.get("links") or [])}
    wb = {domain_key(x) for x in ([pb.get("website")] if pb.get("website") else []) + list(pb.get("links") or [])}
    own = {domain_key(a.get("url", "")), domain_key(b.get("url", ""))}
    personal = {d for d in (wa & wb) if d and d not in SOCIAL_HOSTS and d not in COMMON_HOSTS and d not in own}
    if personal:
        ev.append({"kind": "website", "w": 2.6, "detail": "same personal site " + ", ".join(sorted(personal))[:80]})
    # name
    na, nb = _profile_text(a, "name"), _profile_text(b, "name")
    if na and nb and len(na) > 2 and len(nb) > 2:
        pa_, pb_ = person_like(na), person_like(nb)
        r = fuzz.token_set_ratio(na.lower(), nb.lower())
        if pa_ and pb_:
            fa, fb = na.lower().split()[0], nb.lower().split()[0]
            if r >= 90 and fuzz.ratio(fa, fb) >= 80:
                ev.append({"kind": "name", "w": 1.2, "detail": f"same name “{na}”"})
            elif fuzz.ratio(fa, fb) < 60 and len(na.split()) > 1 and len(nb.split()) > 1:
                ev.append({"kind": "name", "w": -1.6, "detail": f"different people “{na}” / “{nb}”"})
            elif r >= 75:
                ev.append({"kind": "name", "w": 0.5, "detail": f"similar names “{na}” / “{nb}”"})
        elif r >= 95 and (pa_ or pb_):
            ev.append({"kind": "name", "w": 0.6, "detail": f"same display name “{na}”"})
    # location
    oa, ob = _profile_text(a, "location"), _profile_text(b, "location")
    if oa and ob:
        r = fuzz.token_set_ratio(oa.lower(), ob.lower())
        if r >= 85:
            ev.append({"kind": "location", "w": 0.7, "detail": f"same location “{oa}”"})
        elif r <= 30:
            ev.append({"kind": "location", "w": -0.7, "detail": f"different locations “{oa}” / “{ob}”"})
    # bio
    ba, bb = _profile_text(a, "bio"), _profile_text(b, "bio")
    if len(ba) > 25 and len(bb) > 25:
        r = fuzz.token_set_ratio(ba.lower(), bb.lower())
        if r >= 80:
            ev.append({"kind": "bio", "w": 1.1, "detail": "near-identical bio"})
        elif r >= 65:
            ev.append({"kind": "bio", "w": 0.5, "detail": "similar bio"})
    return ev


class _DSU:
    def __init__(self, keys):
        self.p = {k: k for k in keys}

    def find(self, k):
        while self.p[k] != k:
            self.p[k] = self.p[self.p[k]]
            k = self.p[k]
        return k

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def resolve(accounts: list[dict], av: dict[str, dict]) -> dict:
    keys = [a["key"] for a in accounts]
    by_key = {a["key"]: a for a in accounts}
    edges = []
    doms = [domain_key(a.get("url", "")) for a in accounts]
    for i in range(len(accounts)):
        for j in range(i + 1, len(accounts)):
            if doms[i] and doms[i] == doms[j]:
                continue  # regional copies of one service share boilerplate, not identity
            ev = pair_evidence(accounts[i], accounts[j], av)
            if ev:
                edges.append({"a": accounts[i]["key"], "b": accounts[j]["key"], "w": round(sum(e["w"] for e in ev), 2),
                              "evidence": ev})
    dsu = _DSU(keys)
    for e in edges:
        if e["w"] >= WEIGHT_STRONG and not any(x["w"] < -2 for x in e["evidence"]):
            dsu.union(e["a"], e["b"])
    comps: dict[str, list[str]] = {}
    for k in keys:
        comps.setdefault(dsu.find(k), []).append(k)

    def comp_score(members):
        services = {domain_key(by_key[m].get("url", "")) for m in members}
        return sum(by_key[m].get("confidence", 0.5) + 0.15 * _richness(by_key[m]) + (0.3 if by_key[m].get("verified") else 0)
                   + (1.0 if (av.get(m) or {}).get("faces") else 0) for m in members) + (2.0 if len(services) > 1 else 0)

    anchor_root = max(comps, key=lambda r: comp_score(comps[r])) if comps else None
    anchor = set(comps.get(anchor_root, []))
    labels: dict[str, dict] = {}
    adj: dict[str, list[dict]] = {}
    for e in edges:
        adj.setdefault(e["a"], []).append({**e, "other": e["b"]})
        adj.setdefault(e["b"], []).append({**e, "other": e["a"]})
    for k in keys:
        if k in anchor:
            why = [x for e in adj.get(k, []) if e["other"] in anchor for x in e["evidence"] if x["w"] > 0]
            labels[k] = {"group": "confirmed" if len(anchor) > 1 else "anchor", "score": 1.0, "why": why[:6]}
            continue
        pos = [e for e in adj.get(k, []) if e["other"] in anchor]
        best = max((e["w"] for e in pos), default=0.0)
        worst = min((x["w"] for e in pos for x in e["evidence"]), default=0.0)
        why = [x for e in pos for x in e["evidence"]]
        if worst <= -1.5 and best < WEIGHT_STRONG:
            g = "other"
        elif best >= WEIGHT_STRONG:
            g = "confirmed"
        elif best >= 0.9:
            g = "probable"
        else:
            g = "possible"
        labels[k] = {"group": g, "score": round(max(0.0, min(1.0, 0.5 + best / 6)), 2), "why": why[:6]}
    if len(anchor) == 1:
        labels[next(iter(anchor))]["group"] = "confirmed"
    return {"anchor": sorted(anchor), "labels": labels, "edges": edges, "clusters": list(comps.values())}


def anchor_summary(accounts: list[dict], keys: set[str]) -> dict:
    names, locs, emails, sites, links, bios = {}, {}, set(), [], set(), []
    for a in accounts:
        if a["key"] not in keys:
            continue
        p = a.get("profile") or {}
        nm = _profile_text(a, "name")
        if nm:
            names[nm] = names.get(nm, 0) + 1
        if p.get("location"):
            locs[p["location"]] = locs.get(p["location"], 0) + 1
        emails.update(own_emails(a))
        links.update(p.get("links") or [])
        if p.get("bio"):
            bios.append(p["bio"][:200])
        sites.append(a.get("name") or a.get("site"))
    return {"names": sorted(names, key=lambda n: (not person_like(n), -names[n]))[:5], "locations": sorted(locs, key=lambda n: -locs[n])[:5],
            "emails": sorted(emails)[:20], "sites": sites[:40], "links": sorted(links)[:40], "bios": bios[:5]}


def pivots(accounts: list[dict], keys: set[str], seed: str = "") -> dict:
    handles: dict[str, set] = {}
    emails, domains = set(), set()
    seed_l = seed.lower().lstrip("@")
    for a in accounts:
        if a["key"] not in keys:
            continue
        p = a.get("profile") or {}
        emails.update(own_emails(a))
        for u in (p.get("links") or []) + ([p["website"]] if p.get("website") else []):
            hl = handle_from_link(u)
            brand = domain_key(a.get("url", "")).split(".")[0]
            if hl and brand and len(brand) > 2 and brand in hl[1]:
                hl = None  # the site's own social account, not the person's
            if hl and hl[1] != seed_l:
                handles.setdefault(hl[1], set()).add(hl[0])
            d = domain_key(u)
            if d and d not in SOCIAL_HOSTS and d not in COMMON_HOSTS and "." in d and d != domain_key(a.get("url", "")):
                domains.add(d)
        if p.get("username") and p["username"].lower().lstrip("@") != seed_l:
            handles.setdefault(p["username"].lower().lstrip("@"), set()).add(a.get("name", ""))
    return {"usernames": [{"value": h, "seen_on": sorted(s)} for h, s in sorted(handles.items(), key=lambda kv: -len(kv[1]))][:30],
            "emails": sorted(emails)[:30], "domains": sorted(domains)[:30]}


async def ai_adjudicate(ctx: Ctx, accounts: list[dict], res: dict) -> list[dict]:
    """One batched call: ask the model to compare ambiguous accounts with the anchor identity."""
    if not ctx.ai.configured():
        return []
    anchor = set(res["anchor"])
    summary = anchor_summary(accounts, anchor)
    amb = [a for a in accounts if res["labels"][a["key"]]["group"] in ("probable", "possible") and _richness(a) >= 1][:25]
    if not amb:
        return []
    lines = []
    for a in amb:
        p = a.get("profile") or {}
        lines.append({"id": a["key"], "site": a.get("name"), "name": p.get("name"), "bio": (p.get("bio") or "")[:220],
                      "location": p.get("location"), "links": (p.get("links") or [])[:5], "created": p.get("created")})
    prompt = (
        "You are an OSINT analyst doing identity resolution. ANCHOR identity (accounts already confirmed to be one person):\n"
        f"{summary}\n\nCANDIDATE accounts that share the handle:\n{lines}\n\n"
        "For each candidate decide if it is the SAME person as the anchor, a DIFFERENT person (namesake), or UNCLEAR. "
        "Use concrete evidence only (name, language, location, profession, links, bio topics). Be conservative. "
        'Answer JSON: {"decisions":[{"id":"...","verdict":"same|different|unclear","reason":"short evidence"}]}'
    )
    try:
        r = await ctx.ai.complete(prompt, tier="smart" if len(amb) <= 25 else "bulk", json_mode=True, max_tokens=2500)
    except AIUnavailable:
        return []
    out = []
    for d in (r.get("json") or {}).get("decisions", []) or []:
        k = d.get("id")
        if k not in res["labels"]:
            continue
        v = (d.get("verdict") or "").lower()
        lab = res["labels"][k]
        evid = {"kind": "ai", "w": 0, "detail": f"{r['provider']}: {d.get('reason', '')}"[:220]}
        if v == "same":
            lab["group"] = "confirmed" if lab["group"] == "probable" else "probable"
            evid["w"] = 1.0
        elif v == "different":
            lab["group"] = "other"
            evid["w"] = -1.0
        lab["why"] = [evid] + lab["why"]
        out.append({"id": k, "verdict": v, "reason": d.get("reason"), "provider": r["provider"]})
    return out


def _accounts(params: dict) -> list[dict]:
    accs = []
    seen = set()
    for i, a in enumerate(params.get("accounts") or []):
        k = str(a.get("key") or a.get("url") or a.get("site") or i)
        if k in seen:
            continue
        seen.add(k)
        accs.append({**a, "key": k, "handle": a.get("handle") or params.get("seed") or ""})
    return accs


@task("identity.resolve")
async def identity_resolve(params: dict, ctx: Ctx):
    accounts = _accounts(params)
    if not accounts:
        yield {"type": "error", "message": "no accounts to resolve"}
        return
    yield {"type": "identity.start", "accounts": len(accounts)}
    q: asyncio.Queue = asyncio.Queue()

    async def prog(done, total):
        await q.put({"type": "identity.progress", "stage": "avatars", "done": done, "total": total})

    t = asyncio.create_task(analyse_avatars(accounts, ctx, prog))
    while not t.done():
        try:
            yield await asyncio.wait_for(q.get(), 0.5)
        except asyncio.TimeoutError:
            pass
    while not q.empty():
        yield q.get_nowait()
    av = t.result()
    await index_images(accounts, av)
    yield {"type": "identity.progress", "stage": "evidence", "done": 0, "total": 1}
    res = await asyncio.to_thread(resolve, accounts, av)
    ai = []
    if params.get("use_ai", True):
        yield {"type": "identity.progress", "stage": "ai", "done": 0, "total": 1}
        ai = await ai_adjudicate(ctx, accounts, res)
    groups: dict[str, list] = {"confirmed": [], "probable": [], "possible": [], "other": []}
    for a in accounts:
        lab = res["labels"][a["key"]]
        r = av.get(a["key"]) or {}
        g = "confirmed" if lab["group"] == "anchor" else lab["group"]
        groups[g].append({"key": a["key"], "site": a.get("site"), "name": a.get("name"), "url": a.get("url"),
                          "score": lab["score"], "why": lab["why"], "face": bool(r.get("faces")),
                          "avatar": (a.get("profile") or {}).get("avatar"),
                          "display": _profile_text(a, "name") or None})
    keep = set(res["anchor"]) | {a["key"] for a in accounts if res["labels"][a["key"]]["group"] in ("confirmed", "probable")}
    summary = anchor_summary(accounts, keep)
    edges = [{"a": e["a"], "b": e["b"], "w": e["w"], "evidence": e["evidence"]} for e in res["edges"] if abs(e["w"]) >= 0.6]
    yield {"type": "identity.result", "groups": groups, "anchor": res["anchor"], "summary": summary,
           "edges": edges[:400], "ai": ai, "pivots": pivots(accounts, keep, params.get("seed", "")),
           "faces": sum(1 for r in av.values() if r.get("faces")), "avatars": len(av)}
    yield {"type": "done"}


# ── timeline ───────────────────────────────────────────────────────
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MONTHS.update({"oca": 1, "şub": 2, "sub": 2, "nis": 4, "haz": 6, "tem": 7, "ağu": 8, "agu": 8, "eyl": 9, "eki": 10,
               "kas": 11, "ara": 12})


def parse_date(v) -> str | None:
    """Best-effort: ISO, unix seconds/ms, 'Joined March 2015', '2015'. Returns YYYY-MM-DD / YYYY-MM / YYYY."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and re.fullmatch(r"\d{9,13}", v.strip())):
        x = float(v)
        if x > 1e12:
            x /= 1000
        if 6e8 < x < 2.2e9:
            return datetime.fromtimestamp(x, tz=timezone.utc).strftime("%Y-%m-%d")
        return None
    s = str(v).strip().lower()
    m = re.search(r"((?:19|20)\d\d)-(\d\d)(?:-(\d\d))?", s)
    if m:
        return "-".join(x for x in m.groups() if x)
    m = re.search(r"(\d{1,2})[./](\d{1,2})[./]((?:19|20)\d\d)", s)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.search(r"([a-zçğıöşü]{3})[a-zçğıöşü]*\.?\s+(\d{1,2},\s*)?((?:19|20)\d\d)", s)
    if m and m.group(1) in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(1)]:02d}"
    m = re.search(r"\b((?:19|20)\d\d)\b", s)
    if m and 1990 <= int(m.group(1)) <= datetime.now().year:
        return m.group(1)
    return None


@task("timeline.build")
async def timeline_build(params: dict, ctx: Ctx):
    items = []
    for a in params.get("accounts") or []:
        d = parse_date((a.get("profile") or {}).get("created"))
        if d:
            items.append({"date": d, "kind": "account", "label": f"{a.get('name')} account created", "url": a.get("url")})
    for b in params.get("breaches") or []:
        d = parse_date(b.get("date"))
        if d:
            items.append({"date": d, "kind": "breach", "label": f"Exposed in {b.get('name')} breach",
                          "detail": ", ".join((b.get("data") or [])[:6])})
    for s in params.get("stealers") or []:
        d = parse_date(s.get("date"))
        if d:
            items.append({"date": d, "kind": "stealer", "label": "Device infected by an infostealer", "detail": s.get("os")})
    for e in params.get("events") or []:
        d = parse_date(e.get("date"))
        if d:
            items.append({**e, "date": d})
    items.sort(key=lambda x: x["date"])
    first = next((i for i in items if i["kind"] == "account"), None)
    yield {"type": "timeline", "items": items, "birth": first}
    yield {"type": "done"}


# ── sock-puppet detector ───────────────────────────────────────────
def _num(v) -> float | None:
    if v is None:
        return None
    s = str(v).strip().lower().replace(",", "").replace(" ", "")
    m = re.match(r"([\d.]+)([km]?)", s)
    if not m:
        return None
    try:
        x = float(m.group(1))
    except ValueError:
        return None
    return x * (1000 if m.group(2) == "k" else 1_000_000 if m.group(2) == "m" else 1)


def _randomish(u: str) -> bool:
    u = u.lower()
    if re.search(r"\d{4,}$", u):
        return True
    letters = re.sub(r"[^a-z]", "", u)
    if len(letters) >= 8 and not re.search(r"[aeiou]{1}", letters[2:7]):
        return True
    return bool(re.fullmatch(r"[a-z]+[_.]?[a-z]+\d{2,}", u)) and len(u) > 12


@task("sockpuppet.score")
async def sockpuppet_score(params: dict, ctx: Ctx):
    accounts = _accounts(params)
    av = await analyse_avatars(accounts, ctx) if params.get("check_avatars", True) else {}
    results = []
    created = []
    for a in accounts:
        p = a.get("profile") or {}
        r = av.get(a["key"]) or {}
        score, why = 0, []
        handle = p.get("username") or a.get("username") or (a.get("url", "").rstrip("/").rsplit("/", 1)[-1])
        if not p.get("avatar") or r.get("placeholder"):
            score += 15
            why.append("default or missing profile photo")
        elif r.get("faces") == 0:
            score += 6
            why.append("profile photo shows no face")
        if handle and _randomish(handle):
            score += 15
            why.append("auto-generated looking handle")
        if not p.get("bio"):
            score += 8
            why.append("empty bio")
        if not p.get("name"):
            score += 5
            why.append("no display name")
        d = parse_date(p.get("created"))
        if d:
            created.append((d, a["key"]))
            try:
                age = (datetime.now() - datetime.strptime(d[:7] + "-01" if len(d) >= 7 else d + "-01-01", "%Y-%m-%d")).days
                if age < 180:
                    score += 20
                    why.append(f"account is young ({age} days)")
            except ValueError:
                pass
        fol, fing = _num(p.get("followers")), _num(p.get("following"))
        if fol is not None and fol < 10:
            score += 10
            why.append(f"very few followers ({int(fol)})")
        if fol is not None and fing is not None and fing > 10 * max(fol, 1) and fing > 200:
            score += 10
            why.append("follows far more accounts than follow it")
        results.append({"key": a["key"], "name": a.get("name"), "url": a.get("url"), "score": score, "why": why})
    # network-level: same photo under different names, accounts created in the same burst
    keys = list(av)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            ra, rb = av[keys[i]], av[keys[j]]
            if ra.get("phash") and rb.get("phash") and not ra.get("placeholder") and V.hamming(ra["phash"], rb["phash"]) <= 6:
                acc = {a["key"]: a for a in accounts}
                na = ((acc[keys[i]].get("profile") or {}).get("name") or "").lower()
                nb = ((acc[keys[j]].get("profile") or {}).get("name") or "").lower()
                if na and nb and fuzz.token_set_ratio(na, nb) < 50:
                    for r in results:
                        if r["key"] in (keys[i], keys[j]):
                            r["score"] += 25
                            r["why"].append("same photo used under a different name")
    created.sort()
    for (d1, k1), (d2, k2) in zip(created, created[1:]):
        if len(d1) >= 7 and d1[:7] == d2[:7]:
            for r in results:
                if r["key"] in (k1, k2):
                    r["score"] += 8
                    r["why"].append("created in the same month as another account in this set")
    for r in results:
        r["score"] = min(100, r["score"])
        r["level"] = "high" if r["score"] >= 55 else "medium" if r["score"] >= 30 else "low"
    results.sort(key=lambda r: -r["score"])
    net_score = round(sum(r["score"] for r in results) / max(1, len(results)))
    yield {"type": "sockpuppet.result", "accounts": results, "network_score": net_score}
    yield {"type": "done"}
