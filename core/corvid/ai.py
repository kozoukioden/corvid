"""AI router: many free providers, one call.

* Division of labour: `tier="smart"` (identity adjudication, geolocation, final
  case summaries) prefers Gemini, whose free quota is tiny (≈5 RPM / ≈20 RPD);
  `tier="bulk"` (query parsing, captions, short classifications) prefers the
  generous providers (Groq, Cerebras, OpenRouter free models, Mistral, local
  Ollama) and keeps Gemini as the last resort.
* Failover on 429 / 5xx / timeouts / quota exhaustion, with per-provider minute
  and day counters persisted to disk so restarts do not reset the budget.
* Model ids change often, so nothing is hard-wired: the router reads each
  provider's /models list, picks the best match from a preference list and
  caches it for a day. Users can override any choice in Settings.
* BYOK: keys live in the OS keychain (config.get_secret). Ollama needs none.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from collections import deque
from datetime import date

from .config import DATA_DIR, Settings, get_secret
from .net import Net

USAGE_FILE = DATA_DIR / "cache" / "ai_usage.json"
MODELS_FILE = DATA_DIR / "cache" / "ai_models.json"

PROVIDERS: dict[str, dict] = {
    "gemini": {
        "kind": "gemini", "base": "https://generativelanguage.googleapis.com/v1beta",
        "prefer": ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-3-flash", "gemini-2.5-flash", "flash"],
        "vision_prefer": ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-3-flash", "gemini-2.5-flash", "flash"],
        "rpm": 5, "rpd": 20, "label": "Google Gemini",
    },
    "groq": {
        "kind": "openai", "base": "https://api.groq.com/openai/v1",
        "prefer": ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "qwen/qwen3", "llama"],
        "vision_prefer": ["qwen/qwen3.8", "qwen/qwen3.6", "llama-4-scout", "llama-4-maverick", "vision"],
        "rpm": 28, "rpd": 900, "label": "Groq",
    },
    "cerebras": {
        "kind": "openai", "base": "https://api.cerebras.ai/v1",
        "prefer": ["gpt-oss-120b", "qwen-3", "llama-3.3-70b", "llama"],
        "vision_prefer": ["gemma", "vision"],
        "rpm": 5, "rpd": 800, "label": "Cerebras",
    },
    "openrouter": {
        "kind": "openai", "base": "https://openrouter.ai/api/v1",
        "prefer": [":free"], "vision_prefer": [":free"], "free_only": True,
        "rpm": 18, "rpd": 45, "label": "OpenRouter (free models)",
    },
    "mistral": {
        "kind": "openai", "base": "https://api.mistral.ai/v1",
        "prefer": ["mistral-small-latest", "mistral-medium-latest", "open-mistral"],
        "vision_prefer": ["mistral-small-latest", "pixtral", "mistral-medium-latest"],
        "rpm": 50, "rpd": 2000, "label": "Mistral",
    },
    "ollama": {
        "kind": "openai", "base": None, "prefer": ["qwen3", "llama3", "gemma", "mistral", ""],
        "vision_prefer": ["llava", "gemma3", "qwen2.5vl", "qwen3-vl", "vision", "minicpm-v"],
        "rpm": 1000, "rpd": 100000, "label": "Ollama (local)", "keyless": True,
    },
}


class AIUnavailable(RuntimeError):
    pass


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def parse_json(text: str):
    """Pull the first JSON object/array out of a model reply (handles ```json fences)."""
    if not text:
        return None
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start = t.find(open_c)
        while start != -1:
            depth = 0
            in_str = False
            esc = False
            for i in range(start, len(t)):
                c = t[i]
                if in_str:
                    if esc:
                        esc = False
                    elif c == "\\":
                        esc = True
                    elif c == '"':
                        in_str = False
                    continue
                if c == '"':
                    in_str = True
                elif c == open_c:
                    depth += 1
                elif c == close_c:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start:i + 1])
                        except ValueError:
                            break
            start = t.find(open_c, start + 1)
    return None


def _mime(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "image/jpeg"


def shrink_image(data: bytes, max_side: int = 1280, quality: int = 85) -> bytes:
    """Re-encode large images before sending them to a model (saves quota + bandwidth)."""
    try:
        import io

        from PIL import Image, ImageOps
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im)
        if max(im.size) <= max_side and len(data) < 1_500_000 and _mime(data) in ("image/jpeg", "image/png"):
            return data
        im.thumbnail((max_side, max_side))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        return buf.getvalue()
    except Exception:
        return data


class AIRouter:
    def __init__(self, settings: Settings, net: Net | None = None):
        self.settings = settings
        self.net = net or Net(concurrency=8, per_host=4, timeout=90, proxy=settings.proxy, doh=settings.doh)
        self._minute: dict[str, deque] = {}
        self._usage = _load(USAGE_FILE, {})
        self._models = _load(MODELS_FILE, {})
        self._lock = asyncio.Lock()

    # ── configuration ───────────────────────────────────────────────
    def key(self, p: str) -> str | None:
        return None if PROVIDERS[p].get("keyless") else get_secret(p)

    def base(self, p: str) -> str:
        b = PROVIDERS[p]["base"]
        return b or (self.settings.ollama_url.rstrip("/") + "/v1")

    def configured(self) -> list[str]:
        out = []
        for p in self.settings.ai_order or list(PROVIDERS):
            if p not in PROVIDERS:
                continue
            if PROVIDERS[p].get("keyless") or self.key(p):
                out.append(p)
        return out

    def order(self, tier: str) -> list[str]:
        ps = self.configured()
        if tier == "bulk" and "gemini" in ps:
            ps = [p for p in ps if p != "gemini"] + ["gemini"]
        # Ollama is a fallback unless the user put it first explicitly
        if "ollama" in ps and ps[0] != "ollama" and (self.settings.ai_order or [""])[0] != "ollama":
            ps = [p for p in ps if p != "ollama"] + ["ollama"]
        return ps

    # ── quota bookkeeping ───────────────────────────────────────────
    def _today(self) -> dict:
        d = date.today().isoformat()
        if self._usage.get("date") != d:
            self._usage = {"date": d, "count": {}}
        return self._usage["count"]

    def _has_budget(self, p: str) -> bool:
        lim = PROVIDERS[p]
        if self._today().get(p, 0) >= lim["rpd"]:
            return False
        q = self._minute.setdefault(p, deque())
        now = time.monotonic()
        while q and now - q[0] > 60:
            q.popleft()
        return len(q) < lim["rpm"]

    def _spend(self, p: str) -> None:
        self._minute.setdefault(p, deque()).append(time.monotonic())
        c = self._today()
        c[p] = c.get(p, 0) + 1
        _save(USAGE_FILE, self._usage)

    def _exhaust(self, p: str) -> None:
        """Provider said 429 for the day (or quota) — stop using it until tomorrow."""
        self._today()[p] = PROVIDERS[p]["rpd"]
        _save(USAGE_FILE, self._usage)

    # ── model discovery ─────────────────────────────────────────────
    async def list_models(self, p: str) -> list[dict]:
        key = self.key(p)
        if PROVIDERS[p]["kind"] == "gemini":
            r = await self.net.fetch("GET", f"{self.base(p)}/models?pageSize=200", headers={"x-goog-api-key": key or ""},
                                     retries=1, timeout=20)
            try:
                data = json.loads(r.text)
            except ValueError:
                return []
            return [{"id": m["name"].split("/", 1)[-1], "vision": True}
                    for m in data.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
        headers = {"authorization": f"Bearer {key}"} if key else {}
        r = await self.net.fetch("GET", f"{self.base(p)}/models", headers=headers, retries=1, timeout=20)
        try:
            data = json.loads(r.text)
        except ValueError:
            return []
        rows = data.get("data") or data.get("models") or []
        out = []
        for m in rows:
            mid = m.get("id") or m.get("name")
            if not mid:
                continue
            if PROVIDERS[p].get("free_only"):
                price = (m.get("pricing") or {}).get("prompt")
                if not (mid.endswith(":free") or str(price) in ("0", "0.0")):
                    continue
            mods = ((m.get("architecture") or {}).get("input_modalities")) or []
            vision = "image" in mods or bool(re.search(r"vision|vl\b|-vl|llava|pixtral|scout|maverick|gemma3|qwen3\.[68]", mid, re.I))
            if (m.get("capabilities") or {}).get("vision"):
                vision = True
            if re.search(r"whisper|tts|embed|guard|moderation|audio|transcrib|rerank|ocr", mid, re.I):
                continue
            out.append({"id": mid, "vision": vision, "context": m.get("context_length") or m.get("context_window")})
        return out

    async def model_for(self, p: str, vision: bool) -> str | None:
        override = (self.settings.vision_models if vision else self.settings.models).get(p)
        if override:
            return override
        ck = f"{p}:{'v' if vision else 't'}"
        hit = self._models.get(ck)
        if hit and time.time() - hit.get("t", 0) < 86400:
            return hit["id"]
        try:
            models = await self.list_models(p)
        except Exception:
            models = []
        pool = [m for m in models if m["vision"]] if vision else models
        prefs = PROVIDERS[p]["vision_prefer" if vision else "prefer"]
        choice = None
        for pref in prefs:
            cands = [m["id"] for m in pool if pref.lower() in m["id"].lower()]
            if cands:
                # prefer the "largest"/newest looking id among matches
                cands.sort(key=lambda x: (("preview" in x) or ("exp" in x), -len(re.findall(r"\d+", x)), x))
                choice = cands[0]
                break
        if not choice and pool and not vision:
            choice = pool[0]["id"]
        if not choice and not models:
            # listing failed: fall back to the first preference that looks like a real id
            choice = next((x for x in prefs if "-" in x or "/" in x), None)
        if choice:
            self._models[ck] = {"id": choice, "t": time.time()}
            _save(MODELS_FILE, self._models)
        return choice

    # ── completion ──────────────────────────────────────────────────
    async def complete(self, prompt: str, *, system: str | None = None, tier: str = "bulk", json_mode: bool = False,
                       images: list[bytes] | None = None, max_tokens: int = 1500, temperature: float = 0.2,
                       providers: list[str] | None = None) -> dict:
        order = providers or self.order(tier)
        if not order:
            raise AIUnavailable("no AI provider configured — add a free key in Settings (Gemini, Groq, Cerebras, OpenRouter, Mistral) or run Ollama")
        errors = []
        imgs = [shrink_image(i) for i in images or []]
        for p in order:
            if not self._has_budget(p):
                errors.append(f"{p}: quota")
                continue
            model = await self.model_for(p, vision=bool(imgs))
            if not model:
                errors.append(f"{p}: no {'vision ' if imgs else ''}model")
                continue
            self._spend(p)
            try:
                if PROVIDERS[p]["kind"] == "gemini":
                    text, status = await self._gemini(p, model, prompt, system, json_mode, imgs, max_tokens, temperature)
                else:
                    text, status = await self._openai(p, model, prompt, system, json_mode, imgs, max_tokens, temperature)
            except Exception as e:  # network
                errors.append(f"{p}: {type(e).__name__}")
                continue
            if status == 429:
                errors.append(f"{p}: rate limited")
                if p == "gemini":
                    self._exhaust(p)
                continue
            if status in (404, 400) and not text:
                # stale model id — forget it so the next call re-discovers
                self._models.pop(f"{p}:{'v' if imgs else 't'}", None)
                errors.append(f"{p}: HTTP {status}")
                continue
            if status != 200 or not text:
                errors.append(f"{p}: HTTP {status}")
                continue
            out = {"text": text.strip(), "provider": p, "model": model}
            if json_mode:
                out["json"] = parse_json(text)
                if out["json"] is None:
                    errors.append(f"{p}: bad JSON")
                    continue
            return out
        raise AIUnavailable("all AI providers failed: " + "; ".join(errors))

    async def _gemini(self, p, model, prompt, system, json_mode, imgs, max_tokens, temperature):
        parts: list[dict] = [{"text": prompt}]
        for im in imgs:
            parts.append({"inline_data": {"mime_type": _mime(im), "data": base64.b64encode(im).decode()}})
        body = {"contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        r = await self.net.fetch("POST", f"{self.base(p)}/models/{model}:generateContent", body=json.dumps(body),
                                 headers={"content-type": "application/json", "x-goog-api-key": self.key(p) or ""},
                                 retries=0, timeout=90)
        if r.status != 200:
            return "", r.status
        try:
            data = json.loads(r.text)
            cand = data["candidates"][0]
            text = "".join(x.get("text", "") for x in cand["content"]["parts"] if not x.get("thought"))
        except (ValueError, KeyError, IndexError):
            return "", 502
        return text, 200

    async def _openai(self, p, model, prompt, system, json_mode, imgs, max_tokens, temperature):
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        if imgs:
            content: list[dict] = [{"type": "text", "text": prompt}]
            for im in imgs:
                content.append({"type": "image_url",
                                "image_url": {"url": f"data:{_mime(im)};base64,{base64.b64encode(im).decode()}"}})
            msgs.append({"role": "user", "content": content})
        else:
            msgs.append({"role": "user", "content": prompt})
        body = {"model": model, "messages": msgs, "max_tokens": max_tokens, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"content-type": "application/json"}
        if self.key(p):
            headers["authorization"] = f"Bearer {self.key(p)}"
        if p == "openrouter":
            headers.update({"http-referer": "https://github.com/kozoukioden/corvid", "x-title": "CORVID"})
        url = f"{self.base(p)}/chat/completions"
        r = await self.net.fetch("POST", url, body=json.dumps(body), headers=headers, retries=0, timeout=90)
        if r.status == 400 and json_mode:  # some models reject response_format
            body.pop("response_format", None)
            r = await self.net.fetch("POST", url, body=json.dumps(body), headers=headers, retries=0, timeout=90)
        if r.status != 200:
            return "", r.status
        try:
            data = json.loads(r.text)
            msg = data["choices"][0]["message"]
            text = msg.get("content") or ""
            if isinstance(text, list):
                text = "".join(x.get("text", "") for x in text if isinstance(x, dict))
        except (ValueError, KeyError, IndexError):
            return "", 502
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
        return text, 200

    async def status(self) -> list[dict]:
        c = self._today()
        out = []
        for p, cfg in PROVIDERS.items():
            out.append({"id": p, "label": cfg["label"], "configured": bool(cfg.get("keyless") or self.key(p)),
                        "used_today": c.get(p, 0), "daily_limit": cfg["rpd"], "rpm": cfg["rpm"],
                        "model": (self.settings.models.get(p) or (self._models.get(f"{p}:t") or {}).get("id")),
                        "vision_model": (self.settings.vision_models.get(p) or (self._models.get(f"{p}:v") or {}).get("id"))})
        return out


# ── tasks ───────────────────────────────────────────────────────────
from .tasks import Ctx, task  # noqa: E402


@task("ai.status")
async def ai_status(params: dict, ctx: Ctx):
    yield {"type": "ai.status", "providers": await ctx.ai.status(), "order": ctx.ai.configured()}
    yield {"type": "done"}


@task("ai.models")
async def ai_models(params: dict, ctx: Ctx):
    p = params["provider"]
    try:
        models = await ctx.ai.list_models(p)
    except Exception as e:
        yield {"type": "error", "message": str(e)}
        return
    yield {"type": "ai.models", "provider": p, "models": models}
    yield {"type": "done"}


@task("ai.test")
async def ai_test(params: dict, ctx: Ctx):
    p = params["provider"]
    try:
        r = await ctx.ai.complete("Reply with exactly: OK", providers=[p], max_tokens=20)
        yield {"type": "ai.test", "provider": p, "ok": True, "model": r["model"], "reply": r["text"][:80]}
    except AIUnavailable as e:
        yield {"type": "ai.test", "provider": p, "ok": False, "error": str(e)}
    yield {"type": "done"}


@task("ai.ask")
async def ai_ask(params: dict, ctx: Ctx):
    try:
        r = await ctx.ai.complete(params["prompt"], system=params.get("system"), tier=params.get("tier", "bulk"),
                                  json_mode=bool(params.get("json")))
    except AIUnavailable as e:
        yield {"type": "error", "message": str(e)}
        return
    yield {"type": "ai.answer", **r}
    yield {"type": "done"}
