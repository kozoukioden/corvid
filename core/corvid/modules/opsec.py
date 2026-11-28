"""OPSEC panel: what do the sites you investigate see about *you*?"""

from __future__ import annotations

from ..config import get_secret
from ..net import Net
from ..tasks import Ctx, task
from ..util import get_json


async def _ip(net: Net) -> dict:
    data, r = await get_json(net, "https://ipwho.is/", timeout=15)
    if not isinstance(data, dict) or not data.get("success"):
        return {"error": r.error or f"HTTP {r.status}"}
    c = data.get("connection") or {}
    return {"ip": data.get("ip"), "country": data.get("country"), "city": data.get("city"),
            "isp": c.get("isp"), "org": c.get("org"), "asn": c.get("asn")}


@task("opsec.status")
async def opsec_status(params: dict, ctx: Ctx):
    s = ctx.settings
    seen = await _ip(ctx.net)
    direct = None
    if s.proxy:
        n = Net(concurrency=2, per_host=2, timeout=12, proxy=None, doh=s.doh)
        try:
            direct = await _ip(n)
        finally:
            await n.close()
    tor, _ = await get_json(ctx.net, "https://check.torproject.org/api/ip", timeout=20)
    is_tor = bool(isinstance(tor, dict) and tor.get("IsTor"))
    checks = []
    if not s.proxy:
        checks.append({"level": "warn", "id": "no_proxy",
                       "text": "No proxy/VPN configured: target sites see your real IP and ISP."})
    elif direct and seen.get("ip") and direct.get("ip") == seen.get("ip"):
        checks.append({"level": "danger", "id": "proxy_leak", "text": "Proxy is configured but traffic exits from your real IP."})
    else:
        checks.append({"level": "ok", "id": "proxy", "text": "Traffic exits through your proxy."})
    checks.append({"level": "ok" if is_tor else "info", "id": "tor",
                   "text": "Connected through Tor." if is_tor else "Not using Tor (set proxy to socks5h://127.0.0.1:9050 to use it)."})
    checks.append({"level": "ok" if s.doh else "warn", "id": "doh",
                   "text": "DNS over HTTPS on — your ISP can't log lookups." if s.doh else "System DNS in use — your ISP can log every site you check."})
    checks.append({"level": "ok", "id": "fingerprint", "text": "Browser TLS fingerprints rotate (Chrome/Edge/Safari/Firefox)."})
    checks.append({"level": "ok", "id": "passive", "text": "Username checks are passive GETs: no login, no follow, no notification to the target."})
    checks.append({"level": "info", "id": "links",
                   "text": "Opening a profile in your browser is NOT anonymous: use a separate browser profile or a sock-puppet account."})
    if s.temp_upload:
        checks.append({"level": "warn", "id": "upload", "text": "Temporary image upload is enabled: dropped images go to a public host for 1 hour."})
    keys = [k for k in ("gemini", "groq", "cerebras", "openrouter", "mistral") if get_secret(k)]
    checks.append({"level": "info", "id": "ai",
                   "text": ("AI providers receive the text/images you analyse: " + ", ".join(keys)) if keys else
                   "No cloud AI configured: nothing leaves your PC for AI analysis."})
    score = 100 - sum({"danger": 45, "warn": 15}.get(c["level"], 0) for c in checks)
    yield {"type": "opsec.status", "seen_as": seen, "direct": direct, "tor": is_tor, "proxy": s.proxy, "doh": s.doh,
           "checks": checks, "score": max(0, score)}
    yield {"type": "done"}
