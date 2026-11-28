"""CORVID as an MCP server: let Claude, Cursor or any MCP client run OSINT tasks.

    corvid mcp            # stdio transport

Example client config (Claude Desktop / Claude Code):
    {"mcpServers": {"corvid": {"command": "corvid", "args": ["mcp"]}}}
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from .config import Settings
from .tasks import Ctx, collect, make_net

mcp = FastMCP("corvid", instructions=(
    "CORVID OSINT engine. Tools search 11,000+ sites for usernames, look up e-mails, phones, domains and IPs, "
    "check breach exposure (metadata only), geolocate photos, analyse images and resolve which accounts belong "
    "to the same person. Results come from public sources; verify before acting."))

_state: dict[str, Any] = {}


def _ctx() -> Ctx:
    if "ctx" not in _state:
        s = Settings.load()
        _state["ctx"] = Ctx(settings=s, net=make_net(s))
    c = _state["ctx"]
    c.cancel.clear()
    return c


def _strip(evs: list[dict], drop=("progress", "start", "phase", "done", "end")) -> list[dict]:
    return [e for e in evs if e.get("type") not in drop]


def _dump(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)[:180_000]


@mcp.tool()
async def username_search(username: str, depth: str = "quick") -> str:
    """Find accounts using this username. depth: quick (~1.1k sites), standard (~3.5k), deep (~11k)."""
    evs = await collect("username.scan", {"username": username, "profile": depth}, _ctx())
    hits = [{k: e.get(k) for k in ("name", "url", "confidence", "verified", "profile")} for e in evs if e["type"] == "result"]
    done = next((e for e in evs if e["type"] == "done"), {})
    return _dump({"hits": sorted(hits, key=lambda h: -h["confidence"]), "checked": done.get("done"),
                  "unresolved": done.get("unknown")})


@mcp.tool()
async def email_lookup(email: str) -> str:
    """Mail provider, deliverability, which services the address is registered on, Gravatar profile."""
    return _dump(_strip(await collect("email.lookup", {"email": email}, _ctx())))


@mcp.tool()
async def breach_check(query: str) -> str:
    """Breaches and infostealer infections for an e-mail, username or domain (metadata only, no passwords)."""
    return _dump(_strip(await collect("leaks.check", {"query": query}, _ctx())))


@mcp.tool()
async def phone_lookup(phone: str) -> str:
    """Country, carrier, line type, number formats and web mentions of a phone number."""
    return _dump(_strip(await collect("phone.lookup", {"phone": phone}, _ctx())))


@mcp.tool()
async def domain_lookup(domain: str) -> str:
    """DNS, RDAP registration, subdomains (certificate transparency), archive history and hosting of a domain."""
    return _dump(_strip(await collect("domain.lookup", {"domain": domain}, _ctx())))


@mcp.tool()
async def ip_lookup(ip: str) -> str:
    """Geolocation, ASN/ISP, open ports and known vulnerabilities of an IP address."""
    return _dump(_strip(await collect("ip.lookup", {"ip": ip}, _ctx())))


@mcp.tool()
async def name_search(full_name: str, context: str = "") -> str:
    """Web footprint of a full name across engines and social networks; context narrows it (city, employer)."""
    return _dump(_strip(await collect("name.lookup", {"name": full_name, "context": context}, _ctx())))


@mcp.tool()
async def web_search(query: str) -> str:
    """Meta-search several engines and fuse the rankings."""
    return _dump(_strip(await collect("search.web", {"query": query}, _ctx())))


@mcp.tool()
async def geolocate_photo(image_url: str, hint: str = "") -> str:
    """Estimate where a photo was taken: EXIF GPS, AI visual clues, OpenStreetMap refinement. Returns ranked pins."""
    evs = await collect("geo.locate", {"url": image_url, "hint": hint}, _ctx())
    return _dump(_strip(evs, drop=("progress", "done", "end", "geo.stage")))


@mcp.tool()
async def analyze_image(image_url: str) -> str:
    """Forensics on an image: metadata, GPS, editing / AI-generation traces, faces."""
    evs = await collect("forensics.analyze", {"url": image_url}, _ctx())
    return _dump([{k: v for k, v in e.items() if k != "image"} for e in _strip(evs)])


@mcp.tool()
async def resolve_identity(accounts_json: str, seed: str = "") -> str:
    """Group accounts into same-person / probable / namesake using faces, photos, links and profile data.
    accounts_json: JSON list of {name, url, confidence, profile:{name,bio,avatar,location,links,emails}}."""
    accounts = json.loads(accounts_json)
    evs = await collect("identity.resolve", {"accounts": accounts, "seed": seed}, _ctx())
    return _dump(_strip(evs, drop=("progress", "done", "end", "identity.progress", "identity.start")))


@mcp.tool()
async def investigate(request: str, depth: int = 1) -> str:
    """Autopilot: natural-language investigation request; runs modules, follows pivots, saves a case."""
    evs = await collect("autopilot.run", {"text": request, "depth": depth}, _ctx())
    keep = [e for e in evs if e["type"] in ("auto.plan", "auto.identity", "auto.done", "auto.pivot", "auto.leaks")]
    return _dump(keep)


def main() -> None:
    mcp.run()
