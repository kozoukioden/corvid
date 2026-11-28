"""Build CORVID's unified site database.

Merges the Sherlock, Maigret and WhatsMyName site lists (plus CORVID's own
extra sites) into a single normalized schema, deduplicated by profile URL.

    python tools/build_sites.py            # uses tools/upstream/*.json, downloads if missing
    python tools/build_sites.py --refresh  # re-download upstream lists

Upstream licenses: Sherlock (MIT), Maigret (MIT), WhatsMyName (CC BY-SA 4.0).
See core/corvid/data/ATTRIBUTION.md.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = ROOT / "tools" / "upstream"
OUT = ROOT / "core" / "corvid" / "data" / "sites.json"
EXTRA = ROOT / "core" / "corvid" / "data" / "sites_extra.json"

SOURCES = {
    "sherlock": "https://raw.githubusercontent.com/sherlock-project/sherlock/master/sherlock_project/resources/data.json",
    "maigret": "https://raw.githubusercontent.com/soxoj/maigret/main/maigret/resources/data.json",
    "wmn": "https://raw.githubusercontent.com/WebBreacher/WhatsMyName/main/wmn-data.json",
}

# Lower number wins when several sources describe the same profile URL.
PRIORITY = {"corvid": 0, "wmn": 1, "sherlock": 2, "maigret": 3}
NSFW_TAGS = {"porn", "erotic", "adult", "nsfw", "xxx", "sex"}
U = "{u}"


def fetch(refresh: bool) -> dict[str, object]:
    UPSTREAM.mkdir(parents=True, exist_ok=True)
    data = {}
    for name, url in SOURCES.items():
        path = UPSTREAM / f"{name}.json"
        if refresh or not path.exists():
            print(f"downloading {name} ...")
            with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 - fixed https URLs
                path.write_bytes(r.read())
        data[name] = json.loads(path.read_text(encoding="utf-8"))
    return data


def as_list(v) -> list:
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "site"


def url_key(url: str) -> str:
    """Normalize a profile URL template so duplicates across sources collide."""
    try:
        p = urlsplit(url.replace(U, "USERNAME"))
    except ValueError:
        return url.lower()
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = p.path.rstrip("/").lower()
    q = f"?{p.query.lower()}" if p.query else ""
    return f"{host}{path}{q}"


def site(name, src, url, **kw) -> dict:
    d = {
        "id": slug(name),
        "name": name,
        "url": url,
        "probe": kw.get("probe") or None,
        "method": (kw.get("method") or "GET").upper(),
        "body": kw.get("body"),
        "headers": kw.get("headers") or {},
        "main": kw.get("main"),
        "tags": sorted(set(t.lower() for t in kw.get("tags") or [])),
        "rank": kw.get("rank"),
        "check": kw["check"],
        "regex": kw.get("regex"),
        "known": [k for k in as_list(kw.get("known")) if k],
        "unknown": kw.get("unknown"),
        "protection": sorted(set(kw.get("protection") or [])),
        "nsfw": bool(kw.get("nsfw")),
        "disabled": bool(kw.get("disabled")),
        "engine": kw.get("engine"),
        "src": [src],
    }
    if d["probe"] == d["url"]:
        d["probe"] = None
    return {k: v for k, v in d.items() if v not in (None, [], {}, False) or k in ("check", "src")}


# ---------------------------------------------------------------- sherlock
def from_sherlock(data: dict) -> list[dict]:
    out = []
    for name, s in data.items():
        if name.startswith("$") or not isinstance(s, dict):
            continue
        et = s.get("errorType")
        et = et[0] if isinstance(et, list) else et
        if et == "status_code":
            check = {"type": "status"}
            if s.get("errorCode"):
                check["absent_code"] = as_list(s["errorCode"])
        elif et == "message":
            check = {"type": "message", "absent": as_list(s.get("errorMsg"))}
        elif et == "response_url":
            check = {"type": "redirect"}
        else:
            continue
        body = s.get("request_payload")
        if isinstance(body, (dict, list)):
            body = json.dumps(body).replace("{}", U)
        out.append(
            site(
                name, "sherlock", s["url"].replace("{}", U),
                probe=(s.get("urlProbe") or "").replace("{}", U),
                method=s.get("request_method"), body=body, headers=s.get("headers"),
                main=s.get("urlMain"), check=check, regex=s.get("regexCheck"),
                known=s.get("username_claimed"), nsfw=s.get("isNSFW"),
                tags=["nsfw"] if s.get("isNSFW") else [],
            )
        )
    return out


# ----------------------------------------------------------------- maigret
def from_maigret(data: dict) -> list[dict]:
    engines = data.get("engines", {})
    out = []
    for name, raw in data["sites"].items():
        s = dict(raw)
        if s.get("engine") in engines:
            base = dict(engines[s["engine"]].get("site", {}))
            base.update(s)
            s = base
        main = (s.get("urlMain") or "").rstrip("/")
        sub = s.get("urlSubpath", "")

        def fill(t: str | None) -> str | None:
            if not t:
                return None
            return t.replace("{urlMain}", main).replace("{urlSubpath}", sub).replace("{username}", U)

        url = fill(s.get("url"))
        if not url or U not in url:
            continue
        ct = s.get("checkType")
        pres, absn = as_list(s.get("presenseStrs")), as_list(s.get("absenceStrs"))
        if not ct:
            ct = "message" if (pres or absn) else "status_code"
        if ct == "message":
            check = {"type": "message", "found": pres, "absent": absn}
        elif ct == "status_code":
            check = {"type": "status"}
        elif ct == "response_url":
            check = {"type": "redirect"}
        else:
            continue
        if s.get("errors"):
            check["errors"] = s["errors"]
        if s.get("ignore403"):
            check["ignore403"] = True
        tags = as_list(s.get("tags"))
        method = "HEAD" if s.get("requestHeadOnly") else s.get("requestMethod")
        body = s.get("requestPayload")
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.replace("{username}", U)
        out.append(
            site(
                name, "maigret", url, probe=fill(s.get("urlProbe")), method=method, body=body,
                headers=s.get("headers"), main=s.get("urlMain"), tags=tags,
                rank=s.get("alexaRank"), check=check, regex=s.get("regexCheck"),
                known=s.get("usernameClaimed"), unknown=s.get("usernameUnclaimed"),
                protection=s.get("protection"), disabled=s.get("disabled"),
                nsfw=bool(NSFW_TAGS & {t.lower() for t in tags}), engine=raw.get("engine"),
            )
        )
    return out


# --------------------------------------------------------------------- wmn
def from_wmn(data: dict) -> list[dict]:
    out = []
    for s in data["sites"]:
        check = {
            "type": "message",
            "strict": True,  # WMN semantics: both code AND string must match
            "found": as_list(s.get("e_string")),
            "found_code": [s["e_code"]] if s.get("e_code") else [],
            "absent": as_list(s.get("m_string")),
            "absent_code": [s["m_code"]] if s.get("m_code") else [],
        }
        pretty = (s.get("uri_pretty") or s["uri_check"]).replace("{account}", U)
        probe = s["uri_check"].replace("{account}", U)
        body = s.get("post_body")
        cat = (s.get("cat") or "").lower()
        nsfw = "nsfw" in cat
        out.append(
            site(
                s["name"], "wmn", pretty, probe=probe, method="POST" if body else "GET",
                body=body.replace("{account}", U) if body else None, headers=s.get("headers"),
                tags=["nsfw"] if nsfw else [cat], check=check, known=s.get("known"),
                protection=s.get("protection"), nsfw=nsfw,
            )
        )
    return out


def from_extra() -> list[dict]:
    if not EXTRA.exists():
        return []
    out = []
    for s in json.loads(EXTRA.read_text(encoding="utf-8")):
        s = dict(s)
        s.setdefault("id", slug(s["name"]))
        s["src"] = ["corvid"]
        out.append(s)
    return out


def merge(all_sites: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for s in all_sites:
        groups.setdefault(url_key(s["url"]), []).append(s)
    merged = []
    for items in groups.values():
        items.sort(key=lambda s: (bool(s.get("disabled")), PRIORITY[s["src"][0]]))
        primary = dict(items[0])
        srcs, alts = [], []
        for it in items:
            for x in it["src"]:
                if x not in srcs:
                    srcs.append(x)
        for it in items[1:]:
            if it.get("disabled"):
                continue
            alt = {k: it[k] for k in ("probe", "method", "body", "headers", "check") if k in it}
            alt["src"] = it["src"][0]
            if alt not in alts:
                alts.append(alt)
        primary["src"] = srcs
        if alts:
            primary["alts"] = alts[:2]
        # enrich from siblings
        for it in items[1:]:
            for k in ("rank", "regex", "main"):
                if not primary.get(k) and it.get(k):
                    primary[k] = it[k]
            primary["tags"] = sorted(set(primary.get("tags", [])) | set(it.get("tags", [])))
            known = primary.get("known", []) + [k for k in it.get("known", []) if k not in primary.get("known", [])]
            if known:
                primary["known"] = known[:4]
            if not primary.get("unknown") and it.get("unknown"):
                primary["unknown"] = it["unknown"]
            primary["nsfw"] = primary.get("nsfw", False) or it.get("nsfw", False)
            prot = set(primary.get("protection", [])) | set(it.get("protection", []))
            if prot:
                primary["protection"] = sorted(prot)
        if not primary.get("nsfw"):
            primary.pop("nsfw", None)
        primary["tags"] = [t for t in primary.get("tags", []) if t]
        if not primary["tags"]:
            primary.pop("tags")
        merged.append(primary)

    # unique ids
    seen: dict[str, int] = {}
    for s in merged:
        base = s["id"]
        if base in seen:
            seen[base] += 1
            s["id"] = f"{base}-{seen[base]}"
        else:
            seen[base] = 0
    merged.sort(key=lambda s: (s.get("rank") or 10**9, s["name"].lower()))
    return merged


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    raw = fetch(args.refresh)
    parts = {
        "corvid": from_extra(),
        "wmn": from_wmn(raw["wmn"]),
        "sherlock": from_sherlock(raw["sherlock"]),
        "maigret": from_maigret(raw["maigret"]),
    }
    for k, v in parts.items():
        print(f"{k:9s} {len(v):6d}")
    merged = merge([s for v in parts.values() for s in v])
    active = sum(1 for s in merged if not s.get("disabled"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps({"version": 1, "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "count": len(merged), "active": active, "sites": merged},
                   ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"merged   {len(merged):6d}  (active {active}) -> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
