"""Site database: loading, scan profiles and response evaluation."""

from __future__ import annotations

import json
import re
import secrets
import string
from functools import lru_cache
from importlib import resources
from urllib.parse import quote

from .net import Resp

FOUND, NOT_FOUND, UNKNOWN, INVALID = "found", "not_found", "unknown", "invalid"
PROFILES = ("quick", "standard", "deep")


def _bundled() -> dict:
    with resources.files("corvid.data").joinpath("sites.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def valid_db(d) -> bool:
    return (isinstance(d, dict) and d.get("version") == 1 and isinstance(d.get("sites"), list) and len(d["sites"]) > 500
            and all(isinstance(x, dict) and x.get("id") and x.get("url") and isinstance(x.get("check"), dict)
                    for x in d["sites"][:200]))


@lru_cache(maxsize=1)
def load_db() -> dict:
    """Bundled DB, unless a newer validated copy was downloaded by `sites.update`."""
    from .config import DATA_DIR
    db = _bundled()
    p = DATA_DIR / "sites.json"
    try:
        upd = json.loads(p.read_text(encoding="utf-8"))
        if valid_db(upd) and str(upd.get("generated", "")) > str(db.get("generated", "")):
            upd["_source"] = "update"
            return upd
    except (OSError, ValueError):
        pass
    db["_source"] = "bundled"
    return db


def reload_db() -> None:
    load_db.cache_clear()


def all_sites() -> list[dict]:
    return load_db()["sites"]


def _popular(s: dict) -> bool:
    src = s.get("src", [])
    return any(x in src for x in ("wmn", "sherlock", "corvid")) or bool(s.get("rank") and s["rank"] <= 100_000)


def select(profile: str = "standard", *, nsfw: bool = False, tags: list[str] | None = None,
           ids: list[str] | None = None) -> list[dict]:
    out = []
    want = {t.lower() for t in tags or []}
    idset = set(ids or [])
    for s in all_sites():
        if s.get("disabled"):
            continue
        if idset:
            if s["id"] in idset:
                out.append(s)
            continue
        if s.get("nsfw") and not nsfw:
            continue
        if want and not (want & set(s.get("tags", []))):
            continue
        if profile == "quick" and not _popular(s):
            continue
        if profile == "standard" and not (_popular(s) or not s.get("engine") or (s.get("rank") or 10**9) <= 1_000_000):
            continue
        out.append(s)
    return out


def profile_counts() -> dict[str, int]:
    return {p: len(select(p)) for p in PROFILES} | {"total": load_db()["count"], "active": load_db()["active"]}


@lru_cache(maxsize=4096)
def _rx(pattern: str):
    try:
        return re.compile(pattern)
    except re.error:
        return None


def valid_for(site: dict, username: str) -> bool:
    p = site.get("regex")
    if not p:
        return True
    rx = _rx(p)
    return True if rx is None else bool(rx.search(username))


def fill(template: str, username: str, *, json_body: bool = False) -> str:
    if json_body:
        value = json.dumps(username)[1:-1]
    else:
        value = quote(username, safe="@._-+~")
    return template.replace("{u}", value)


def random_username() -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "zq" + "".join(secrets.choice(alphabet) for _ in range(12))


def evaluate(check: dict, r: Resp) -> tuple[str, str | None, float]:
    """Return (status, reason, confidence) for one response."""
    if r.error:
        e = r.error.lower()
        if "resolve" in e:
            return UNKNOWN, "dead domain (dns)", 0.0
        if "certificate" in e or "ssl" in e:
            return UNKNOWN, "tls error", 0.0
        if "timeout" in e or "timed out" in e:
            return UNKNOWN, "timeout", 0.0
        return UNKNOWN, "network error", 0.0
    body, s = r.text, r.status
    for marker, reason in (check.get("errors") or {}).items():
        if marker and marker in body:
            return UNKNOWN, str(reason), 0.0
    if r.blocked:
        return UNKNOWN, f"blocked: {r.blocked}", 0.0

    kind = check.get("type", "status")
    ok = 200 <= s < 300
    if kind == "status":
        if s in (check.get("absent_code") or []):
            return NOT_FOUND, None, 0.75
        if ok:
            return FOUND, None, 0.62
        if s in (404, 410) or (400 <= s < 500 and s not in (401, 403, 407, 429)):
            return NOT_FOUND, None, 0.75
        if s == 403 and check.get("ignore403"):
            return NOT_FOUND, None, 0.6
        return UNKNOWN, f"http {s}", 0.0

    if kind == "redirect":
        if 300 <= s < 400:
            return NOT_FOUND, None, 0.7
        if ok:
            return FOUND, None, 0.62
        if s in (404, 410):
            return NOT_FOUND, None, 0.75
        return UNKNOWN, f"http {s}", 0.0

    found = [x for x in check.get("found") or [] if x]
    absent = [x for x in check.get("absent") or [] if x]
    fc, ac = check.get("found_code") or [], check.get("absent_code") or []
    f_hit = any(x in body for x in found) if found else False
    a_hit = any(x in body for x in absent) if absent else False

    if check.get("strict"):  # WhatsMyName semantics
        if found and f_hit and (not fc or s in fc) and not a_hit:
            return FOUND, None, 0.9
        if a_hit and (not ac or s in ac):
            return NOT_FOUND, None, 0.9
        if ac and s in ac and fc and s not in fc:
            return NOT_FOUND, None, 0.75
        if s in (404, 410):
            return NOT_FOUND, None, 0.7
        return UNKNOWN, f"unexpected response (http {s})", 0.0

    if a_hit:
        return NOT_FOUND, None, 0.85
    if s in (404, 410):
        return NOT_FOUND, None, 0.8
    if found:
        if f_hit and (ok or (s == 403 and check.get("ignore403"))):
            return FOUND, None, 0.85
        if ok:
            return NOT_FOUND, None, 0.6
        return UNKNOWN, f"http {s}", 0.0
    if ok:
        return FOUND, None, 0.7
    if 400 <= s < 500 and s not in (401, 403, 429):
        return NOT_FOUND, None, 0.7
    return UNKNOWN, f"http {s}", 0.0
