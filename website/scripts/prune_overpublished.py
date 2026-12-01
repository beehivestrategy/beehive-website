#!/usr/bin/env python3
"""Keep exactly 3 posts/day in 2026 and repair visible dates in blog indexes.

For any over-published day, the extra post is chosen deterministically: among
the duplicated slot (normally two S1 posts), remove the lexicographically last
slug. This is neutral, reproducible, and in practice drops stale news recaps.

Files are MOVED to _vault_backups (never deleted); their URLs get 301s to the
matching blog index. Idempotent: a second run reports zero removals.

Usage:
    python3 scripts/prune_overpublished.py --dry-run
    python3 scripts/prune_overpublished.py --apply
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WS = ROOT.parent
sys.path.insert(0, str(ROOT / "scripts"))
import backfill_daily_index as b  # noqa: E402

BACKUP = WS / "_vault_backups" / "website-2026-11-26-prune-4th-post"
LEDGER = ROOT / "data/content_hub/PRUNED_POSTS_2026.json"
REDIRECT_SOURCE = ROOT / "_redirects"
REDIRECT_MARKER = "# === Pruned 4th posts (2026-11-26) ==="

LANGS = {
    "en": (ROOT / "blog/articles", ROOT / "blog/index.html"),
    "zh-cn": (ROOT / "zh-cn/blog/articles", ROOT / "zh-cn/blog/index.html"),
    "zh-hk": (ROOT / "zh-hk/blog/articles", ROOT / "zh-hk/blog/index.html"),
}
INDEX_BASE = {"en": "/blog/", "zh-cn": "/zh-cn/blog/", "zh-hk": "/zh-hk/blog/"}
ARTICLE_BASE = {
    "en": "/blog/articles/",
    "zh-cn": "/zh-cn/blog/articles/",
    "zh-hk": "/zh-hk/blog/articles/",
}
DATE_RE = re.compile(r'article:published_time"[^>]*content="(2026-\d{2}-\d{2})')
SLOT_RE = re.compile(r'beehive-slot" content="(S\d)"')
# A malformed tag looks like <time datetime="2026-11-24"November 24, 2026</time>
# (the '>' was dropped). A valid tag either closes with '>' or has other attrs.
BAD_TIME_RE = re.compile(r'(<time datetime="\d{4}-\d{2}-\d{2})"([^<>]*)?(</time>)')


def inventory(articles: Path) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for p in articles.glob("*.html"):
        s = p.read_text(encoding="utf-8", errors="ignore")
        m = DATE_RE.search(s)
        if not m:
            continue
        sl = SLOT_RE.search(s)
        out[p.stem] = (m.group(1), sl.group(1) if sl else "?")
    return out


def select_removals(items: dict[str, tuple[str, str]]) -> list[dict[str, str]]:
    byday: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for slug, (dt, slot) in items.items():
        byday[dt].append((slug, slot))
    removed: list[dict[str, str]] = []
    for dt in sorted(byday):
        day = sorted(byday[dt])
        while len(day) > 3:
            counts = Counter(slot for _, slot in day)
            dup_slot = max(counts, key=lambda s: (counts[s], s))
            victim = max(slug for slug, slot in day if slot == dup_slot)
            removed.append(
                {
                    "date": dt,
                    "slug": victim,
                    "slot": dup_slot,
                    "reason": f"duplicate {dup_slot}; lexicographically last slug removed",
                }
            )
            day = [x for x in day if x[0] != victim]
    return removed


def card_pattern(slug: str) -> re.Pattern[str]:
    return re.compile(
        r'<article class="blog-card[^>]*>(?:(?!</article>).)*?'
        r'href="articles/' + re.escape(slug) + r'"(?:(?!</article>).)*?</article>',
        re.S,
    )


def remove_jsonld_entries(s: str, slugs: list[str]) -> tuple[str, int]:
    """Drop BlogPosting objects in the index ItemList that point at removed slugs."""
    total = 0
    for slug in slugs:
        pattern = re.compile(
            r'\s*\{\s*"@type"\s*:\s*"BlogPosting",[^}]*?'
            r'/articles/' + re.escape(slug) + r'(?:\.html)?[^}]*?\}',
            re.S,
        )
        s, n = pattern.subn("", s)
        total += n
    return s, total


def repair_time_tags(s: str) -> tuple[str, int]:
    def fix(m: re.Match[str]) -> str:
        if m.group(2) is None:
            return m.group(0)
        return f'{m.group(1)}">{m.group(2)}{m.group(3)}'

    return re.subn(BAD_TIME_RE, fix, s)


def apply_redirects(removed: list[dict[str, str]]) -> int:
    text = REDIRECT_SOURCE.read_text(encoding="utf-8")
    if REDIRECT_MARKER in text:
        return 0
    lines = [
        "",
        REDIRECT_MARKER,
        "# Removed 4th post/day so every 2026 day has exactly 3 posts.",
    ]
    for lang, base in ARTICLE_BASE.items():
        for entry in removed:
            slug = entry["slug"]
            lines.append(f"{base}{slug} {INDEX_BASE[lang]} 301")
            lines.append(f"{base}{slug}.html {INDEX_BASE[lang]} 301")
    block = "\n".join(lines) + "\n"
    anchor = "# === Catch-alls (last) ==="
    if anchor not in text:
        raise RuntimeError("redirect catch-all anchor not found")
    text = text.replace(anchor, block + "\n" + anchor, 1)
    REDIRECT_SOURCE.write_text(text, encoding="utf-8")
    return len(lines) - 3


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    plans: dict[str, list[dict[str, str]]] = {}
    inventories: dict[str, dict[str, tuple[str, str]]] = {}
    for lang, (articles, _index) in LANGS.items():
        inventories[lang] = inventory(articles)
        plans[lang] = select_removals(inventories[lang])
        print(f"{lang}: {len(plans[lang])} posts to remove")

    reference = {(e["date"], e["slug"]) for e in plans["en"]}
    for lang, plan in plans.items():
        got = {(e["date"], e["slug"]) for e in plan}
        if got != reference:
            raise RuntimeError(f"language mismatch in removal plan: {lang}")

    if not plans["en"]:
        print("Nothing to remove; index date repair still runs.")
    else:
        for entry in plans["en"]:
            print(f"  {entry['date']} {entry['slot']} {entry['slug']}")

    if not args.apply:
        print("DRY RUN — no files changed")
        return 0

    all_slugs = plans["en"] and [e["slug"] for e in plans["en"]]
    if not all_slugs and LEDGER.exists():
        all_slugs = [e["slug"] for e in json.loads(LEDGER.read_text(encoding="utf-8"))["removed"]]

    for lang, (articles, index_path) in LANGS.items():
        for entry in plans[lang]:
            src = articles / f"{entry['slug']}.html"
            if not src.exists():
                continue
            dest_dir = BACKUP / lang
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest_dir / src.name))

        s = index_path.read_text(encoding="utf-8")
        for entry in plans[lang]:
            s, n = re.subn(card_pattern(entry["slug"]), "", s, count=1)
            if n != 1:
                print(f"  WARN card not removed: {lang} {entry['slug']}", file=sys.stderr)
        s, jsonld_removed = remove_jsonld_entries(s, all_slugs)
        s, fixed = repair_time_tags(s)
        s = b.sort_cards_newest_first(s)
        b.assert_newest_first(s)
        s = b.rebuild_month_options(s, "en" if lang == "en" else "zh")
        index_path.write_text(s, encoding="utf-8")
        print(
            f"{lang}: removed {len(plans[lang])} cards, {jsonld_removed} JSON-LD entries, "
            f"repaired {fixed} date tags"
        )

    redirect_entries = plans["en"] or (
        json.loads(LEDGER.read_text(encoding="utf-8"))["removed"] if LEDGER.exists() else []
    )
    added = apply_redirects(redirect_entries)
    print(f"_redirects: added {added} rules (idempotent)")

    payload = {
        "generated": "2026-11-26",
        "rule": "for each 2026 day, keep 3 posts; remove lexicographically last slug in duplicated slot",
        "backup": str(BACKUP.relative_to(WS)),
        "removed": plans["en"],
    }
    if plans["en"] or not LEDGER.exists():
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        LEDGER.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Ledger: {LEDGER.relative_to(WS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
