"""Reverse image search.

1. Local, instant: every profile photo CORVID has ever seen is indexed (pHash +
   face embedding). A dropped image is matched against that index first — the
   same face across accounts shows up in milliseconds, offline.
2. Web engines: Google Lens, Bing Visual Search, Yandex, TinEye, SauceNAO,
   IQDB by URL. A local file can get a temporary public URL (litterbox, expires
   after 1 hour) only when the user opts in; otherwise CORVID opens each
   engine's upload page and reveals the file for drag & drop.
3. SauceNAO API (free key) returns ranked matches directly.
4. AI vision (optional): describes the image, reads visible text and proposes
   search queries, which are run through the meta-search engine.
"""

from __future__ import annotations

import asyncio
from urllib.parse import quote

from .. import vision as V
from ..ai import AIUnavailable
from ..config import get_secret
from ..store import UPLOADS, image_bytes, q
from ..tasks import Ctx, task
from ..util import jparse


def engine_links(url: str | None) -> list[dict]:
    if url:
        u = quote(url, safe="")
        return [
            {"id": "google", "name": "Google Lens", "url": f"https://lens.google.com/uploadbyurl?url={u}"},
            {"id": "yandex", "name": "Yandex Images", "url": f"https://yandex.com/images/search?rpt=imageview&url={u}"},
            {"id": "bing", "name": "Bing Visual Search",
             "url": f"https://www.bing.com/images/search?view=detailv2&iss=sbi&form=SBIVSP&sbisrc=UrlPaste&q=imgurl:{u}"},
            {"id": "tineye", "name": "TinEye", "url": f"https://tineye.com/search?url={u}"},
            {"id": "saucenao", "name": "SauceNAO", "url": f"https://saucenao.com/search.php?url={u}"},
            {"id": "iqdb", "name": "IQDB", "url": f"https://iqdb.org/?url={u}"},
            {"id": "pimeyes", "name": "PimEyes (faces, upload)", "url": "https://pimeyes.com/en", "upload": True},
            {"id": "facecheck", "name": "FaceCheck.ID (faces, upload)", "url": "https://facecheck.id/", "upload": True},
        ]
    return [
        {"id": "google", "name": "Google Lens", "url": "https://lens.google.com/", "upload": True},
        {"id": "yandex", "name": "Yandex Images", "url": "https://yandex.com/images/", "upload": True},
        {"id": "bing", "name": "Bing Visual Search", "url": "https://www.bing.com/visualsearch", "upload": True},
        {"id": "tineye", "name": "TinEye", "url": "https://tineye.com/", "upload": True},
        {"id": "pimeyes", "name": "PimEyes (faces)", "url": "https://pimeyes.com/en", "upload": True},
        {"id": "facecheck", "name": "FaceCheck.ID (faces)", "url": "https://facecheck.id/", "upload": True},
        {"id": "saucenao", "name": "SauceNAO", "url": "https://saucenao.com/", "upload": True},
    ]


def temp_upload(data: bytes, name: str, proxy: str | None) -> str | None:
    """Send the image to litterbox.catbox.moe (auto-deleted after 1 hour). Opt-in only."""
    from curl_cffi import CurlMime
    from curl_cffi import requests as creq
    mp = CurlMime()
    mp.addpart(name="reqtype", data=b"fileupload")
    mp.addpart(name="time", data=b"1h")
    mp.addpart(name="fileToUpload", filename=name or "image.jpg", content_type="application/octet-stream", data=data)
    try:
        r = creq.post("https://litterbox.catbox.moe/resources/internals/api.php", multipart=mp, impersonate="chrome",
                      timeout=60, proxy=proxy)
    finally:
        mp.close()
    t = (r.text or "").strip()
    return t if r.status_code == 200 and t.startswith("https://") else None


async def saucenao(ctx: Ctx, url: str | None) -> list[dict] | None:
    key = get_secret("saucenao")
    if not key or not url:
        return None
    r = await ctx.net.fetch("GET", f"https://saucenao.com/search.php?output_type=2&numres=10&db=999&api_key={key}&url={quote(url, safe='')}",
                            retries=1, timeout=30)
    data = jparse(r) or {}
    out = []
    for x in data.get("results") or []:
        h, d = x.get("header", {}), x.get("data", {})
        try:
            sim = float(h.get("similarity", 0))
        except ValueError:
            sim = 0
        if sim < 55:
            continue
        out.append({"similarity": sim, "thumb": h.get("thumbnail"), "index": h.get("index_name"),
                    "title": d.get("title") or d.get("source") or d.get("member_name"), "urls": d.get("ext_urls") or []})
    return out


def local_matches(data: bytes, rows: list[dict]) -> tuple[list[dict], int]:
    h = V.hashes(data)
    try:
        fs = V.faces(data, max_side=1024)
    except Exception:
        fs = []
    out = []
    for r in rows:
        best = None
        if h and r.get("phash"):
            d = V.hamming(h["phash"], r["phash"])
            if d <= 10:
                best = {"kind": "same image", "score": round(1 - d / 64, 3), "detail": f"pHash distance {d}"}
        emb = V.blob_to_emb(r.get("face"))
        if emb is not None and fs:
            s = max(V.face_sim(f["emb"], emb) for f in fs)
            if s >= V.FACE_SAME and (not best or s > best["score"]):
                best = {"kind": "same face" if s >= V.FACE_STRONG else "similar face", "score": round(s, 3),
                        "detail": f"face similarity {s:.2f}"}
        if best:
            out.append({**best, "url": r["url"], "account_url": r.get("account_url"), "site": r.get("site"),
                        "label": r.get("label")})
    out.sort(key=lambda x: -x["score"])
    return out[:60], len(fs)


@task("image.search")
async def image_search(params: dict, ctx: Ctx):
    try:
        data, src = await image_bytes(params, ctx.net)
    except (ValueError, OSError) as e:
        yield {"type": "error", "message": str(e)}
        return
    public_url = params.get("url") if (params.get("url") or "").startswith("http") else None
    info = await asyncio.to_thread(V.hashes, data)
    yield {"type": "image.info", "source": src, "size": len(data), **(info or {}),
           "path": str(UPLOADS / params["file_id"]) if params.get("file_id") else None}

    rows = await q("SELECT url, account_url, site, label, phash, face FROM images")
    matches, nfaces = await asyncio.to_thread(local_matches, data, rows)
    yield {"type": "image.local", "indexed": len(rows), "faces": nfaces, "matches": matches}

    if not public_url and params.get("publish") and params.get("file_id"):
        try:
            public_url = await asyncio.to_thread(temp_upload, data, src, ctx.settings.proxy)
        except Exception:
            public_url = None
        yield {"type": "image.published", "url": public_url, "expires": "1h"}
    yield {"type": "image.engines", "url": public_url, "engines": engine_links(public_url)}

    sn = await saucenao(ctx, public_url)
    if sn is not None:
        yield {"type": "image.saucenao", "results": sn}

    if params.get("use_ai", True) and ctx.ai.configured():
        prompt = ("Describe this image for an OSINT investigator. Return JSON: {\"description\": str, "
                  "\"visible_text\": [str], \"entities\": [str] (people, brands, landmarks, logos, events), "
                  "\"search_queries\": [up to 3 short web queries that would find where this image appears or who/what it shows]}")
        try:
            r = await ctx.ai.complete(prompt, images=[data], tier="bulk", json_mode=True, max_tokens=700)
            j = r.get("json") or {}
            yield {"type": "image.ai", "provider": r["provider"], "model": r["model"], **j}
            qs = [x for x in (j.get("search_queries") or []) if isinstance(x, str)][:2]
            if qs and params.get("web", True):
                from .search import metasearch
                for query in qs:
                    async for ev in metasearch(query, ctx, limit=12, tag="image"):
                        yield ev
        except AIUnavailable as e:
            yield {"type": "image.ai", "error": str(e)}
    yield {"type": "done"}


@task("image.compare")
async def image_compare(params: dict, ctx: Ctx):
    """Are these two photos the same person / the same picture?"""
    try:
        a, _ = await image_bytes(params["a"], ctx.net)
        b, _ = await image_bytes(params["b"], ctx.net)
    except (ValueError, OSError, KeyError) as e:
        yield {"type": "error", "message": str(e)}
        return

    def run():
        ha, hb = V.hashes(a), V.hashes(b)
        fa, fb = V.faces(a), V.faces(b)
        best = None
        for x in fa:
            for y in fb:
                s = V.face_sim(x["emb"], y["emb"])
                best = s if best is None else max(best, s)
        return {"hash_distance": V.hamming(ha["phash"], hb["phash"]) if ha and hb else None,
                "faces_a": len(fa), "faces_b": len(fb), "face_similarity": None if best is None else round(best, 3),
                "verdict": ("same person" if best is not None and best >= V.FACE_STRONG else
                            "possibly same person" if best is not None and best >= V.FACE_SAME else
                            "different people" if best is not None else "no faces to compare"),
                "scene_match": V.orb_score(a, b)}
    yield {"type": "image.compare", **(await asyncio.to_thread(run))}
    yield {"type": "done"}
