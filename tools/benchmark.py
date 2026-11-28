"""Benchmark CORVID against Sherlock / Maigret on accounts with known ground truth.

Ground truth = sites where each test username is known to exist (the "known"
usernames of the detectors) plus a random name that must not exist anywhere.
Measures recall (known accounts found), false positives (hits for the random
name), and wall time. Writes docs/BENCHMARKS.md.

    python tools/benchmark.py [--sample 300] [--tools corvid,sherlock,maigret]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from corvid import sites as S  # noqa: E402
from corvid.config import Settings  # noqa: E402
from corvid.modules.username import check_site  # noqa: E402
from corvid.tasks import Ctx, make_net  # noqa: E402


def ground_truth(sample: int, seed: int = 7) -> list[tuple[str, str]]:
    random.seed(seed)
    pairs = [(s["id"], s["known"][0]) for s in S.load_db()["sites"]
             if s.get("known") and not s.get("disabled")]
    random.shuffle(pairs)
    return pairs[:sample]


async def run_corvid(pairs, decoy) -> dict:
    """Same pipeline as a real scan (detectors, alternates, decoy verification, one retry), one check per pair."""
    settings = Settings()
    ctx = Ctx(settings=settings, net=make_net(settings))
    db = {s["id"]: s for s in S.load_db()["sites"]}
    sem = asyncio.Semaphore(48)
    t0 = time.monotonic()

    async def one(sid, user):
        async with sem:
            return await check_site(db[sid], user, ctx, verify=True, do_extract=False, retries=1)

    hits = await asyncio.gather(*(one(sid, u) for sid, u in pairs))
    fps = await asyncio.gather(*(one(sid, decoy) for sid, _ in pairs))
    await ctx.net.close()
    found = sum(1 for r in hits if r["status"] == S.FOUND)
    unknown = sum(1 for r in hits if r["status"] == S.UNKNOWN)
    fp = sum(1 for r in fps if r["status"] == S.FOUND)
    return {"found": found, "unknown": unknown, "false_positives": fp, "seconds": round(time.monotonic() - t0, 1)}


def run_cli(tool: str, pairs, decoy) -> dict | None:
    exe = shutil.which(tool)
    if not exe:
        return None
    users = sorted({u for _, u in pairs})
    t0 = time.monotonic()
    hits = 0
    with tempfile.TemporaryDirectory() as td:
        for u in users + [decoy]:
            cmd = [exe, u, "--print-found"] if tool == "sherlock" else [exe, u, "--no-progressbar", "-J", "simple", "--folderoutput", td]
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=900, cwd=td).stdout
            except subprocess.TimeoutExpired:
                continue
            n = out.count("[+]")
            if u == decoy:
                fp = n
            else:
                hits += n
    return {"found_any": hits, "false_positives": locals().get("fp", 0), "seconds": round(time.monotonic() - t0, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=300)
    ap.add_argument("--tools", default="corvid,sherlock,maigret")
    a = ap.parse_args()
    pairs = ground_truth(a.sample)
    decoy = S.random_username()
    rows = []
    tools = a.tools.split(",")
    if "corvid" in tools:
        r = asyncio.run(run_corvid(pairs, decoy))
        rows.append(("CORVID", f"{r['found']}/{len(pairs)} ({r['found'] / max(1, len(pairs)):.0%}) · {r['unknown']} unverified (blocked)",
                     r["false_positives"], r["seconds"]))
    for t in ("sherlock", "maigret"):
        if t in tools:
            r = run_cli(t, pairs, decoy)
            rows.append((t.title(), "not installed" if r is None else f"{r['found_any']} hits (own site list)",
                         "-" if r is None else r["false_positives"], "-" if r is None else r["seconds"]))
    db = S.load_db()
    md = ["# Benchmarks", "",
          f"_Generated {datetime.now(timezone.utc):%Y-%m-%d} · sample of {len(pairs)} accounts with ground truth · decoy `{decoy}`_", "",
          "| Tool | Known accounts found | False positives (random name) | Time (s) |", "|---|---|---|---|"]
    md += [f"| {a_} | {b} | {c} | {d} |" for a_, b, c, d in rows]
    md += ["", "## Coverage", "", "| Tool | Sites |", "|---|---|",
           f"| CORVID | {db['active']:,} active ({db['count']:,} total) |", "| Sherlock | ~480 |", "| Maigret | ~3,000 default / 11,000 all |",
           "| WhatsMyName | ~700 |", "",
           "Method: each sampled site's documented *known* username must be found; a random 12-char name must be found nowhere. "
           "CORVID additionally re-checks every hit against a decoy name and treats WAF blocks as *unverified* instead of *absent*.",
           "", "Reproduce: `python tools/benchmark.py --sample 300`."]
    out = ROOT / "docs" / "BENCHMARKS.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
