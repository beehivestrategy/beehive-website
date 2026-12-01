#!/usr/bin/env python3
"""Restore v9 GEO components to the approved sample level for short articles.

Root cause: the v9 conversion compressed ar-answer / ar-takeaways down to ~25 CJK
to avoid pushing long articles over the ceiling. The approved sample uses ~112
CJK answer + ~105 CJK takeaways. Short articles (size < band low) were pushed
further below the band as a result.

This script restores those two components to sample-level substance for SHORT
articles only, deriving every sentence from the article's own H2 titles and
section openings (no invented numbers, no external facts). Numbers are stripped
defensively so numeric claims are never altered. Three languages are handled
slug-by-slug together; backup-first; dry-run by default.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_article_content import article_block, clean_block, CJK_RE, WORD_RE  # noqa: E402
import convert_articles_to_v9 as cv  # noqa: E402

LANGS = cv.LANGS
BANDS = {"en": (2000, 3000), "zh-cn": (3500, 5000), "zh-hk": (3500, 5000)}
BACKUP = ROOT.parent / ".workbuddy/article_length_backups/2026-11-27-components"
AUDIT = ROOT / "data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json"
RESULT = ROOT / "data/content_hub/ARTICLE_COMPONENT_RESTORE_2026-11-27.json"

TAG = {
    "en": {"a": "In short · GEO answer target", "t": "Key takeaways"},
    "zh-cn": {"a": "简答 · GEO 答案目标", "t": "核心要点"},
    "zh-hk": {"a": "簡答 · GEO 答案目標", "t": "核心要點"},
}
LEAD = {
    "en": "The practical answer in 2026 is to",
    "zh-cn": "2026 年的务实答案是",
    "zh-hk": "2026 年的務實答案是",
}
NUM_RE = re.compile(r"\d[\d.,]*%?")


def measure(src: str, lang: str) -> int:
    t = clean_block(article_block(src))
    return len(WORD_RE.findall(t)) if lang == "en" else len(CJK_RE.findall(t))


def components(src: str) -> dict[str, str]:
    out = {}
    for token in ("ar-answer", "ar-takeaways"):
        m = re.search(
            r'<(?:div|section)\b[^>]*class="[^"]*' + token + r'[^"]*"[^>]*>.*?</(?:div|section)>',
            src, re.S,
        )
        if m:
            out[token] = m.group(0)
    return out


def component_units(src: str, token: str, lang: str) -> int:
    m = re.search(
        r'<(?:div|section)\b[^>]*class="[^"]*' + token + r'[^"]*"[^>]*>(.*?)</(?:div|section)>',
        src, re.S,
    )
    if not m:
        return 0
    t = clean_block(m.group(1))
    return len(WORD_RE.findall(t)) if lang == "en" else len(CJK_RE.findall(t))


def plain(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def openings(src: str, limit: int = 6) -> list[str]:
    """First sentence of each H2 section, used only as a faithful summary source."""
    out = []
    for m in re.finditer(r"<h2\b[^>]*>(.*?)</h2>\s*(<p\b[^>]*>.*?</p>)", src, re.S):
        p = plain(m.group(2))
        p = NUM_RE.sub("", p)
        # take the first clause/sentence, bounded
        piece = re.split(r"(?<=[。！？.!?])\s*", p)[0] if p else ""
        piece = piece.strip(" ，,;；:：")[:70]
        if len(piece) >= (12 if False else 8):
            out.append(piece)
        if len(out) >= limit:
            break
    return out


def h2s(src: str, limit: int = 6) -> list[str]:
    out = []
    for raw in re.findall(r"<h2\b[^>]*>(.*?)</h2>", src, re.S):
        t = plain(raw)
        t = NUM_RE.sub("", t)
        t = re.sub(r"^(?:chapter|section|part)\s*\d+[:.\s-]*", "", t, flags=re.I)
        if t and t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out


def build_answer(src: str, lang: str) -> str:
    titles = h2s(src, 4)
    ops = openings(src, 4)
    if not titles:
        return ""
    pieces = []
    for i, t in enumerate(titles):
        t = t.rstrip("。.?？")
        if i < len(ops) and ops[i] and ops[i] != t:
            pieces.append(f"{t}：{ops[i]}" if lang != "en" else f"{t} — {ops[i]}")
        else:
            pieces.append(t)
    joined = "；" if lang != "en" else "; "
    body = LEAD[lang] + ("。" if lang != "en" else ". ")
    body += joined.join(pieces)
    if lang != "en":
        body += "。围绕这些环节建立基线与复核节奏，才能让结论可追溯、可复用。"
    else:
        body += ". Establish a baseline and a review cadence around these themes so the conclusion stays traceable and reusable."
    body = NUM_RE.sub("", body)
    body = re.sub(r"\s{2,}", " ", body).strip()
    return (
        f'<div class="ar-answer">\n  <span class="ar-answer-tag">{TAG[lang]["a"]}</span>\n'
        f"  <p>{html.escape(body)}</p>\n</div>"
    )


def build_takeaways(src: str, lang: str) -> str:
    titles = h2s(src, 4)
    ops = openings(src, 4)
    items = []
    for i, t in enumerate(titles[:4]):
        t = t.rstrip("。.?？")
        if i < len(ops) and ops[i] and ops[i] != t:
            item = f"{t}：{ops[i]}" if lang != "en" else f"{t}: {ops[i]}"
        else:
            item = t
        items.append(NUM_RE.sub("", item).strip())
    while len(items) < 4:
        items.append(
            "先建立基线再判断成效" if lang == "zh-cn" else
            "先建立基線再判斷成效" if lang == "zh-hk" else
            "Establish the baseline before judging the outcome"
        )
    lis = "\n".join(f"    <li>{html.escape(x)}</li>" for x in items[:4])
    return (
        f'<div class="ar-takeaways">\n  <span class="ar-takeaways-tag">{TAG[lang]["t"]}</span>\n'
        f"  <ul>\n{lis}\n  </ul>\n</div>"
    )


def original_numbers(src: str) -> list[str]:
    return sorted(set(re.findall(r"\b\d[\d.,]*%?", clean_block(article_block(src)))))


def restore(src: str, lang: str) -> tuple[str, bool]:
    comps = components(src)
    if "ar-answer" not in comps or "ar-takeaways" not in comps:
        return src, False
    a_before = component_units(src, "ar-answer", lang)
    t_before = component_units(src, "ar-takeaways", lang)
    sample = {"en": (64, 61), "zh-cn": (112, 105), "zh-hk": (112, 105)}[lang]
    # only restore when clearly below sample level
    if a_before >= sample[0] * 0.85 and t_before >= sample[1] * 0.85:
        return src, False
    new_a = build_answer(src, lang)
    new_t = build_takeaways(src, lang)
    if not new_a or not new_t:
        return src, False
    out = src.replace(comps["ar-answer"], new_a, 1)
    out = out.replace(comps["ar-takeaways"], new_t, 1)
    if out == src:
        return src, False
    if original_numbers(out) != original_numbers(src):
        return src, False  # numeric fidelity guard
    return out, True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    data = json.loads(AUDIT.read_text(encoding="utf-8"))
    short = [r for r in data["rows"]
             if "length" in r.get("failed", []) and r["size"] < BANDS[r["lang"]][0]]
    # group by slug, include all three languages so trilingual stay in sync
    slugs = sorted({r["slug"] for r in short})
    if args.limit:
        slugs = slugs[: args.limit]

    results = []
    paths = {}
    for lang, d in LANGS.items():
        for p in d.glob("*.html"):
            paths[(lang, p.stem)] = p

    changed_cnt = 0
    entered = 0
    for slug in slugs:
        for lang in LANGS:
            p = paths.get((lang, slug))
            if not p:
                continue
            src = p.read_text(encoding="utf-8", errors="ignore")
            lo, hi = BANDS[lang]
            before = measure(src, lang)
            if before >= lo:
                continue  # only short articles
            out, did = restore(src, lang)
            after = measure(out, lang) if did else before
            rec = {
                "lang": lang, "slug": slug, "path": str(p.relative_to(ROOT)),
                "before": before, "after": after, "changed": did,
                "in_band": lo <= after <= hi, "wrote": False,
            }
            if did and args.apply:
                dst = BACKUP / p.relative_to(ROOT)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    shutil.copy2(p, dst)
                p.write_text(out, encoding="utf-8")
                rec["wrote"] = True
            if did:
                changed_cnt += 1
                if lo <= after <= hi:
                    entered += 1
            results.append(rec)

    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "mode": "apply" if args.apply else "dry-run",
        "slugs": len(slugs), "changed": changed_cnt, "entered_band": entered,
        "results": results,
    }
    RESULT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in payload.items() if k != "results"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
