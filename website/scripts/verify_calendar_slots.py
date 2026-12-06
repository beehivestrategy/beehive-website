#!/usr/bin/env python3
"""Gate: 3 posts/day and S1/S2/S3 coverage for every completed 2026 day, in all 3 languages.

Checks the published HTML itself (not the ledger), so an article edited by hand
cannot silently break the cadence. Derived from CONTENT_PILLARS.json.

Usage: python3 scripts/verify_calendar_slots.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "website"
# Tracked copies live under website/data so the gate works in a fresh checkout
# (the authoritative editorial originals under threads/ are gitignored).
REGISTRY = WEB / "data/content_hub/CONTENT_PILLARS.json"
LEDGER = WEB / "data/content_hub/CONTENT_SLOT_LEDGER_2026.json"

LANGS = {
    "en": WEB / "blog/articles",
    "zh-cn": WEB / "zh-cn/blog/articles",
    "zh-hk": WEB / "zh-hk/blog/articles",
}
INDEXES = {
    "en": WEB / "blog/index.html",
    "zh-cn": WEB / "zh-cn/blog/index.html",
    "zh-hk": WEB / "zh-hk/blog/index.html",
}
DATE_RE = re.compile(r'article:published_time"[^>]*content="(\d{4}-\d{2}-\d{2})')
SLOT_RE = re.compile(r'beehive-slot" content="(S\d)"')
PILLAR_RE = re.compile(r'beehive-pillar" content="(P\d\d)"')


def main() -> int:
    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    expected = {s["id"] for s in reg["cadence"]["slots"]}
    pillars = {p["id"] for p in reg["pillars"]}
    fails: list[str] = []

    for lang, root in LANGS.items():
        byday: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for p in root.glob("*.html"):
            s = p.read_text(encoding="utf-8", errors="ignore")
            m = DATE_RE.search(s)
            if not m or not m.group(1).startswith("2026"):
                continue
            sl, pl = SLOT_RE.search(s), PILLAR_RE.search(s)
            if not sl or not pl:
                fails.append(f"{lang}: {p.stem} missing slot/pillar metadata")
                continue
            if sl.group(1) not in expected or pl.group(1) not in pillars:
                fails.append(f"{lang}: {p.stem} invalid slot/pillar {sl.group(1)}/{pl.group(1)}")
                continue
            byday[m.group(1)].append((sl.group(1), pl.group(1)))

        # Check every day from the start of the 2026 cadence through today,
        # not only days that happen to have files. The old version gave a
        # false green when the daily generator skipped one or more days.
        day = date(2026, 1, 1)
        # Only completed days are enforceable. The WorkBuddy batch runs at
        # 09:00 HKT, so checking the current day before that would produce a
        # false red even though the day is still in progress.
        today = date.today()
        check_end = today - timedelta(days=1)
        while day <= check_end:
            key = day.isoformat()
            items = byday.get(key, [])
            if len(items) != 3:
                fails.append(f"{lang}: {key} has {len(items)} posts (expected exactly 3)")
            else:
                slots = {s for s, _ in items}
                if slots != expected:
                    fails.append(f"{lang}: {key} missing slots {sorted(expected - slots)}")
            day += timedelta(days=1)

        index = INDEXES[lang].read_text(encoding="utf-8", errors="ignore")
        cards = re.findall(r'<article class="blog-card.*?</article>', index, re.S)
        for card in cards:
            slug_m = re.search(r'href="articles/([^"]+)"', card)
            slug = slug_m.group(1) if slug_m else "(unknown)"
            if not re.search(r'<time datetime="\d{4}-\d{2}-\d{2}"[^>]*>[^<]+</time>', card):
                fails.append(f"{lang}: index card {slug} has no visible valid date")
            if re.search(r'<time datetime="\d{4}-\d{2}-\d{2}"[^<>]+</time>', card):
                fails.append(f"{lang}: index card {slug} has malformed date markup")

    if LEDGER.exists():
        led = json.loads(LEDGER.read_text(encoding="utf-8"))
        for dt, day in led["days"].items():
            if len(day) < 3:
                fails.append(f"ledger: {dt} has {len(day)} slots")

    checked = sum(1 for _ in LANGS)
    print(f"checked {checked} languages; {len(fails)} failures")
    for f in fails[:30]:
        print("  FAIL", f)
    if fails:
        return 1
    print("✅ ALL PASS — 2026 calendar has 3 posts and S1/S2/S3 in all languages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
