"""Infrastructure intel: domains and IP addresses (passive only)."""

from __future__ import annotations

import asyncio
import ipaddress

import dns.asyncresolver
import dns.reversename

from ..config import get_secret
from ..tasks import Ctx, task
from ..util import get_json


def _resolver():
    r = dns.asyncresolver.Resolver(configure=False)
    r.nameservers = ["1.1.1.1", "8.8.8.8"]
    r.lifetime = 5
    return r


async def dns_records(domain: str) -> dict:
    res = _resolver()
    out = {}

    async def q(rt):
        try:
            ans = await res.resolve(domain, rt)
            return rt, sorted(a.to_text().strip('"') for a in ans)
        except Exception:
            return rt, []

    for rt, vals in await asyncio.gather(*[q(t) for t in ("A", "AAAA", "MX", "NS", "TXT", "CNAME", "CAA")]):
        if vals:
            out[rt] = vals
    return out


async def rdap_domain(net, domain):
    data, _ = await get_json(net, f"https://rdap.org/domain/{domain}", retries=1)
    if not isinstance(data, dict):
        return None
    ev = {e.get("eventAction"): e.get("eventDate") for e in data.get("events", [])}
    ents = []
    for e in data.get("entities", []):
        name = None
        for item in (e.get("vcardArray") or [None, []])[1]:
            if item and item[0] == "fn":
                name = item[3]
        ents.append({"roles": e.get("roles"), "name": name})
    return {"registered": ev.get("registration"), "expires": ev.get("expiration"), "updated": ev.get("last changed"),
            "status": data.get("status"), "nameservers": [n.get("ldhName") for n in data.get("nameservers", [])],
            "entities": [x for x in ents if x["name"]][:6]}


async def subdomains(net, domain):
    data, _ = await get_json(net, f"https://crt.sh/?q=%25.{domain}&output=json", retries=1, timeout=40)
    if not isinstance(data, list):
        return []
    names = set()
    for row in data:
        for n in str(row.get("name_value", "")).split("\n"):
            n = n.strip().lstrip("*.").lower()
            if n.endswith(domain) and "@" not in n:
                names.add(n)
    return sorted(names)[:500]


async def wayback(net, domain):
    data, _ = await get_json(net, f"https://web.archive.org/cdx/search/cdx?url={domain}&output=json&fl=timestamp&limit=1", retries=1)
    last, _ = await get_json(net, f"https://web.archive.org/cdx/search/cdx?url={domain}&output=json&fl=timestamp&limit=-1", retries=1)
    first_ts = data[1][0] if isinstance(data, list) and len(data) > 1 else None
    last_ts = last[1][0] if isinstance(last, list) and len(last) > 1 else None
    return {"first": first_ts, "last": last_ts, "url": f"https://web.archive.org/web/*/{domain}"}


async def ip_info(net, ip):
    out = {"ip": ip}
    geo, _ = await get_json(net, f"https://ipwho.is/{ip}")
    if isinstance(geo, dict) and geo.get("success"):
        out.update(country=geo.get("country"), region=geo.get("region"), city=geo.get("city"),
                   lat=geo.get("latitude"), lon=geo.get("longitude"),
                   asn=(geo.get("connection") or {}).get("asn"), org=(geo.get("connection") or {}).get("org"),
                   isp=(geo.get("connection") or {}).get("isp"), timezone=(geo.get("timezone") or {}).get("id"))
    idb, _ = await get_json(net, f"https://internetdb.shodan.io/{ip}")
    if isinstance(idb, dict) and "ports" in idb:
        out.update(ports=idb.get("ports"), hostnames=idb.get("hostnames"), vulns=idb.get("vulns", [])[:30],
                   tags=idb.get("tags"), cpes=idb.get("cpes", [])[:20])
    key = get_secret("ipinfo")
    if key:
        ii, _ = await get_json(net, f"https://ipinfo.io/{ip}/json?token={key}")
        if isinstance(ii, dict):
            out["privacy"] = ii.get("privacy")
    try:
        ans = await _resolver().resolve(dns.reversename.from_address(ip), "PTR")
        out["ptr"] = [a.to_text().rstrip(".") for a in ans]
    except Exception:
        pass
    return out


@task("domain.lookup")
async def domain_lookup(params: dict, ctx: Ctx):
    d = params["domain"].strip().lower().removeprefix("http://").removeprefix("https://").split("/")[0]
    yield {"type": "domain.dns", "domain": d, "records": await dns_records(d)}
    rd, subs, wb = await asyncio.gather(rdap_domain(ctx.net, d), subdomains(ctx.net, d), wayback(ctx.net, d))
    yield {"type": "domain.rdap", "data": rd}
    yield {"type": "domain.subdomains", "items": subs}
    yield {"type": "domain.archive", **wb}
    ips = (await dns_records(d)).get("A", [])[:3]
    for ip in ips:
        yield {"type": "ip.info", **(await ip_info(ctx.net, ip))}
    yield {"type": "done"}


@task("ip.lookup")
async def ip_lookup(params: dict, ctx: Ctx):
    ip = params["ip"].strip()
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        yield {"type": "error", "message": "invalid IP address"}
        return
    if addr.is_private or addr.is_loopback:
        yield {"type": "ip.info", "ip": ip, "note": "private / reserved address"}
    else:
        yield {"type": "ip.info", **(await ip_info(ctx.net, ip))}
    yield {"type": "done"}
