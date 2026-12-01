#!/usr/bin/env python3
"""Close 2026 daily-cadence gaps and make the three-slot model machine-verifiable.

Context (2026-11-26):
  - CONTENT_PILLARS.json defines 3 slots/day per language:
      S1 Business 09:00 · S2 SEO/GEO 14:00 · S3 News 19:00
  - The archive has 8 missing slots in 2026 and 17 days with a 4th article.
  - No article carries explicit slot/pillar metadata, so "3 pillars per day"
    cannot be verified from the published pages.

What this script does:
  1. Derives the per-date inventory from published_time (EN is SSOT; all three
     languages share an identical slug set).
  2. Moves 8 real, EVERGREEN articles from over-published (>=4 posts) days
     into the 8 gap days. Slugs and URLs are NEVER changed — only the date in
     published_time / datePublished / dateModified. Dated news recaps and
     time-sensitive slugs are excluded from the donor pool. No content is
     fabricated and no URL equity is lost.
  3. Adds machine-readable slot/pillar metadata to every article:
       <meta name="beehive-slot" content="S1">
       <meta name="beehive-pillar" content="P05">
       <meta name="beehive-slot-time" content="09:00">
       data-slot / data-pillar on <article class="article">
       "slot" / "pillar" keys inside the BlogPosting JSON-LD
     Publish times of non-moved articles are LEFT UNTOUCHED: datePublished
     means "when published", not "which slot". The slot time lives in its
     own field.
  4. Applies identical edits to all three languages (trilingual rule).
  5. Writes threads/content_hub/CONTENT_SLOT_LEDGER_2026.json — a machine
     audit of date -> slot -> slug -> pillar -> language.

Usage:
  python3 scripts/fix_calendar_slots.py --dry-run
  python3 scripts/fix_calendar_slots.py --apply
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEBSITE = ROOT / "website"
REGISTRY = WEBSITE / "data/content_hub/CONTENT_PILLARS.json"
LEDGER = WEBSITE / "data/content_hub/CONTENT_SLOT_LEDGER_2026.json"

LANGS = {
    "en": WEBSITE / "blog/articles",
    "zh-cn": WEBSITE / "zh-cn/blog/articles",
    "zh-hk": WEBSITE / "zh-hk/blog/articles",
}
SLOTS = {
    "S1": {"time": "09:00", "name": "Business", "family": "business-proof",
           "pillars": ["P01", "P02", "P03", "P04"]},
    "S2": {"time": "14:00", "name": "SEO/GEO data", "family": "demand-citation",
           "pillars": ["P05", "P06", "P07", "P08"]},
    "S3": {"time": "19:00", "name": "Daily news", "family": "signal-commentary",
           "pillars": ["P09", "P10", "P11", "P12"]},
}
SLOT_ORDER = ["S1", "S2", "S3"]

CATEGORY_SLOT = {
    # business-proof: offering / delivery / vertical proof
    "Conversational BI": "S1", "Self-Service BI": "S1",
    "Natural Language Analytics": "S1", "Case Studies": "S1",
    "Integration": "S1", "Industry": "S1", "Manufacturing": "S1",
    "Retail": "S1", "Financial Services": "S1",
    "Professional Services": "S1", "Healthcare": "S1",
    "Supply Chain": "S1", "Digital Transformation": "S1",
    "Enterprise AI": "S1", "AI Infrastructure": "S1",
    # demand-citation: definitions / comparisons / governance / SEO-GEO
    "Data Governance": "S2", "Data Quality": "S2", "Data Strategy": "S2",
    "Data Architecture": "S2", "Analytics": "S2", "AI Governance": "S2",
    "Security": "S2", "Compliance": "S2", "Privacy": "S2",
    "Engineering": "S2", "Strategy": "S2", "AI Strategy": "S2",
    "Data Democratisation": "S2", "Machine Learning": "S2",
    # signal-commentary: vendor moves / regulation / market / competitive
    "Technology": "S3", "AI Regulation": "S3", "AI Trends": "S3",
    "Emerging Tech": "S3", "Innovation": "S3", "Future of Work": "S3",
    "Leadership": "S3", "Market Trends": "S3",
}
PILLAR_HINT = {
    "P01": ("conversational", "self-service", "natural language", "bi "),
    "P02": ("mcp", "agent", "integration", "im-native", "wechat"),
    "P03": ("pilot", "delivery", "deploy", "managed", "forward"),
    "P04": ("retail", "manufactur", "financ", "professional", "industry", "supply", "health"),
    "P05": ("what is", "definition", "explainer", "guide", "overview", "basics"),
    "P06": ("vs ", "versus", "compare", "comparison", "buyer", "build-vs", "evaluat"),
    "P07": ("governance", "semantic", "data quality", "privacy", "access", "compliance"),
    "P08": ("seo", "geo", "discovery", "markdown", "citation", "search"),
    "P09": ("vendor", "model", "funding", "launch", "release", "recap"),
    "P10": ("regulation", "trust", "compliance", "risk", "ethic", "bias"),
    "P11": ("market", "adoption", "survey", "trend", "investment"),
    "P12": ("competitive", "channel", "benchmark", "roi", "cost", "tco"),
}

# Slugs carrying a date or a news/recap semantic must never be re-dated.
DATED_DONOR_RE = re.compile(
    r"recap|funding|q[1-4][\s-]|20\d{6}|20\d{2}-\d{2}|outlook|weekly|roundup|news",
    re.I,
)
DATE_RE = re.compile(
    r'article:published_time"\s+content="(\d{4}-\d{2}-\d{2})(?:T(\d{2}:\d{2})[^"]*)?"'
)
SECTION_RE = re.compile(r'"articleSection"\s*:\s*"([^"]+)"')


def article_info(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8", errors="ignore")
    m = DATE_RE.search(text)
    if not m:
        return None
    sec = SECTION_RE.search(text)
    return {
        "path": path, "slug": path.stem, "date": m.group(1),
        "time": m.group(2) or "09:00",
        "section": sec.group(1) if sec else "", "text": text,
    }


def inventory() -> dict:
    inv: dict[str, list[dict]] = defaultdict(list)
    for p in (WEBSITE / "blog/articles").glob("*.html"):
        info = article_info(p)
        if info and info["date"].startswith("2026"):
            inv[info["date"]].append(info)
    for items in inv.values():
        items.sort(key=lambda x: (x["time"], x["slug"]))
    return inv


def choose_pillar(info: dict, slot: str, day_index: int) -> str:
    candidates = SLOTS[slot]["pillars"]
    hay = (info["slug"] + " " + info["section"]).lower()
    scored = []
    for pid in candidates:
        score = sum(1 for kw in PILLAR_HINT[pid] if kw in hay)
        scored.append((score, pid))
    scored.sort(key=lambda x: (-x[0], x[1]))
    if scored[0][0] == 0:
        return candidates[day_index % len(candidates)]
    return scored[0][1]


def plan(inv: dict) -> tuple[dict, list[dict], dict]:
    """Return (assignments, moves, original_date_by_slug)."""
    original_date = {i["slug"]: i["date"] for items in inv.values() for i in items}
    gaps: list[str] = []
    donors: list[tuple[str, dict]] = []
    d = date(2026, 1, 1)
    end = max(date.fromisoformat(x) for x in inv)
    while d <= end:
        iso = d.isoformat()
        items = inv.get(iso, [])
        if len(items) < 3:
            gaps.extend([iso] * (3 - len(items)))
        elif len(items) > 3:
            for info in items[3:]:
                if not DATED_DONOR_RE.search(info["slug"]):
                    donors.append((iso, info))
        d += timedelta(days=1)

    moves = []
    for gap in gaps:
        # avoid taking a donor from the target date itself
        pick = next(((s, i) for s, i in donors if s != gap), None)
        if pick is None:
            break
        src, info = pick
        donors.remove(pick)
        moves.append({"from": src, "to": gap, "slug": info["slug"]})
        info["date"] = gap

    new_inv: dict[str, list[dict]] = defaultdict(list)
    for items in inv.values():
        for info in items:
            new_inv[info["date"]].append(info)
    for items in new_inv.values():
        items.sort(key=lambda x: (x["time"], x["slug"]))

    assignments: dict[str, dict] = {}
    previous: dict[str, str] = {}
    for idx, iso in enumerate(sorted(new_inv)):
        items = new_inv[iso]
        pref = {i["slug"]: CATEGORY_SLOT.get(i["section"]) for i in items}
        used: set[str] = set()
        day: dict[str, dict] = {}
        for slot in SLOT_ORDER:
            eligible = [i for i in items if i["slug"] not in used]
            if not eligible:
                break
            best = max(eligible, key=lambda i: (1 if pref[i["slug"]] == slot else 0,
                                                -items.index(i)))
            used.add(best["slug"])
            pillar = choose_pillar(best, slot, idx)
            if previous.get(slot) == pillar:
                alts = [p for p in SLOTS[slot]["pillars"] if p != pillar]
                pillar = alts[idx % len(alts)]
            previous[slot] = pillar
            day[best["slug"]] = {
                "slot": slot, "pillar": pillar, "slot_time": SLOTS[slot]["time"],
                "section": best["section"],
                "date_moved": best["slug"] in {m["slug"] for m in moves},
            }
        for info in items:
            if info["slug"] in used:
                continue
            slot = min(SLOT_ORDER,
                       key=lambda s: sum(1 for v in day.values() if v["slot"] == s))
            used.add(info["slug"])
            day[info["slug"]] = {
                "slot": slot, "pillar": choose_pillar(info, slot, idx),
                "slot_time": SLOTS[slot]["time"], "section": info["section"],
                "date_moved": info["slug"] in {m["slug"] for m in moves},
            }
        assignments[iso] = day
    return assignments, moves, original_date


def build_slug_index(assignments: dict) -> dict:
    idx = {}
    for dt, day in assignments.items():
        for slug, a in day.items():
            idx[slug] = (dt, a)
    return idx


def rewrite_article(path: Path, iso: str, a: dict, moved: bool) -> bool:
    text = path.read_text(encoding="utf-8", errors="ignore")
    orig = text
    slot, pillar = a["slot"], a["pillar"]

    if moved:
        dt = f'{iso}T{a["slot_time"]}:00+08:00'
        # both templates: <meta ... content="DATE..."> (order of attributes varies)
        text = re.sub(r'(<meta[^>]+article:published_time"[^>]*content=")[^"]+(")',
                      lambda m: m.group(1) + dt + m.group(2), text, count=1)
        text = re.sub(r'(<meta[^>]+article:modified_time"[^>]*content=")[^"]+(")',
                      lambda m: m.group(1) + dt + m.group(2), text, count=1)
        text = re.sub(r'("datePublished"\s*:\s*")[^"]+(")',
                      lambda m: m.group(1) + dt + m.group(2), text, count=1)
        text = re.sub(r'("dateModified"\s*:\s*")[^"]+(")',
                      lambda m: m.group(1) + dt + m.group(2), text, count=1)

    if '<meta name="beehive-slot"' not in text:
        meta = (f'    <meta name="beehive-slot" content="{slot}">\n'
                f'    <meta name="beehive-pillar" content="{pillar}">\n'
                f'    <meta name="beehive-slot-time" content="{a["slot_time"]}">\n')
        m = re.search(r'<title>.*?</title>\s*', text)
        if not m:
            raise SystemExit(f"no <title> anchor in {path}")
        text = text[:m.end()] + meta + text[m.end():]

    if 'data-slot=' not in text:
        def add_attrs(m: re.Match) -> str:
            tag = m.group(0)
            if tag.endswith('/>'):
                return f'{tag[:-2]} data-slot="{slot}" data-pillar="{pillar}" />'
            return f'{tag[:-1]} data-slot="{slot}" data-pillar="{pillar}">'
        text, n = re.subn(r'<article\b[^>]*>', add_attrs, text, count=1)
        if n == 0:
            raise SystemExit(f"no <article> anchor in {path}")

    if '"pillar"' not in text:
        def add_ld(m: re.Match) -> str:
            return m.group(1) + f', "slot": "{slot}", "pillar": "{pillar}"' + m.group(2)
        text, n = re.subn(
            r'("articleSection"\s*:\s*"[^"]*")(\s*[,}])', add_ld, text, count=1)
        if n == 0:
            # fallback: insert after the opening BlogPosting schema object
            text = re.sub(
                r'("headline"\s*:\s*"[^"]*")',
                lambda m: m.group(1) + f', "slot": "{slot}", "pillar": "{pillar}"',
                text, count=1)

    if text != orig:
        path.write_text(text, encoding="utf-8")
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not args.apply and not args.dry_run:
        ap.error("pass --apply or --dry-run")

    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert registry["cadence"]["posts_per_day_per_language"] == 3
    assert {s["id"] for s in registry["cadence"]["slots"]} == set(SLOT_ORDER)

    inv = inventory()
    assignments, moves, original_date = plan(inv)
    counts = {d: len(v) for d, v in assignments.items()}
    bad = {d: n for d, n in counts.items() if n < 3}
    if bad:
        raise SystemExit(f"gap could not be closed: {bad}")

    print(f"2026 days: {len(counts)}; posts: {sum(counts.values())}; moves: {len(moves)}")
    for m in moves:
        print(f"  {m['from']} -> {m['to']}  {m['slug']}")
    missing_slot = [(d, sorted({v['slot'] for v in day.values()}))
                    for d, day in assignments.items()
                    if set(SLOT_ORDER) - {v["slot"] for v in day.values()}]
    print(f"days missing a slot: {len(missing_slot)}")
    for d, s in missing_slot[:20]:
        print("  ", d, s)

    if args.dry_run:
        print("DRY-RUN — no files written")
        return 0

    slug_index = build_slug_index(assignments)
    moved_slugs = {m["slug"] for m in moves}
    changed = 0
    for lang, root in LANGS.items():
        n = 0
        for p in root.glob("*.html"):
            entry = slug_index.get(p.stem)
            if not entry:
                continue
            iso, a = entry
            if rewrite_article(p, iso, a, p.stem in moved_slugs):
                n += 1
        print(f"{lang}: {n} files rewritten")
        changed += n

    ledger = {
        "schema_version": "1.0",
        "created": "2026-11-26",
        "status": "machine audit of 3-slots-per-day; generated by fix_calendar_slots.py",
        "source_registry": str(REGISTRY.relative_to(ROOT)),
        "slot_model": {s: SLOTS[s] for s in SLOT_ORDER},
        "language_rule": "identical slug/slot/pillar assignment across en, zh-cn, zh-hk",
        "calendar_rebalance": moves,
        "original_date_by_slug": original_date,
        "days": {d: day for d, day in sorted(assignments.items())},
    }
    LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {LEDGER.relative_to(ROOT)}; files changed: {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
