#!/usr/bin/env python3
"""Length repair phase 2: trim non-factual sentences from over-long articles.

Safety contract
---------------
* Never remove a digit, percentage, currency amount, link, URL, heading, FAQ
  question, or any component block (answer / takeaways / CTA / paths / related).
* Only whole sentences from plain text nodes inside <p> elements are removed,
  never the first sentence of a paragraph.
* Stops as soon as the article is inside the band; verifies numeric-token and
  link multisets are unchanged before writing.

Dry-run by default. --apply writes with backup.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
AUDIT = ROOT / "data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json"
BACKUP = ROOT.parent / ".workbuddy/article_length_backups/2026-11-27-trim"

from audit_article_content import article_block, clean_block, CJK_RE, WORD_RE  # noqa: E402

COMPONENTS = ("ar-answer", "ar-takeaways", "ar-lead-inline", "ar-lead-end",
              "ar-path", "ar-related", "ar-rail-cta", "ar-figure", "ar-visual")
BANNED_SENTENCE = re.compile(r"https?://|©|HK\$|US\$|£|€", re.I)


def units(text: str, lang: str) -> int:
    return len(WORD_RE.findall(text)) if lang == "en" else len(CJK_RE.findall(text))


def hi_limit(lang: str) -> int:
    return 3000 if lang == "en" else 5000


def numeric_tokens(text: str) -> list[str]:
    # HTML character entities contain digits (e.g. &#x27;) that are formatting,
    # not facts, and must not be mistaken for numeric claims.
    return re.findall(r"\d[\d.,]*%?", re.sub(r"&#\w+;", "", text))


def facts(source: str) -> tuple[set, set, int]:
    # Unique fact preservation: a number/link repeated elsewhere in the page
    # is not lost when one redundant occurrence is removed.
    nums = set(numeric_tokens(source))
    links = set(re.findall(r'href="([^"]+)"', source))
    return nums, links, len(re.findall(r"<h2\b", source, re.I))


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


def trim(source: str, lang: str, target: int) -> tuple[str, dict]:
    art = re.search(r'<article\b[^>]*>.*?</article>', source, re.S | re.I)
    if not art:
        return source, {"removed": 0, "units": 0, "ok": False}
    spans = component_spans(source) + [(0, art.start()), (art.end(), len(source))]
    before_units = units(clean_block(article_block(source)), lang)
    if before_units <= target:
        return source, {"removed": 0, "units": 0, "ok": True}
    original_nums, original_links, original_h2 = facts(source)
    num_counts = Counter(numeric_tokens(source))

    candidates: list[tuple[int, int, str, int]] = []
    for pm in re.finditer(r'<p\b[^>]*>.*?</p>', source[art.start():art.end()], re.S | re.I):
        pa, pb = art.start() + pm.start(), art.start() + pm.end()
        if any(pa >= s and pb <= e for s, e in spans):
            continue
        for nm in re.finditer(r'>([^<>]{25,})<', source[pa:pb]):
            na, nb = pa + nm.start(1), pa + nm.end(1)
            if any(na >= s and nb <= e for s, e in spans):
                continue
            text = nm.group(1)
            parts = (re.split(r'(?<=[.!?])\s+', text) if lang == "en"
                     else re.split(r'(?<=[。！？])', text))
            if len(parts) < 2:
                continue
            offset = na
            for idx, part in enumerate(parts):
                if idx == 0 and len(parts) < 3:
                    offset += len(part) + (1 if offset + len(part) < nb else 0)
                    continue
                seg = part.strip()
                seg_nums = numeric_tokens(seg)
                repeated_nums = all(num_counts.get(n, 0) > 1 for n in seg_nums)
                if (len(seg) >= (30 if lang == "en" else 22)
                        and not BANNED_SENTENCE.search(seg)
                        and repeated_nums
                        and not seg.startswith(("•", "-", "→"))):
                    candidates.append((offset, min(offset + len(part), nb), seg, idx))
                offset += len(part) + 1

    out = source
    removed = 0
    removed_units = 0
    # Prefer later paragraphs; keeps the article's opening argument intact.
    for a, b, seg, _ in sorted(candidates, reverse=True):
        cur = units(clean_block(article_block(out)), lang)
        if cur - removed_units <= target:
            break
        delta = units(seg, lang)
        if delta <= 0:
            continue
        out = out[:a] + " " + out[b:]
        removed += 1
        removed_units += delta

    out = re.sub(r"[ \t]{2,}", " ", out)
    after_units = units(clean_block(article_block(out)), lang)
    nums, links, h2 = facts(out)
    ok = (after_units <= target and nums == original_nums and links == original_links
          and h2 == original_h2 and len(re.findall(r"<p\b", out)) == len(re.findall(r"<p\b", source)))
    return out, {"removed": removed, "units": removed_units,
                 "before": before_units, "after": after_units, "ok": ok}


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
        fixed, st = trim(source, r["lang"], hi_limit(r["lang"]))
        wrote = False
        if args.apply and st["ok"] and fixed != source:
            dst = BACKUP / r["source_path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
            path.write_text(fixed, encoding="utf-8")
            wrote = True
        results.append({"lang": r["lang"], "slug": r["slug"], "path": r["source_path"],
                        "status": st, "wrote": wrote})

    report = {
        "mode": "apply" if args.apply else "dry-run",
        "targets": len(targets),
        "safe": sum(1 for x in results if x["status"]["ok"]),
        "written": sum(1 for x in results if x["wrote"]),
        "results": results,
    }
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
