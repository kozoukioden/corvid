"""Photo geolocation — from "somewhere in Turkey" to a pin on the map.

Pipeline (each stage streams candidates as soon as it has them):
  1. EXIF GPS (+ bearing, accuracy, capture time)            -> exact pin
  2. AI vision analyst (Gemini first): clues, visible text, landmarks,
     businesses, street names and ranked coordinate guesses
  3. OpenStreetMap refinement: landmarks and streets geocoded with Nominatim,
     business names located with Overpass around the guessed area -> exact POIs
  4. Mapillary street-level imagery around the best candidates (free key),
     ranked against the photo with ORB keypoint matching -> confirmed pin
  5. Chronolocation: sun azimuth / elevation for the capture time at each pin,
     so shadows in the photo can be checked
Every candidate carries Google Maps / Street View / Yandex / OSM / Apple links.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from .. import vision as V
from ..ai import AIUnavailable
from ..config import DATA_DIR, get_secret
from ..store import image_bytes
from ..tasks import Ctx, task
from ..util import jparse
from .forensics import exif_info

UA = {"user-agent": "CORVID-OSINT/0.1 (+https://github.com/kozoukioden/corvid)", "accept-language": "en"}
GEOCACHE = DATA_DIR / "cache" / "geocode.json"
_nominatim_lock = asyncio.Lock()
_last_nominatim = 0.0
_cache: dict | None = None


def map_links(lat: float, lon: float, zoom: int = 18) -> dict:
    return {
        "google": f"https://www.google.com/maps/search/?api=1&query={lat},{lon}",
        "streetview": f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={lat},{lon}",
        "satellite": f"https://www.google.com/maps/@{lat},{lon},{zoom}z/data=!3m1!1e3",
        "yandex": f"https://yandex.com/maps/?pt={lon},{lat}&z={zoom}&l=map",
        "yandex_panorama": f"https://yandex.com/maps/?panorama%5Bpoint%5D={lon}%2C{lat}&l=stv%2Csta",
        "osm": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map={zoom}/{lat}/{lon}",
        "apple": f"https://maps.apple.com/?ll={lat},{lon}&q=Pin",
        "bing": f"https://www.bing.com/maps?cp={lat}~{lon}&lvl={zoom}&style=h",
        "mapillary": f"https://www.mapillary.com/app/?lat={lat}&lng={lon}&z=17",
    }


# ── sun position (NOAA) ────────────────────────────────────────────
def sun_position(lat: float, lon: float, when: datetime) -> dict:
    when = when.astimezone(timezone.utc)
    jd = when.timestamp() / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    l0 = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360
    m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    mr = math.radians(m)
    c = (math.sin(mr) * (1.914602 - t * (0.004817 + 0.000014 * t)) + math.sin(2 * mr) * (0.019993 - 0.000101 * t)
         + math.sin(3 * mr) * 0.000289)
    true_long = l0 + c
    omega = 125.04 - 1934.136 * t
    app_long = true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))
    eps0 = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
    eps = eps0 + 0.00256 * math.cos(math.radians(omega))
    decl = math.degrees(math.asin(math.sin(math.radians(eps)) * math.sin(math.radians(app_long))))
    y = math.tan(math.radians(eps / 2)) ** 2
    l0r = math.radians(l0)
    eq_time = 4 * math.degrees(y * math.sin(2 * l0r) - 2 * e * math.sin(mr) + 4 * e * y * math.sin(mr) * math.cos(2 * l0r)
                               - 0.5 * y * y * math.sin(4 * l0r) - 1.25 * e * e * math.sin(2 * mr))
    minutes = when.hour * 60 + when.minute + when.second / 60
    tst = (minutes + eq_time + 4 * lon) % 1440
    ha = tst / 4 - 180 if tst / 4 >= 0 else tst / 4 + 180
    latr, declr, har = math.radians(lat), math.radians(decl), math.radians(ha)
    cos_zen = max(-1.0, min(1.0, math.sin(latr) * math.sin(declr) + math.cos(latr) * math.cos(declr) * math.cos(har)))
    zen = math.degrees(math.acos(cos_zen))
    elev = 90 - zen
    denom = math.cos(latr) * math.sin(math.radians(zen))
    if abs(denom) < 1e-9:
        az = 180.0
    else:
        caz = ((math.sin(latr) * math.cos(math.radians(zen))) - math.sin(declr)) / denom
        caz = max(-1.0, min(1.0, caz))
        az = math.degrees(math.acos(caz))
        az = (az + 180) % 360 if ha > 0 else (540 - az) % 360
    shadow = None
    if elev > 0.5:
        shadow = {"azimuth": round((az + 180) % 360, 1), "length_ratio": round(1 / math.tan(math.radians(elev)), 2)}
    return {"azimuth": round(az, 1), "elevation": round(elev, 1), "daylight": elev > -0.833, "shadow": shadow,
            "utc": when.strftime("%Y-%m-%dT%H:%M:%SZ")}


def capture_time(ex: dict) -> datetime | None:
    g = ex.get("gps") or {}
    if g.get("utc"):
        try:
            return datetime.strptime(g["utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    t = ex.get("taken")
    if not t:
        return None
    try:
        d = datetime.strptime(t[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    off = ex.get("offset")
    if off and re.match(r"^[+-]\d\d:\d\d$", off):
        sign = 1 if off[0] == "+" else -1
        d = d.replace(tzinfo=timezone(sign * timedelta(hours=int(off[1:3]), minutes=int(off[4:6]))))
        return d
    return None  # local time with unknown zone


# ── OpenStreetMap ──────────────────────────────────────────────────
def _load_cache() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(GEOCACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _save_cache():
    try:
        GEOCACHE.parent.mkdir(parents=True, exist_ok=True)
        GEOCACHE.write_text(json.dumps(_cache), encoding="utf-8")
    except OSError:
        pass


async def geocode(ctx: Ctx, query: str, limit: int = 3) -> list[dict]:
    """Nominatim search (cached, ≤1 request/second as its policy requires)."""
    global _last_nominatim
    query = re.sub(r"\s+", " ", query or "").strip(" ,")
    if len(query) < 2:
        return []
    cache = _load_cache()
    k = f"{limit}|{query.lower()}"
    if k in cache:
        return cache[k]
    async with _nominatim_lock:
        wait = 1.05 - (time.monotonic() - _last_nominatim)
        if wait > 0:
            await asyncio.sleep(wait)
        r = await ctx.net.fetch("GET", "https://nominatim.openstreetmap.org/search?" + urlencode(
            {"q": query, "format": "jsonv2", "limit": limit}), headers=UA, retries=1, timeout=20)
        _last_nominatim = time.monotonic()
    rows = jparse(r)
    if not isinstance(rows, list):
        return []
    out = []
    for x in rows:
        try:
            bb = [float(v) for v in x.get("boundingbox", [])]
            diag = 0.0
            if len(bb) == 4:
                diag = math.hypot((bb[1] - bb[0]) * 111, (bb[3] - bb[2]) * 111 * math.cos(math.radians(float(x["lat"]))))
            out.append({"lat": float(x["lat"]), "lon": float(x["lon"]), "name": x.get("display_name"),
                        "type": x.get("type"), "category": x.get("category"), "radius_km": round(max(0.05, diag / 2), 2)})
        except (KeyError, ValueError):
            continue
    cache[k] = out
    _save_cache()
    return out


async def overpass_names(ctx: Ctx, name: str, lat: float, lon: float, radius_m: int = 15000) -> list[dict]:
    esc = re.sub(r'([\\"])', r"\\\1", re.escape(name.strip()))
    ql = f'[out:json][timeout:25];nwr["name"~"{esc}",i](around:{radius_m},{lat},{lon});out center 15;'
    r = await ctx.net.fetch("POST", "https://overpass-api.de/api/interpreter", body=urlencode({"data": ql}),
                            headers={**UA, "content-type": "application/x-www-form-urlencoded"}, retries=1, timeout=40)
    data = jparse(r) or {}
    out = []
    for el in data.get("elements") or []:
        la = el.get("lat") or (el.get("center") or {}).get("lat")
        lo = el.get("lon") or (el.get("center") or {}).get("lon")
        if la is None or lo is None:
            continue
        tags = el.get("tags") or {}
        out.append({"lat": la, "lon": lo, "name": tags.get("name"), "kind": tags.get("amenity") or tags.get("shop")
                    or tags.get("tourism") or tags.get("building") or el.get("type")})
    return out


def _km(a, b) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


class Candidates:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, c: dict) -> dict | None:
        c["lat"], c["lon"] = round(float(c["lat"]), 6), round(float(c["lon"]), 6)
        if not (-90 <= c["lat"] <= 90 and -180 <= c["lon"] <= 180):
            return None
        for x in self.items:
            if _km(x, c) < 0.15:
                if c.get("confidence", 0) > x.get("confidence", 0):
                    x.update({k: v for k, v in c.items() if k not in ("id",)})
                x["sources"] = sorted(set(x.get("sources", [])) | {c["source"]})
                x["confidence"] = round(min(0.99, max(x["confidence"], c.get("confidence", 0)) + 0.05), 3)
                return x
        c["id"] = f"c{len(self.items) + 1}"
        c["sources"] = [c["source"]]
        c["links"] = map_links(c["lat"], c["lon"])
        self.items.append(c)
        return c


GEO_PROMPT = """You are an elite photo-geolocation analyst (GeoGuessr world-champion level) working an OSINT case.
Study every detail: script and language on signs, shop names, phone-number formats, licence plates, road markings,
bollards, utility poles, driving side, architecture, roof styles, vegetation, terrain, climate, sun angle, landmarks.
{hint}
Return ONLY JSON:
{{"clues":[{{"type":"text|sign|language|architecture|vegetation|road|vehicle|landmark|terrain|climate|other","detail":"..."}}],
 "visible_text":["exact text you can read"],
 "country":"...", "region":"... or null", "city":"... or null", "district":"... or null",
 "landmarks":[{{"name":"...","city":"..."}}],
 "businesses":["exact business names visible"],
 "streets":["street names visible"],
 "candidates":[{{"label":"place description","lat":0.0,"lon":0.0,"radius_km":0.5,"confidence":0.0,"reasoning":"..."}}],
 "camera_facing":"N|NE|E|SE|S|SW|W|NW or null"}}
Give up to 5 candidates, most likely first. If a landmark, sign or storefront identifies the exact spot, give that spot's
coordinates with a small radius. Confidence is 0..1 and must be honest."""


async def ai_clues(ctx: Ctx, data: bytes, hint: str) -> dict | None:
    try:
        r = await ctx.ai.complete(GEO_PROMPT.format(hint=f"Investigator hint: {hint}" if hint else ""),
                                  images=[data], tier="smart", json_mode=True, max_tokens=2500, temperature=0.1)
    except AIUnavailable as e:
        return {"error": str(e)}
    j = r.get("json") or {}
    j["provider"], j["model"] = r["provider"], r["model"]
    return j


async def mapillary_near(ctx: Ctx, lat: float, lon: float, d: float = 0.0025, limit: int = 12) -> list[dict]:
    key = get_secret("mapillary")
    if not key:
        return []
    bbox = f"{lon - d},{lat - d},{lon + d},{lat + d}"
    r = await ctx.net.fetch("GET", f"https://graph.mapillary.com/images?access_token={key}"
                            f"&fields=id,thumb_1024_url,computed_geometry,compass_angle,captured_at&bbox={bbox}&limit={limit}",
                            retries=1, timeout=30)
    data = jparse(r) or {}
    out = []
    for x in data.get("data") or []:
        geom = (x.get("computed_geometry") or {}).get("coordinates")
        if not geom or not x.get("thumb_1024_url"):
            continue
        out.append({"id": x["id"], "thumb": x["thumb_1024_url"], "lon": geom[0], "lat": geom[1],
                    "bearing": x.get("compass_angle"), "url": f"https://www.mapillary.com/app/?pKey={x['id']}"})
    return out


@task("geo.locate")
async def geo_locate(params: dict, ctx: Ctx):
    try:
        data, src = await image_bytes(params, ctx.net)
    except (ValueError, OSError) as e:
        yield {"type": "error", "message": str(e)}
        return
    cands = Candidates()
    hint = (params.get("hint") or "").strip()[:300]
    ex = await asyncio.to_thread(exif_info, data)
    ex.pop("_thumb", None)
    when = capture_time(ex)
    yield {"type": "geo.exif", "source": src, "camera": " ".join(x for x in (ex.get("make"), ex.get("model")) if x) or None,
           "taken": ex.get("taken"), "offset": ex.get("offset"), "software": ex.get("software"), "gps": ex.get("gps")}

    def emit(c):
        if c and when:
            c["sun"] = sun_position(c["lat"], c["lon"], when)
        return {"type": "geo.candidate", **c} if c else None

    if ex.get("gps"):
        g = ex["gps"]
        c = cands.add({"lat": g["lat"], "lon": g["lon"], "label": "Embedded GPS (EXIF)", "source": "exif",
                       "confidence": 0.99, "radius_km": max(0.01, (g.get("accuracy_m") or 15) / 1000),
                       "bearing": g.get("bearing"), "reasoning": "The camera recorded this position when the photo was taken."})
        yield emit(c)
        if not params.get("deep"):
            yield {"type": "geo.done", "best": cands.items[0], "count": len(cands.items)}
            yield {"type": "done"}
            return

    clues = None
    if params.get("use_ai", True):
        yield {"type": "geo.stage", "stage": "ai"}
        clues = await ai_clues(ctx, data, hint)
        yield {"type": "geo.clues", **(clues or {})}
    if clues and "error" not in clues:
        country = clues.get("country") or ""
        city = clues.get("city") or clues.get("region") or ""
        for i, c in enumerate(clues.get("candidates") or []):
            try:
                cc = cands.add({"lat": c["lat"], "lon": c["lon"], "label": c.get("label") or "AI estimate", "source": "ai",
                                "confidence": round(float(c.get("confidence") or 0.3) * 0.8, 3),
                                "radius_km": float(c.get("radius_km") or 5), "reasoning": c.get("reasoning")})
            except (KeyError, TypeError, ValueError):
                continue
            yield emit(cc)
        yield {"type": "geo.stage", "stage": "osm"}
        area = None
        if city or country:
            g = await geocode(ctx, ", ".join(x for x in (clues.get("district"), city, country) if x), 1)
            if g:
                area = g[0]
                cc = cands.add({**{k: area[k] for k in ("lat", "lon")}, "label": area["name"], "source": "area",
                                "confidence": 0.25, "radius_km": area["radius_km"],
                                "reasoning": "Centre of the area the visual clues point to."})
                yield emit(cc)
        for lm in (clues.get("landmarks") or [])[:4]:
            name = lm.get("name") if isinstance(lm, dict) else str(lm)
            lcity = (lm.get("city") if isinstance(lm, dict) else None) or city
            for g in (await geocode(ctx, ", ".join(x for x in (name, lcity, country) if x), 2))[:1]:
                cc = cands.add({"lat": g["lat"], "lon": g["lon"], "label": f"Landmark: {name}", "source": "landmark",
                                "confidence": 0.8, "radius_km": min(g["radius_km"], 0.4),
                                "reasoning": f"Identified landmark “{name}” geocoded on OpenStreetMap."})
                yield emit(cc)
        centre = area or (cands.items[0] if cands.items else None)
        if centre:
            for biz in (clues.get("businesses") or [])[:4]:
                if not isinstance(biz, str) or len(biz) < 3:
                    continue
                hits = await overpass_names(ctx, biz, centre["lat"], centre["lon"],
                                            int(min(30000, max(3000, (centre.get("radius_km") or 10) * 1000))))
                for h in hits[:3]:
                    cc = cands.add({"lat": h["lat"], "lon": h["lon"], "label": f"{h.get('name') or biz} ({h.get('kind') or 'place'})",
                                    "source": "business", "confidence": 0.78 if len(hits) <= 2 else 0.55, "radius_km": 0.08,
                                    "reasoning": f"Storefront “{biz}” in the photo matches this OpenStreetMap object."})
                    yield emit(cc)
        for st in (clues.get("streets") or [])[:3]:
            if not isinstance(st, str) or len(st) < 3:
                continue
            for g in (await geocode(ctx, ", ".join(x for x in (st, city, country) if x), 1)):
                cc = cands.add({"lat": g["lat"], "lon": g["lon"], "label": f"Street: {st}", "source": "street",
                                "confidence": 0.6, "radius_km": min(g["radius_km"], 1.0),
                                "reasoning": f"Street sign “{st}” geocoded."})
                yield emit(cc)

    # street-level confirmation
    if get_secret("mapillary") and cands.items:
        yield {"type": "geo.stage", "stage": "mapillary"}
        best_imgs = []
        for c in sorted(cands.items, key=lambda x: -x["confidence"])[:2]:
            if c.get("radius_km", 5) > 3:
                continue
            for im in await mapillary_near(ctx, c["lat"], c["lon"]):
                r = await ctx.net.fetch("GET", im["thumb"], retries=0, timeout=20, keep_bytes=True)
                if r.status == 200 and r.content:
                    im["match"] = await asyncio.to_thread(V.orb_score, data, r.content)
                    best_imgs.append(im)
        best_imgs.sort(key=lambda x: -x.get("match", 0))
        yield {"type": "geo.mapillary", "images": best_imgs[:12]}
        if best_imgs and best_imgs[0].get("match", 0) >= 0.25:
            b = best_imgs[0]
            cc = cands.add({"lat": b["lat"], "lon": b["lon"], "label": "Street-level image match (Mapillary)",
                            "source": "mapillary", "confidence": round(min(0.95, 0.6 + b["match"]), 3), "radius_km": 0.03,
                            "bearing": b.get("bearing"), "reasoning": f"Keypoint match {b['match']:.2f} with Mapillary image {b['id']}."})
            yield emit(cc)
    best = max(cands.items, key=lambda x: x["confidence"]) if cands.items else None
    yield {"type": "geo.done", "best": best, "count": len(cands.items), "time_known": bool(when)}
    yield {"type": "done"}


@task("geo.sun")
async def geo_sun(params: dict, ctx: Ctx):
    try:
        when = datetime.fromisoformat(params["datetime"].replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        res = sun_position(float(params["lat"]), float(params["lon"]), when)
    except (KeyError, ValueError) as e:
        yield {"type": "error", "message": f"bad input: {e}"}
        return
    yield {"type": "geo.sun", **res}
    yield {"type": "done"}


@task("geo.geocode")
async def geo_geocode(params: dict, ctx: Ctx):
    yield {"type": "geo.geocode", "query": params["query"], "results": await geocode(ctx, params["query"], 5)}
    yield {"type": "done"}


@task("geo.aggregate")
async def geo_aggregate(params: dict, ctx: Ctx):
    """Turn every location string / IP / phone region found in a case into map pins."""
    pins: list[dict] = []
    for p in params.get("points") or []:
        try:
            pins.append({"lat": float(p["lat"]), "lon": float(p["lon"]), "label": p.get("label"), "source": p.get("source"),
                         "weight": p.get("weight", 1), "links": map_links(float(p["lat"]), float(p["lon"]), 14)})
        except (KeyError, TypeError, ValueError):
            continue
    seen: dict[str, dict] = {}
    for pl in params.get("places") or []:
        text = (pl.get("text") if isinstance(pl, dict) else str(pl)).strip()
        if not text or len(text) > 120 or text.lower() in seen:
            if text.lower() in seen:
                seen[text.lower()]["weight"] += 1
                seen[text.lower()]["sources"].append(pl.get("source") if isinstance(pl, dict) else None)
            continue
        g = await geocode(ctx, text, 1)
        if g:
            pin = {"lat": g[0]["lat"], "lon": g[0]["lon"], "label": text, "resolved": g[0]["name"], "weight": 1,
                   "radius_km": g[0]["radius_km"], "sources": [pl.get("source") if isinstance(pl, dict) else None],
                   "links": map_links(g[0]["lat"], g[0]["lon"], 13)}
            seen[text.lower()] = pin
            pins.append(pin)
            yield {"type": "geo.pin", **pin}
    yield {"type": "geo.pins", "pins": pins}
    yield {"type": "done"}

