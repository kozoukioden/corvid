"""Local persistence: one SQLite file for cases, the image index and monitors,
plus a content-addressed upload store for images/files the user drops in.

Everything stays on the user's machine (DATA_DIR). SQLite calls are tiny and
run in a worker thread so the event loop never blocks.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

from .config import DATA_DIR

DB_FILE = DATA_DIR / "corvid.db"
UPLOADS = DATA_DIR / "uploads"
ARCHIVE = DATA_DIR / "archive"
REPORTS = DATA_DIR / "reports"
MODELS = DATA_DIR / "models"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, notes TEXT DEFAULT '',
  created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS nodes(
  id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL,
  label TEXT, data TEXT DEFAULT '{}', x REAL, y REAL, created REAL,
  UNIQUE(case_id, kind, value));
CREATE TABLE IF NOT EXISTS edges(
  id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL, src INTEGER NOT NULL, dst INTEGER NOT NULL,
  kind TEXT, weight REAL DEFAULT 1, data TEXT DEFAULT '{}', created REAL,
  UNIQUE(case_id, src, dst, kind));
CREATE TABLE IF NOT EXISTS images(
  id INTEGER PRIMARY KEY, url TEXT UNIQUE, account_url TEXT, site TEXT, label TEXT,
  phash TEXT, dhash TEXT, face BLOB, created REAL);
CREATE TABLE IF NOT EXISTS monitors(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, target TEXT NOT NULL, label TEXT,
  interval_h REAL DEFAULT 24, enabled INTEGER DEFAULT 1, last_run REAL, state TEXT DEFAULT '{}',
  created REAL, UNIQUE(kind, target));
CREATE TABLE IF NOT EXISTS monitor_events(
  id INTEGER PRIMARY KEY, monitor_id INTEGER NOT NULL, ts REAL, summary TEXT, data TEXT, seen INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_nodes_case ON nodes(case_id);
CREATE INDEX IF NOT EXISTS ix_edges_case ON edges(case_id);
"""

_local = threading.local()
_init_lock = threading.Lock()
_initialised = False


def conn() -> sqlite3.Connection:
    global _initialised
    c = getattr(_local, "c", None)
    if c is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB_FILE, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        with _init_lock:
            if not _initialised:
                c.executescript(SCHEMA)
                _initialised = True
        _local.c = c
    return c


async def q(sql: str, args: tuple = (), *, one: bool = False, write: bool = False):
    def run():
        c = conn()
        cur = c.execute(sql, args)
        if write:
            c.commit()
            return cur.lastrowid
        rows = [dict(r) for r in cur.fetchall()]
        return (rows[0] if rows else None) if one else rows
    return await asyncio.to_thread(run)


async def many(sql: str, rows: list[tuple]):
    def run():
        c = conn()
        c.executemany(sql, rows)
        c.commit()
    await asyncio.to_thread(run)


def jload(s, default=None):
    try:
        return json.loads(s) if s else (default if default is not None else {})
    except ValueError:
        return default if default is not None else {}


# ── uploads ────────────────────────────────────────────────────────
_ID = re.compile(r"^[0-9a-f]{64}(\.[a-z0-9]{1,5})?$")


def save_upload(data: bytes, filename: str = "") -> dict:
    UPLOADS.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256(data).hexdigest()
    ext = Path(filename).suffix.lower().lstrip(".")[:5]
    ext = re.sub(r"[^a-z0-9]", "", ext)
    fid = f"{h}.{ext}" if ext else h
    p = UPLOADS / fid
    if not p.exists():
        p.write_bytes(data)
    (UPLOADS / f"{h}.name").write_text(filename[:200], encoding="utf-8")
    return {"id": fid, "sha256": h, "size": len(data), "name": filename}


def load_upload(fid: str) -> bytes:
    if not _ID.match(fid or ""):
        raise ValueError("bad file id")
    return (UPLOADS / fid).read_bytes()


def upload_name(fid: str) -> str:
    try:
        return (UPLOADS / f"{fid[:64]}.name").read_text(encoding="utf-8")
    except OSError:
        return fid


async def image_bytes(params: dict, net) -> tuple[bytes, str]:
    """Resolve {file_id} or {url} params to raw bytes + a display source."""
    if params.get("file_id"):
        return load_upload(params["file_id"]), upload_name(params["file_id"])
    url = (params.get("url") or "").strip()
    if not re.match(r"^https?://", url, re.I):
        raise ValueError("give an image file or an http(s) URL")
    r = await net.fetch("GET", url, headers={"accept": "image/avif,image/webp,image/*,*/*;q=0.8"}, retries=1, timeout=30, keep_bytes=True)
    if r.status != 200 or not r.content:
        raise ValueError(f"could not download image (HTTP {r.status or r.error})")
    return r.content, url


def now() -> float:
    return time.time()
