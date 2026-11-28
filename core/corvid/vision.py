"""Local computer vision, sized for low-end laptops (CPU only, ~40 MB of models).

* Faces: OpenCV YuNet detector + SFace recogniser (opencv_zoo, Apache-2.0),
  downloaded once on first use. SFace embeddings are compared with cosine
  similarity; OpenCV's published same-identity threshold is 0.363.
* Perceptual hashes (pHash/dHash) catch re-used profile photos even after
  resizing / recompression.
* ORB keypoint matching scores how well a street-level photo matches a
  candidate image (used to rank Mapillary imagery during geolocation).
"""

from __future__ import annotations

import asyncio
import io
import threading

import numpy as np

from .store import MODELS

YUNET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
SFACE_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"
FACE_SAME = 0.363     # OpenCV SFace cosine threshold (same identity)
FACE_STRONG = 0.45

_lock = threading.Lock()
_models: dict = {}


def _download(url: str, dest, proxy: str | None = None) -> None:
    from curl_cffi import requests as creq
    r = creq.get(url, impersonate="chrome", timeout=180, proxy=proxy, allow_redirects=True)
    if r.status_code != 200 or len(r.content) < 50_000:
        raise RuntimeError(f"model download failed ({r.status_code}) {url}")
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(r.content)
    tmp.replace(dest)


def ensure_models(proxy: str | None = None) -> tuple:
    import cv2
    with _lock:
        if "rec" in _models:
            return _models["det"], _models["rec"]
        MODELS.mkdir(parents=True, exist_ok=True)
        y = MODELS / "face_detection_yunet_2023mar.onnx"
        s = MODELS / "face_recognition_sface_2021dec.onnx"
        if not y.exists():
            _download(YUNET_URL, y, proxy)
        if not s.exists():
            _download(SFACE_URL, s, proxy)
        det = cv2.FaceDetectorYN.create(str(y), "", (320, 320), 0.8, 0.3, 50)
        rec = cv2.FaceRecognizerSF.create(str(s), "")
        _models["det"], _models["rec"] = det, rec
        return det, rec


async def warm_models(proxy: str | None = None) -> bool:
    try:
        await asyncio.to_thread(ensure_models, proxy)
        return True
    except Exception:
        return False


def decode(data: bytes):
    import cv2
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        # GIF / unusual formats: go through Pillow
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data)).convert("RGB")
            img = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
        except Exception:
            return None
    return img


def faces(data: bytes, proxy: str | None = None, max_side: int = 960) -> list[dict]:
    """Detect faces and embed each one. Returns [{box, score, emb(np.float32[128])}] largest first."""
    import cv2
    img = decode(data)
    if img is None:
        return []
    det, rec = ensure_models(proxy)
    h, w = img.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)))
        h, w = img.shape[:2]
    if min(h, w) < 40:
        return []
    with _lock:
        det.setInputSize((w, h))
        _, found = det.detect(img)
        out = []
        if found is None:
            return []
        for f in found:
            try:
                aligned = rec.alignCrop(img, f)
                emb = rec.feature(aligned).flatten().astype(np.float32)
            except cv2.error:
                continue
            x, y, bw, bh = (float(v) / scale for v in f[:4])
            out.append({"box": [round(x), round(y), round(bw), round(bh)], "score": round(float(f[-1]), 3), "emb": emb})
    out.sort(key=lambda d: -(d["box"][2] * d["box"][3]))
    return out


def face_sim(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if not na or not nb:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _bits_hex(bits) -> str:
    v = 0
    for b in bits:
        v = (v << 1) | int(bool(b))
    return f"{v:0{len(bits) // 4}x}"


def phash(gray: np.ndarray) -> str:
    """Perceptual hash (same algorithm as imagehash.phash, via OpenCV's DCT — no SciPy needed)."""
    import cv2
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    d = cv2.dct(small)[:8, :8]
    return _bits_hex((d > np.median(d)).flatten())


def dhash(gray: np.ndarray) -> str:
    import cv2
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA).astype(np.int16)
    return _bits_hex((small[:, 1:] > small[:, :-1]).flatten())


def hashes(data: bytes) -> dict | None:
    try:
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        im.seek(0)
        im = im.convert("RGB")
        gray = np.asarray(im.convert("L"))
        return {"phash": phash(gray), "dhash": dhash(gray), "w": im.width, "h": im.height,
                "placeholder": is_placeholder(im)}
    except Exception:
        return None


def hamming(a: str, b: str) -> int:
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except (TypeError, ValueError):
        return 64


def is_placeholder(im) -> bool:
    """Default avatars are tiny, flat or near-monochrome (silhouettes, initials, eggs)."""
    small = im.resize((32, 32)).convert("RGB")
    a = np.asarray(small, dtype=np.float32)
    if a.std() < 18:
        return True
    colors = len({tuple(int(c) // 32 for c in px) for row in np.asarray(small) for px in row})
    return colors <= 4 or im.width < 40


PLACEHOLDER_HINTS = ("default", "placeholder", "no-avatar", "noavatar", "blank", "anonymous", "avatar_default",
                     "defaultavatar", "default_profile", "silhouette", "/d/", "identicon", "mystery", "retro.png",
                     "gravatar.com/avatar/00000", "user-default", "guest")


def placeholder_url(url: str) -> bool:
    u = (url or "").lower()
    return any(h in u for h in PLACEHOLDER_HINTS)


def orb_score(a: bytes, b: bytes) -> float:
    """0..1 — share of good ORB matches (Lowe ratio test) between two images."""
    import cv2
    ia, ib = decode(a), decode(b)
    if ia is None or ib is None:
        return 0.0

    def prep(img):
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        h, w = g.shape
        s = 800 / max(h, w)
        return cv2.resize(g, (int(w * s), int(h * s))) if s < 1 else g
    orb = cv2.ORB_create(1500)
    ka, da = orb.detectAndCompute(prep(ia), None)
    kb, db = orb.detectAndCompute(prep(ib), None)
    if da is None or db is None or len(ka) < 20 or len(kb) < 20:
        return 0.0
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    good = 0
    for pair in bf.knnMatch(da, db, k=2):
        if len(pair) == 2 and pair[0].distance < 0.75 * pair[1].distance:
            good += 1
    return round(min(1.0, good / max(60.0, min(len(ka), len(kb)) * 0.25)), 3)


def emb_to_blob(e: np.ndarray | None) -> bytes | None:
    return None if e is None else e.astype(np.float32).tobytes()


def blob_to_emb(b: bytes | None) -> np.ndarray | None:
    return None if not b else np.frombuffer(b, dtype=np.float32)
