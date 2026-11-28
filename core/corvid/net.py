"""Polite, hard-to-block async HTTP client.

* Real browser TLS/HTTP2 fingerprints (curl_cffi impersonation), rotated on retry.
* A gate per registered domain (max in-flight + min spacing + adaptive penalty),
  so 1,700 Discourse forums are fast but *.fandom.com is never hammered.
* WAF / captcha / rate-limit detection: such answers become UNKNOWN and are
  retried with another fingerprint — never silently reported as "not found".
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field

import tldextract
from curl_cffi.requests import AsyncSession

FINGERPRINTS = ["chrome", "edge", "safari", "firefox"]
_tld = tldextract.TLDExtract(suffix_list_urls=())  # bundled snapshot, no network
MAX_BODY = 8_000_000  # breach APIs can return multi-MB JSON (e.g. 20k+ sources)
DEFAULT_DOH = "https://cloudflare-dns.com/dns-query"


@dataclass
class Resp:
    url: str
    status: int = 0
    final_url: str = ""
    text: str = ""
    headers: dict = field(default_factory=dict)
    ms: int = 0
    error: str | None = None
    fp: str = ""
    blocked: str | None = None  # WAF / captcha / rate-limit reason
    content: bytes = b""  # raw body (images, archives)

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status < 300


def domain_key(url: str) -> str:
    ext = _tld(url)
    top = getattr(ext, "top_domain_under_public_suffix", None) or getattr(ext, "registered_domain", "")
    return top or ext.domain or url


# NOTE: never match "challenge-platform" — Cloudflare injects that script into
# ordinary pages too (bot-management JSD), it is not a challenge by itself.
_WAF_BODY = (
    ("Just a moment...", "cloudflare"),
    ("cf_chl_opt", "cloudflare"),
    ("Attention Required! | Cloudflare", "cloudflare"),
    ("captcha-delivery.com", "datadome"),
    ("px-captcha", "perimeterx"),
    ("_Incapsula_Resource", "incapsula"),
    ("DDoS-Guard", "ddos-guard"),
    ("Making sure you&#39;re not a bot", "anubis"),
    ("aws-waf-token", "aws-waf"),
    ("Pardon Our Interruption", "distil"),
)


def detect_block(status: int, headers: dict, text: str) -> str | None:
    h = {k.lower(): str(v).lower() for k, v in headers.items()}
    if status == 429:
        return "rate-limited"
    if h.get("cf-mitigated") == "challenge":
        return "cloudflare"
    if status >= 400 or status == 202:
        head = text[:30_000]
        for marker, name in _WAF_BODY:
            if marker in head:
                return name
        if status in (403, 503) and ("captcha" in head.lower() or "x-datadome" in h):
            return "captcha"
    elif len(text) < 15_000 and ("cf_chl_opt" in text or "<title>Just a moment...</title>" in text):
        return "cloudflare"
    return None


class _Gate:
    __slots__ = ("sem", "next_at", "penalty")

    def __init__(self, per_host: int):
        self.sem = asyncio.Semaphore(per_host)
        self.next_at = 0.0
        self.penalty = 0.0


class Net:
    def __init__(self, concurrency: int = 48, per_host: int = 2, timeout: float = 12.0,
                 proxy: str | None = None, min_gap: float = 0.15,
                 doh: str | None = DEFAULT_DOH):
        # DNS-over-HTTPS: home routers choke on hundreds of parallel lookups
        # (measured: 60% "Resolving timed out" with the system resolver, ~2% with DoH).
        self.doh = doh or None
        self.sem = asyncio.Semaphore(concurrency)
        self.per_host = per_host
        self.timeout = timeout
        self.proxy = proxy
        self.min_gap = min_gap
        self._gates: dict[str, _Gate] = {}
        self._sessions: dict[str, AsyncSession] = {}
        self._concurrency = concurrency
        self.stats = {"requests": 0, "errors": 0, "blocked": 0}

    def _session(self, fp: str) -> AsyncSession:
        s = self._sessions.get(fp)
        if s is None:
            kw = {"doh_url": self.doh} if self.doh and not self.proxy else {}
            s = AsyncSession(impersonate=fp, timeout=self.timeout, max_clients=self._concurrency,
                             proxy=self.proxy, allow_redirects=True, max_redirects=6, **kw)
            self._sessions[fp] = s
        return s

    def _gate(self, url: str) -> _Gate:
        k = domain_key(url)
        g = self._gates.get(k)
        if g is None:
            g = self._gates[k] = _Gate(self.per_host)
        return g

    async def close(self) -> None:
        for s in self._sessions.values():
            try:
                await s.close()
            except Exception:
                pass
        self._sessions.clear()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def request(self, method: str, url: str, *, headers: dict | None = None,
                      body: str | None = None, fp: str | None = None,
                      allow_redirects: bool = True, timeout: float | None = None, keep_bytes: bool = False) -> Resp:
        fp = fp or random.choice(FINGERPRINTS[:2])
        gate = self._gate(url)
        # Per-host gate first, global slot second: a slow/penalised host must never
        # hold global slots while it waits (head-of-line blocking).
        async with gate.sem:
            wait = gate.next_at - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            gate.next_at = time.monotonic() + self.min_gap + gate.penalty
            async with self.sem:
                r = await self._do(method, url, fp, headers, body, allow_redirects, timeout, keep_bytes)
            if r.blocked:
                gate.penalty = min(6.0, max(0.5, gate.penalty * 2))
            elif gate.penalty:
                gate.penalty = max(0.0, gate.penalty - 0.25)
            return r

    async def _do(self, method, url, fp, headers, body, allow_redirects, timeout, keep_bytes=False) -> Resp:
        t0 = time.perf_counter()
        r = Resp(url=url, fp=fp)
        self.stats["requests"] += 1
        tmo = timeout or self.timeout
        try:
            # hard outer timeout: some servers trickle bytes and defeat curl's own timer
            res = await asyncio.wait_for(
                self._session(fp).request(
                    method, url, headers=headers or None,
                    data=body.encode() if isinstance(body, str) else body,
                    allow_redirects=allow_redirects, timeout=tmo,
                ),
                timeout=tmo + 3,
            )
            r.status = res.status_code
            r.final_url = str(res.url)
            r.headers = dict(res.headers)
            content = res.content[:MAX_BODY]
            ctype = (r.headers.get("content-type") or r.headers.get("Content-Type") or "").lower()
            if ctype.startswith(("image/", "video/", "audio/", "application/octet-stream", "application/pdf", "font/")):
                r.content = content  # binary: keep bytes only (halves memory during big scans)
            else:
                try:
                    r.text = content.decode(res.encoding or "utf-8", errors="replace")
                except LookupError:
                    r.text = content.decode("utf-8", errors="replace")
                if keep_bytes:
                    r.content = content
        except asyncio.TimeoutError:
            r.error = "Timeout"
        except Exception as e:  # network errors, TLS, DNS
            r.error = type(e).__name__ + ": " + str(e)[:160]
        r.ms = int((time.perf_counter() - t0) * 1000)
        if r.error is None:
            r.blocked = detect_block(r.status, r.headers, r.text)
            if r.blocked:
                self.stats["blocked"] += 1
        else:
            self.stats["errors"] += 1
        return r

    async def fetch(self, method: str, url: str, retries: int = 2, **kw) -> Resp:
        """Request with fingerprint rotation + backoff on block/rate-limit/transient errors.

        DNS failures / connection refused are permanent for this scan: no retry.
        """
        fps = FINGERPRINTS[:]
        random.shuffle(fps)
        last = None
        for attempt in range(retries + 1):
            r = await self.request(method, url, fp=fps[attempt % len(fps)], **kw)
            last = r
            if r.error is None and not r.blocked and r.status not in (502, 503, 504):
                return r
            if r.error and any(x in r.error for x in ("resolve host", "Could not resolve", "refused", "SSL certificate")):
                return r
            if attempt < retries:
                ra = r.headers.get("retry-after") or r.headers.get("Retry-After")
                try:
                    delay = min(15.0, float(ra)) if ra else 0.8 * (2 ** attempt)
                except ValueError:
                    delay = 0.8 * (2 ** attempt)
                await asyncio.sleep(delay + random.random() * 0.4)
        return last  # type: ignore[return-value]
