"""Small shared helpers for modules."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .net import Net, Resp


def jparse(r: Resp) -> Any:
    if r.error or not r.text:
        return None
    try:
        return json.loads(r.text)
    except ValueError:
        return None


async def get_json(net: Net, url: str, *, headers: dict | None = None, retries: int = 1,
                   timeout: float | None = None) -> tuple[Any, Resp]:
    r = await net.fetch("GET", url, headers={"accept": "application/json", **(headers or {})},
                        retries=retries, timeout=timeout)
    return jparse(r), r


async def post_json(net: Net, url: str, payload: Any, *, headers: dict | None = None,
                    retries: int = 1, form: bool = False) -> tuple[Any, Resp]:
    if form:
        from urllib.parse import urlencode
        body = urlencode(payload)
        ct = "application/x-www-form-urlencoded"
    else:
        body = json.dumps(payload)
        ct = "application/json"
    r = await net.fetch("POST", url, body=body, retries=retries,
                        headers={"content-type": ct, "accept": "application/json", **(headers or {})})
    return jparse(r), r


def md5(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()  # noqa: S324 - Gravatar protocol


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def mask(value: str, keep: int = 2) -> str:
    """Mask a sensitive string for display: 'hunter2' -> 'hu*****'."""
    if not value:
        return value
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "*" * min(12, len(value) - keep)


def mask_email(e: str) -> str:
    if "@" not in e:
        return mask(e)
    local, dom = e.split("@", 1)
    return f"{mask(local, 2)}@{dom}"
