"""Media forensics: what does a file reveal, and was it edited or generated?

* Metadata: full EXIF (camera, lens, timestamps, GPS + bearing, software),
  XMP edit history, PNG text chunks (Stable Diffusion / ComfyUI prompts),
  C2PA content-credentials presence.
* Integrity: hashes, JPEG quantisation-table quality estimate, embedded
  thumbnail vs. main image mismatch (classic sign of an edit), and Error Level
  Analysis rendered as an image.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import re

from ..store import image_bytes
from ..tasks import Ctx, task

AI_MARKERS = {
    "midjourney": "Midjourney", "dall-e": "DALL·E", "dall·e": "DALL·E", "openai": "OpenAI", "stable diffusion": "Stable Diffusion",
    "comfyui": "ComfyUI", "automatic1111": "AUTOMATIC1111", "novelai": "NovelAI", "firefly": "Adobe Firefly",
    "imagen": "Google Imagen", "gemini": "Google Gemini", "flux": "FLUX", "leonardo": "Leonardo.ai", "ideogram": "Ideogram",
    "sora": "OpenAI Sora", "trainedalgorithmicmedia": "IPTC: AI-generated", "compositewithtrainedalgorithmicmedia": "IPTC: AI-composited",
}
EDITORS = ("photoshop", "lightroom", "gimp", "snapseed", "picsart", "facetune", "canva", "pixelmator", "affinity",
           "paint.net", "capture one", "vsco", "meitu", "remini", "faceapp", "lensa", "airbrush")


def _ratio(v):
    try:
        return float(v.num) / float(v.den) if v.den else 0.0
    except AttributeError:
        return float(v)


def _dms(vals, ref) -> float | None:
    try:
        d, m, s = (_ratio(x) for x in vals.values)
    except Exception:
        return None
    dec = d + m / 60 + s / 3600
    return -dec if str(ref).strip().upper() in ("S", "W") else dec


def exif_info(data: bytes) -> dict:
    """Parsed EXIF summary + full tag dump."""
    import exifread
    try:
        tags = exifread.process_file(io.BytesIO(data), details=False)
    except Exception:
        tags = {}
    full = {}
    for k, v in tags.items():
        if k in ("JPEGThumbnail", "TIFFThumbnail") or k.startswith("MakerNote"):
            continue
        s = str(v)
        full[k] = s[:200]

    def g(*names):
        for n in names:
            if n in tags:
                return str(tags[n]).strip()
        return None
    out = {"make": g("Image Make"), "model": g("Image Model"), "lens": g("EXIF LensModel"),
           "software": g("Image Software"), "taken": g("EXIF DateTimeOriginal", "Image DateTime"),
           "offset": g("EXIF OffsetTimeOriginal", "EXIF OffsetTime"), "digitized": g("EXIF DateTimeDigitized"),
           "modified": g("Image DateTime"), "artist": g("Image Artist"), "copyright": g("Image Copyright"),
           "serial": g("EXIF BodySerialNumber", "MakerNote SerialNumber"), "orientation": g("Image Orientation"),
           "focal": g("EXIF FocalLength"), "iso": g("EXIF ISOSpeedRatings"), "exposure": g("EXIF ExposureTime"),
           "fnumber": g("EXIF FNumber"), "flash": g("EXIF Flash")}
    if "GPS GPSLatitude" in tags and "GPS GPSLongitude" in tags:
        lat = _dms(tags["GPS GPSLatitude"], tags.get("GPS GPSLatitudeRef", "N"))
        lon = _dms(tags["GPS GPSLongitude"], tags.get("GPS GPSLongitudeRef", "E"))
        if lat is not None and lon is not None and not (lat == 0 and lon == 0):
            gps = {"lat": round(lat, 7), "lon": round(lon, 7)}
            if "GPS GPSAltitude" in tags:
                try:
                    gps["alt"] = round(_ratio(tags["GPS GPSAltitude"].values[0]), 1)
                except Exception:
                    pass
            if "GPS GPSImgDirection" in tags:
                try:
                    gps["bearing"] = round(_ratio(tags["GPS GPSImgDirection"].values[0]), 1)
                except Exception:
                    pass
            if "GPS GPSHPositioningError" in tags:
                try:
                    gps["accuracy_m"] = round(_ratio(tags["GPS GPSHPositioningError"].values[0]), 1)
                except Exception:
                    pass
            ds, ts = g("GPS GPSDate"), tags.get("GPS GPSTimeStamp")
            if ds and ts is not None:
                try:
                    h, m, s = (int(_ratio(x)) for x in ts.values)
                    gps["utc"] = f"{ds.replace(':', '-')}T{h:02d}:{m:02d}:{s:02d}Z"
                except Exception:
                    pass
            out["gps"] = gps
    out = {k: v for k, v in out.items() if v}
    out["thumbnail"] = "JPEGThumbnail" in tags
    out["_thumb"] = tags.get("JPEGThumbnail")
    out["tags"] = full
    return out


def _xmp(data: bytes) -> dict:
    m = re.search(rb"<x:xmpmeta.*?</x:xmpmeta>", data, re.S)
    if not m:
        return {}
    x = m.group(0).decode("utf-8", "replace")
    out = {}
    for key in ("CreatorTool", "DigitalSourceType", "History", "DocumentID", "OriginalDocumentID", "CreateDate",
                "ModifyDate", "MetadataDate", "Credit", "Headline", "City", "Country", "State", "Location"):
        mm = re.search(rf'(?:\w+:)?{key}\s*=\s*"([^"]*)"|<(?:\w+:)?{key}>(.*?)</(?:\w+:)?{key}>', x, re.S)
        if mm:
            val = (mm.group(1) or mm.group(2) or "").strip()
            val = re.sub(r"<[^>]+>", " ", val)
            out[key] = re.sub(r"\s+", " ", val)[:300]
    actions = re.findall(r'stEvt:softwareAgent="([^"]+)"', x)
    if actions:
        out["edit_tools"] = sorted(set(actions))[:10]
    return out


def _png_text(im) -> dict:
    out = {}
    for k, v in (getattr(im, "text", None) or {}).items():
        out[k] = str(v)[:1500]
    return out


def jpeg_quality(im) -> int | None:
    """Estimate libjpeg quality from the luminance quantisation table."""
    q = getattr(im, "quantization", None)
    if not q or 0 not in q:
        return None
    std = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
           14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
           49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
    table = list(q[0])
    scale = sum(t * 100.0 / s for t, s in zip(sorted(table), sorted(std))) / 64
    quality = (200 - scale) / 2 if scale <= 100 else 5000 / scale
    return int(max(1, min(100, round(quality))))


def ela(data: bytes, quality: int = 90, max_side: int = 1100) -> str | None:
    from PIL import Image, ImageChops, ImageEnhance, ImageOps
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception:
        return None
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    re_im = Image.open(io.BytesIO(buf.getvalue()))
    diff = ImageChops.difference(im, re_im)
    extrema = diff.getextrema()
    mx = max(e[1] for e in extrema) or 1
    diff = ImageEnhance.Brightness(diff).enhance(255.0 / mx * 0.9)
    out = io.BytesIO()
    diff.save(out, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def analyse(data: bytes) -> dict:
    from PIL import Image

    from .. import vision as V
    res: dict = {"size": len(data), "md5": hashlib.md5(data).hexdigest(), "sha256": hashlib.sha256(data).hexdigest()}  # noqa: S324
    try:
        im = Image.open(io.BytesIO(data))
        res.update(format=im.format, width=im.width, height=im.height, mode=im.mode,
                   frames=getattr(im, "n_frames", 1))
    except Exception as e:
        res["error"] = f"not an image ({type(e).__name__})"
        return res
    ex = exif_info(data)
    thumb = ex.pop("_thumb", None)
    res["exif"] = ex
    res["xmp"] = _xmp(data)
    res["png_text"] = _png_text(im)
    res["c2pa"] = b"c2pa" in data or b"jumb" in data[:400_000]
    res["jpeg_quality"] = jpeg_quality(im) if im.format == "JPEG" else None
    h = V.hashes(data)
    if h:
        res["phash"], res["dhash"] = h["phash"], h["dhash"]
    findings = []
    blob = (str(ex.get("software", "")) + " " + str(res["xmp"]) + " " + str(res["png_text"])).lower()
    for k, name in AI_MARKERS.items():
        if k in blob:
            findings.append({"level": "high", "text": f"AI-generation marker found: {name}"})
            break
    if res["png_text"].get("parameters") or res["png_text"].get("prompt") or res["png_text"].get("workflow"):
        findings.append({"level": "high", "text": "Embedded generation prompt / workflow (Stable Diffusion / ComfyUI)"})
    for ed in EDITORS:
        if ed in blob:
            findings.append({"level": "medium", "text": f"Processed with editing software: {ed.title()}"})
            break
    if res["c2pa"]:
        findings.append({"level": "info", "text": "Content Credentials (C2PA) manifest present — verify at contentcredentials.org/verify"})
    if ex.get("gps"):
        g = ex["gps"]
        findings.append({"level": "high", "text": f"Exact GPS position embedded: {g['lat']}, {g['lon']}"})
    if ex.get("taken") and ex.get("modified") and ex["taken"] != ex["modified"]:
        findings.append({"level": "medium", "text": f"Modified ({ex['modified']}) after capture ({ex['taken']})"})
    if thumb and h:
        th = V.hashes(thumb)
        if th:
            d = V.hamming(th["phash"], h["phash"])
            res["thumb_distance"] = d
            if d > 16:
                findings.append({"level": "high", "text": f"Embedded EXIF thumbnail differs from the image (distance {d}) — likely edited or cropped"})
    if im.format == "JPEG" and not ex.get("make") and not ex.get("software"):
        findings.append({"level": "info", "text": "No camera metadata — stripped by a platform (social media re-upload) or exported"})
    if res["jpeg_quality"] and res["jpeg_quality"] < 80:
        findings.append({"level": "info", "text": f"Low JPEG quality (~{res['jpeg_quality']}) — re-compressed, typical of messaging apps"})
    try:
        fs = V.faces(data, max_side=1280)
        res["faces"] = [{"box": f["box"], "score": f["score"]} for f in fs]
    except Exception:
        res["faces"] = []
    res["findings"] = findings
    return res


@task("forensics.analyze")
async def forensics_analyze(params: dict, ctx: Ctx):
    try:
        data, src = await image_bytes(params, ctx.net)
    except (ValueError, OSError) as e:
        yield {"type": "error", "message": str(e)}
        return
    res = await asyncio.to_thread(analyse, data)
    yield {"type": "forensics.result", "source": src, **res}
    if "error" not in res:
        img = await asyncio.to_thread(ela, data)
        yield {"type": "forensics.ela", "image": img}
    yield {"type": "done"}
