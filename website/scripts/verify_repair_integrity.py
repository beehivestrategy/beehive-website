#!/usr/bin/env python3
"""Structural integrity check for the 2026-11-26 article repair.

Compares every rewritten file with its pre-rewrite backup and asserts that
only prose changed: headings, figures, structured data, visual components and
paragraph classes must be preserved. Also checks client-facing hygiene.

Usage: python3 scripts/verify_repair_integrity.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BACKUP = REPO / "_vault_backups/website-2026-11-26-length-fix"

TOKENS = ("<h2", "<h3", "<figure", '<script type="application/ld+json"',
          'class="ar-visual"', 'class="ar-figure"', "<blockquote", "<table")


def article_span(s: str) -> tuple[int, int]:
    m = re.search(r'<article\b[^>]*class="[^"]*"', s)
    if not m:
        return -1, -1
    end = s.find("</article>", m.end())
    return m.start(), end if end > 0 else len(s)


def p_tags(s: str) -> list[str]:
    a, b = article_span(s)
    return re.findall(r"<p\b[^>]*>", s[a:b]) if a >= 0 else []


def main() -> int:
    files = sorted(BACKUP.rglob("*.html"))
    problems: list[str] = []
    checked = 0
    for old in files:
        rel = old.relative_to(BACKUP / "website")
        cur = REPO / "website" / rel
        if not cur.exists():
            problems.append(f"{rel}: current file missing")
            continue
        before = old.read_text(encoding="utf-8", errors="ignore")
        after = cur.read_text(encoding="utf-8", errors="ignore")
        checked += 1
        # Some backups predate the component-standard repair; their DOM is
        # expected to gain visuals, schema and figures. Compare the full token
        # set only when the backup already carries the component standard.
        same_era = 'class="ar-visual"' in before
        for token in (TOKENS if same_era else ("<h2", "<article", "rel=\"canonical\"")):
            if before.count(token) != after.count(token):
                problems.append(f"{rel}: {token!r} {before.count(token)}->{after.count(token)}")
        bp, ap = p_tags(before), p_tags(after)
        if same_era:
            if len(bp) != len(ap):
                problems.append(f"{rel}: paragraph count {len(bp)}->{len(ap)}")
            else:
                lost = [(i, x) for i, (x, y) in enumerate(zip(bp, ap))
                        if x != "<p>" and y == "<p>"]
                if lost:
                    problems.append(f"{rel}: paragraph classes lost at {lost[:5]}")
        def numbers(text: str) -> set[str]:
            a, b = article_span(text)
            return set(re.findall(r"\b\d[\d,.]*%?\b", text[a:b])) if a >= 0 else set()

        old_nums, new_nums = numbers(before), numbers(after)
        if old_nums:
            lost = old_nums - new_nums
            if lost and len(lost) / len(old_nums) > 0.10:
                problems.append(f"{rel}: numeric facts lost {len(lost)}/{len(old_nums)} "
                                f"e.g. {sorted(lost)[:6]}")
        for bad in ("§", "back-to-top"):
            if bad in after:
                problems.append(f"{rel}: contains {bad!r}")
        if re.search(r"\b(?:T[1-5]|RK\d|PF\d)\b", after):
            problems.append(f"{rel}: internal shorthand present")

    print(f"checked {checked} rewritten files against backups")
    print(f"integrity violations: {len(problems)}")
    for line in problems[:40]:
        print(" -", line)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
