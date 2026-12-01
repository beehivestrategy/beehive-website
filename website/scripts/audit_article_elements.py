#!/usr/bin/env python3
"""Read-only audit of mandated components across every published article.

Template-agnostic: handles v9 (article-content), ar-body and generator pages.
Checks the article contract: six in-body visual blocks, the content-derived
diagram figure, social card, four schema types, canonical + hreflang,
author/publisher, share controls, slot/pillar metadata and publication date.

Writes data/content_hub/ARTICLE_ELEMENT_AUDIT_2026-11-26.json.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from qa_rebuild import SIMPLIFIED_ONLY  # noqa: E402

FOLDERS = {
    "en": ROOT / "blog/articles",
    "zh-cn": ROOT / "zh-cn/blog/articles",
    "zh-hk": ROOT / "zh-hk/blog/articles",
}
SVG_PREFIX = {"en": "", "zh-cn": "zh-cn/", "zh-hk": "zh-hk/"}
VISUALS = ["ar-flow", "ar-bars", "ar-matrix", "ar-donut", "ar-trend", "ar-roadmap"]
DATE_RE = re.compile(r'article:published_time"[^>]*content="(\d{4}-\d{2}-\d{2})')
BANNED_PRICE_FIG = ["HK$88", "HK$4,880", "HK$15,000", "HKD 15,000",
                    "HK$3,888", "HK$4,800", "HK$25,000", "HK$68,000"]
PRICE_JSON_RE = re.compile(r'"price"\s*:\s*"?\d[\d.]*"?')
CODE_RE = re.compile(r"\b(?:T[1-5]|RK\d|PF\d)\b")


def main() -> int:
    length_data = json.loads((ROOT / "data/content_hub/ARTICLE_CONTENT_AUDIT_2026-11-26.json").read_text())
    lengths = {(r["lang"], r["slug"]): r for r in length_data["articles"]}
    rows = []
    for lang, folder in FOLDERS.items():
        for path in sorted(folder.glob("*.html")):
            text = path.read_text(encoding="utf-8", errors="ignore")
            issues = []
            rec = lengths.get((lang, path.stem), {})
            metric = "en_words" if lang == "en" else "cjk_chars"
            low, high = (2000, 3000) if lang == "en" else (3000, 5000)
            size = rec.get(metric, 0)
            if not (low <= size <= high):
                issues.append(f"length {size} outside {low}-{high}")
            if rec.get("wrong_language"):
                issues.append("wrong language body")

            # Visual contract: figure + six in-body visual blocks.
            for cls in VISUALS:
                if f'class="{cls}"' not in text:
                    issues.append(f"missing {cls}")
            if 'class="ar-figure"' not in text and 'class="article-figure"' not in text:
                issues.append("content diagram figure missing")
            svg = ROOT / "assets/blog/svg" / SVG_PREFIX[lang] / (path.stem + ".svg")
            if not svg.exists():
                issues.append("content diagram file missing")
            if 'property="og:image"' not in text:
                issues.append("og:image missing")

            # Structured data and editorial metadata.
            for schema in ('"Article"', '"BreadcrumbList"', '"HowTo"', '"FAQPage"'):
                if schema not in text:
                    issues.append(f"missing schema {schema}")
            if '"Beehive Strategy"' not in text:
                issues.append("author/publisher not Beehive Strategy")
            if re.search(r"Kenneth Kwok|Author:\s*[A-Z]", text):
                issues.append("personal author present")
            date = DATE_RE.search(text)
            if not date:
                issues.append("published date missing")
            if not re.search(r'beehive-slot" content="S\d"', text):
                issues.append("slot metadata missing")
            if not re.search(r'beehive-pillar" content="P\d\d"', text):
                issues.append("pillar metadata missing")
            if 'rel="canonical"' not in text:
                issues.append("canonical missing")
            hreflangs = len(re.findall(r'hreflang="[^"]+"', text))
            if hreflangs != 4:
                issues.append(f"hreflang count {hreflangs}")
            shares = len(set(re.findall(r'id="share-([a-z]+)"', text)))
            if shares < 5:
                issues.append(f"share controls {shares}/5")
            if "back-to-top" in text:
                issues.append("back-to-top present")
            if "§" in text:
                issues.append("section sign present")
            if CODE_RE.search(text):
                issues.append("internal code present")
            if any(fig in text for fig in BANNED_PRICE_FIG) or PRICE_JSON_RE.search(text):
                issues.append("published price present")
            if lang == "zh-hk":
                cleaned = text.replace("简体中文", "")
                leaks = sorted({c for c in cleaned if c in SIMPLIFIED_ONLY})
                if leaks:
                    issues.append("simplified characters: " + "".join(leaks))

            rows.append({
                "lang": lang,
                "slug": path.stem,
                "date": date.group(1) if date else "",
                "size": size,
                "shares": shares,
                "issues": issues,
            })

    counts = Counter(i for r in rows for i in r["issues"])
    clean = sum(1 for r in rows if not r["issues"])
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "articles": len(rows),
        "clean": clean,
        "articles_with_issues": sum(1 for r in rows if r["issues"]),
        "issue_counts": dict(counts.most_common()),
        "rows": rows,
    }
    out = ROOT / "data/content_hub/ARTICLE_ELEMENT_AUDIT_2026-11-26.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"articles={len(rows)} clean={clean} with_issues={payload['articles_with_issues']}")
    for k, v in payload["issue_counts"].items():
        print(f"  {k}: {v}")
    print("JSON:", out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
