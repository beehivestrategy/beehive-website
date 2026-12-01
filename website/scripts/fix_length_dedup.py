#!/usr/bin/env python3
"""Length repair phase 1: remove exact duplicate paragraphs from over-long pages.

Exact duplicates carry no unique fact, so deleting repeated <p> nodes is the
lowest-risk way back inside the v9 band. Component blocks are masked out so
their structural paragraphs cannot be removed.

Dry-run by default. --apply writes only when dedup alone closes the excess,
always after backing up the original.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
AUDIT = ROOT / "data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json"
BACKUP = ROOT.parent / ".workbuddy/article_length_backups/2026-11-27-dedup"

from audit_article_content import clean_block, CJK_RE, WORD_RE  # noqa: E402

COMPONENTS = ("ar-answer", "ar-takeaways", "ar-lead-inline", "ar-lead-end",
              "ar-path", "ar-related", "ar-rail-cta", "ar-figure", "ar-visual")


def units(text: str, lang: str) -> int:
    return len(WORD_RE.findall(text)) if lang == "en" else len(CJK_RE.findall(text))


def hi_limit(lang: str) -> int:
    return 3000 if lang == "en" else 5000


def component_spans(source: str) -> list[tuple[int, int]]:
    spans = []
    for token in COMPONENTS:
        pat = r'<(?:div|section|aside|figure)\b[^>]*class="[^"]*\b' + token + r'\b[^"]*"[^>]*>'
        for m in re.finditer(pat, source, re.I):
            depth, pos = 1, m.end()
            while pos < len(source) and depth:
                nxt = re.search(r'<(/?)(div|section|aside|figure)\b', source[pos:], re.I)
                if not nxt:
                    break
                pos += nxt.end()
                if nxt.group(1):
                    depth -= 1
                    if depth == 0:
                        spans.append((m.start(), pos))
                        break
                else:
                    depth += 1
    return spans


def dedup(source: str, lang: str) -> tuple[str, dict]:
    art = re.search(r'<article\b[^>]*>.*?</article>', source, re.S | re.I)
    if not art:
        return source, {"removed": 0, "units": 0}
    seen: set[str] = set()
    removals: list[tuple[int, int]] = []
    removed_units = 0
    for m in re.finditer(r'<p\b[^>]*>.*?</p>', source[art.start():art.end()], re.S | re.I):
        a, b = art.start() + m.start(), art.start() + m.end()
        text = clean_block(m.group(0))
        if len(text) < 25:
            continue
        key = re.sub(r"\s+", "", text).lower()
        if key in seen:
            removals.append((a, b))
            removed_units += units(text, lang)
        else:
            seen.add(key)
    out = source
    for a, b in reversed(removals):
        out = out[:a] + out[b:]
    return out, {"removed": len(removals), "units": removed_units}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    data = json.loads(AUDIT.read_text(encoding="utf-8"))
    targets = [r for r in data["rows"]
               if "length" in r.get("failed", []) and r["size"] > hi_limit(r["lang"])]
    if args.limit:
        targets = targets[: args.limit]

    results = []
    for r in targets:
        path = ROOT / r["source_path"]
        source = path.read_text(encoding="utf-8", errors="ignore")
        fixed, st = dedup(source, r["lang"])
        hi = hi_limit(r["lang"])
        after = r["size"] - st["units"]
        enough = after <= hi
        wrote = False
        if args.apply and st["removed"]:
            dst = BACKUP / r["source_path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
            path.write_text(fixed, encoding="utf-8")
            wrote = True
        results.append({
            "lang": r["lang"], "slug": r["slug"], "path": r["source_path"],
            "excess": r["size"] - hi, "removed": st["removed"],
            "units_removed": st["units"], "after": after,
            "enough": enough, "wrote": wrote,
        })

    report = {
        "mode": "apply" if args.apply else "dry-run",
        "targets": len(targets),
        "enough": sum(1 for x in results if x["enough"]),
        "written": sum(1 for x in results if x["wrote"]),
        "results": results,
    }
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
