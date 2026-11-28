"""Meta search across several engines (not just Google).

Engines: Bing (RSS), DuckDuckGo (html), Mojeek, Yahoo, Brave (API key, optional),
Google Programmable Search is intentionally not required. Results are merged
with reciprocal-rank fusion — links several engines agree on rise to the top.
"""

from __future__ import annotations

import asyncio
import html
import re
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit

from selectolax.lexbor import LexborHTMLParser

from ..config import get_secret
from ..tasks import Ctx, task
from ..util import jparse

UA_HDR = {"accept-language": "en-US,en;q=0.9,tr;q=0.8"}


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


async def bing(net, q, n):
    r = await net.fetch("GET", f"https://www.bing.com/search?q={quote_plus(q)}&format=rss&count={n}", headers=UA_HDR)
    out = []
    for item in re.findall(r"<item>(.*?)</item>", r.text or "", re.S):
        link = re.search(r"<link>(.*?)</link>", item, re.S)
        title = re.search(r"<title>(.*?)</title>", item, re.S)
        desc = re.search(r"<description>(.*?)</description>", item, re.S)
        if link:
            out.append({"url": _clean(link.group(1)), "title": _clean(title.group(1) if title else ""),
                        "snippet": _clean(desc.group(1) if desc else "")})
    return out


async def duckduckgo(net, q, n):
    r = await net.fetch("POST", "https://html.duckduckgo.com/html/", body=f"q={quote_plus(q)}",
                        headers={**UA_HDR, "content-type": "application/x-www-form-urlencoded"})
    out = []
    if not r.text:
        return out
    tree = LexborHTMLParser(r.text)
    for res in tree.css(".result")[:n]:
        a = res.css_first("a.result__a")
        if not a:
            continue
        href = a.attributes.get("href") or ""
        if "uddg=" in href:
            href = unquote(parse_qs(urlsplit(href).query).get("uddg", [href])[0])
        sn = res.css_first(".result__snippet")
        out.append({"url": href, "title": _clean(a.text()), "snippet": _clean(sn.text() if sn else "")})
    return out


async def google_cse(net, q, n):
    """Google Programmable Search JSON API (free 100 queries/day with the user's own key + cx)."""
    key, cx = get_secret("google"), get_secret("google_cx")
    if not key or not cx:
        return None
    out = []
    for start in (1, 11)[: 1 + (n > 10)]:
        r = await net.fetch("GET", f"https://www.googleapis.com/customsearch/v1?key={key}&cx={cx}&q={quote_plus(q)}&start={start}")
        data = jparse(r) or {}
        out += [{"url": x.get("link"), "title": _clean(x.get("title")), "snippet": _clean(x.get("snippet"))}
                for x in data.get("items", [])]
    return out


def dork_links(q: str) -> dict[str, str]:
    """One-click links so the investigator can run the same query in any engine, in their own browser."""
    e = quote_plus(q)
    return {
        "Google": f"https://www.google.com/search?q={e}",
        "Bing": f"https://www.bing.com/search?q={e}",
        "Yandex": f"https://yandex.com/search/?text={e}",
        "DuckDuckGo": f"https://duckduckgo.com/?q={e}",
        "Brave": f"https://search.brave.com/search?q={e}",
        "Baidu": f"https://www.baidu.com/s?wd={e}",
        "Startpage": f"https://www.startpage.com/do/search?q={e}",
    }


def _relevant(item: dict, q: str) -> bool:
    terms = [t.lower() for t in re.findall(r"[\w@.+-]{3,}", re.sub(r"\b(site|filetype|inurl|intitle):\S+", "", q))
             if t.lower() not in ("and", "the", "or")]
    if not terms:
        return True
    hay = f"{item.get('title', '')} {item.get('snippet', '')} {item.get('url', '')}".lower()
    return any(t in hay for t in terms)


async def yahoo(net, q, n):
    r = await net.fetch("GET", f"https://search.yahoo.com/search?p={quote_plus(q)}&n={n}", headers=UA_HDR)
    out = []
    if not r.text:
        return out
    tree = LexborHTMLParser(r.text)
    for d in tree.css("div.algo")[:n]:
        a = d.css_first("h3 a") or d.css_first("a")
        if not a:
            continue
        href = a.attributes.get("href") or ""
        m = re.search(r"/RU=([^/]+)/", href)
        if m:
            href = unquote(m.group(1))
        sn = d.css_first(".compText")
        title = d.css_first("h3")
        out.append({"url": href, "title": _clean(title.text() if title else a.text()), "snippet": _clean(sn.text() if sn else "")})
    return out


async def brave(net, q, n):
    key = get_secret("brave")
    if not key:
        return None
    r = await net.fetch("GET", f"https://api.search.brave.com/res/v1/web/search?q={quote_plus(q)}&count={min(n, 20)}",
                        headers={"accept": "application/json", "x-subscription-token": key})
    data = jparse(r) or {}
    return [{"url": x.get("url"), "title": _clean(x.get("title")), "snippet": _clean(x.get("description"))}
            for x in (data.get("web") or {}).get("results", [])]


ENGINES = {"google": google_cse, "brave": brave, "bing": bing, "yahoo": yahoo, "duckduckgo": duckduckgo}


def _norm(u: str) -> str:
    try:
        p = urlsplit(u)
    except ValueError:
        return u
    return f"{(p.hostname or '').removeprefix('www.')}{p.path.rstrip('/')}".lower()


async def metasearch(q: str, ctx: Ctx, *, limit: int = 30, engines: list[str] | None = None, tag: str | None = None):
    names = engines or list(ENGINES)

    async def one(name):
        try:
            return name, await asyncio.wait_for(ENGINES[name](ctx.net, q, limit), 25)
        except Exception:
            return name, []

    fused: dict[str, dict] = {}
    status = {}
    for fut in asyncio.as_completed([one(n) for n in names]):
        name, res = await fut
        if res is None:
            status[name] = "no key"
            continue
        res = [x for x in res if _relevant(x, q)]  # drops engines' "no real results" filler
        status[name] = len(res)
        for rank, item in enumerate(res):
            if not item.get("url", "").startswith("http"):
                continue
            k = _norm(item["url"])
            cur = fused.setdefault(k, {**item, "engines": [], "score": 0.0})
            if name not in cur["engines"]:
                cur["engines"].append(name)
                cur["score"] += 1.0 / (60 + rank)
            if len(item.get("snippet", "")) > len(cur.get("snippet", "")):
                cur["snippet"] = item["snippet"]
    ranked = sorted(fused.values(), key=lambda x: -x["score"])[:limit]
    yield {"type": "search.results", "query": q, "tag": tag, "engines": status, "results": ranked,
           "links": dork_links(q)}


@task("search.web")
async def search_web(params: dict, ctx: Ctx):
    async for ev in metasearch(params["query"], ctx, limit=params.get("limit", 30), engines=params.get("engines")):
        yield ev
    yield {"type": "done"}


def name_dorks(full_name: str, extra: str = "") -> list[tuple[str, str]]:
    n = f'"{full_name}"'
    e = f" {extra}" if extra else ""
    return [
        ("web", f"{n}{e}"),
        ("linkedin", f"{n} site:linkedin.com/in{e}"),
        ("instagram", f"{n} site:instagram.com{e}"),
        ("facebook", f"{n} site:facebook.com{e}"),
        ("x", f"{n} (site:x.com OR site:twitter.com){e}"),
        ("tiktok", f"{n} site:tiktok.com{e}"),
        ("github", f"{n} site:github.com{e}"),
        ("documents", f"{n} (filetype:pdf OR filetype:doc OR filetype:docx){e}"),
        ("news", f"{n} (haber OR news){e}"),
    ]


@task("name.lookup")
async def name_lookup(params: dict, ctx: Ctx):
    from ..variants import from_name
    full = params["name"].strip()
    yield {"type": "name.variants", "items": from_name(full, params.get("extras"))}

    async def run(tag, q):
        evs = []
        async for ev in metasearch(q, ctx, limit=15, tag=tag):
            evs.append(ev)
        return evs

    for fut in asyncio.as_completed([run(t, q) for t, q in name_dorks(full, params.get("context", ""))]):
        for ev in await fut:
            yield ev
    # ORCID (academic identities)
    parts = full.split()
    if len(parts) >= 2:
        r = await ctx.net.fetch(
            "GET",
            "https://pub.orcid.org/v3.0/expanded-search/?q="
            + quote_plus(f"given-names:{parts[0]} AND family-name:{parts[-1]}") + "&rows=10",
            headers={"accept": "application/json"})
        data = jparse(r) or {}
        rows = data.get("expanded-result") or []
        if rows:
            yield {"type": "name.orcid", "results": [
                {"orcid": x.get("orcid-id"), "name": f"{x.get('given-names', '')} {x.get('family-names', '')}".strip(),
                 "institutions": x.get("institution-name", [])[:3],
                 "url": f"https://orcid.org/{x.get('orcid-id')}"} for x in rows]}
    yield {"type": "done"}
