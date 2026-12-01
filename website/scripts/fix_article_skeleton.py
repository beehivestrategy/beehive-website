#!/usr/bin/env python3
"""Repair concatenated/malformed article documents (duplicate html/head/body).

Strategy
--------
* Keep the first <head> block: it carries the trilingual slot/pillar metadata
  and the correct canonical for the file's language.
* Rebuild canonical + 4 hreflang links from the file path (the second head may
  carry a wrong zh-CN canonical on zh-HK pages).
* Strip nested document scaffolding (doctype/html/head/body, stray </body></html>)
  from the body region while preserving all article content, scripts and assets.
* Unwrap surplus <article> open tags when only one </article> exists.

Idempotent. Dry-run by default; --apply writes. Always backs up before writing.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / "data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json"
BACKUP = ROOT.parent / ".workbuddy/article_skeleton_backups/2026-11-27"

PREFIX = {"en": "", "zh-cn": "zh-cn/", "zh-hk": "zh-hk/"}
HTMLLANG = {"en": "en", "zh-cn": "zh-CN", "zh-hk": "zh-HK"}
BASE = "https://www.beehivestrategy.com"


def detect_lang(path: Path) -> str:
    rel = path.relative_to(ROOT).as_posix()
    if rel.startswith("zh-cn/"):
        return "zh-cn"
    if rel.startswith("zh-hk/"):
        return "zh-hk"
    return "en"


def link_block(lang: str, slug: str) -> str:
    stem = f"{PREFIX[lang]}blog/articles/{slug}"
    lines = [f'<link rel="canonical" href="{BASE}/{stem}">']
    for code, prefix in (("en", ""), ("zh-CN", "zh-cn/"), ("zh-HK", "zh-hk/")):
        lines.append(f'<link href="{BASE}/{prefix}blog/articles/{slug}" hreflang="{code}" rel="alternate">')
    lines.append(f'<link href="{BASE}/blog/articles/{slug}" hreflang="x-default" rel="alternate">')
    return "\n    " + "\n    ".join(lines) + "\n    "


def repair(source: str, lang: str, slug: str) -> tuple[str, list[str]]:
    actions: list[str] = []

    heads = list(re.finditer(r"<head\b[^>]*>.*?</head>", source, re.S | re.I))
    if not heads:
        return source, ["no-head"]
    # head0 is the metadata-complete one; fall back to a head with beehive-slot.
    chosen = next((h for h in heads if "beehive-slot" in h.group(0).lower()), heads[0])
    head = chosen.group(0)
    if len(heads) > 1:
        actions.append(f"drop-{len(heads)-1}-duplicate-head")
    head = re.sub(r"<link\b[^>]*hreflang\s*=\s*[^>]*>", "", head, flags=re.I)
    head = re.sub(r"<link\b[^>]*rel\s*=\s*['\"]canonical['\"][^>]*>", "", head, flags=re.I)
    head = head.replace("</head>", link_block(lang, slug) + "</head>", 1)
    actions.append("rebuild-canonical-hreflang")

    first_body = re.search(r"<body\b[^>]*>", source, re.I)
    body = source[first_body.end():] if first_body else source
    before = len(body)
    body = re.sub(r"<head\b[^>]*>.*?</head>", "\n", body, flags=re.S | re.I)
    body = re.sub(r"</body>\s*</html>\s*", "\n", body, flags=re.I)
    body = re.sub(r"</body>|</html>|<!DOCTYPE[^>]*>", "\n", body, flags=re.I)
    body = re.sub(r"<html\b[^>]*>|<body\b[^>]*>", "\n", body, flags=re.I)
    if before != len(body):
        actions.append("strip-nested-document-tags")

    opens = list(re.finditer(r"<article\b[^>]*>", body, re.I))
    closes = list(re.finditer(r"</article>", body, re.I))
    if len(opens) > len(closes):
        for m in reversed(opens[len(closes):]):
            body = body[:m.start()] + body[m.end():]
        actions.append(f"unwrap-{len(opens)-len(closes)}-article")
    elif len(closes) > len(opens):
        for m in reversed(closes[len(opens):]):
            body = body[:m.start()] + body[m.end():]
        actions.append(f"drop-{len(closes)-len(opens)}-article-close")

    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    out = (
        f'<!DOCTYPE html>\n<html lang="{HTMLLANG[lang]}" class="dark" data-theme="dark">\n'
        f"{head}\n<body>\n{body}\n</body>\n</html>\n"
    )
    return out, actions


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    data = json.loads(AUDIT.read_text(encoding="utf-8"))
    targets = [r for r in data["rows"] if "skeleton" in r.get("failed", [])]
    if args.limit:
        targets = targets[: args.limit]

    report = {"mode": "apply" if args.apply else "dry-run", "targets": len(targets), "results": []}
    for r in targets:
        path = ROOT / r["source_path"]
        lang = detect_lang(path)
        source = path.read_text(encoding="utf-8", errors="ignore")
        fixed, actions = repair(source, lang, path.stem)
        checks = {
            "html": len(re.findall(r"<html\b", fixed, re.I)),
            "head": len(re.findall(r"<head\b", fixed, re.I)),
            "body": len(re.findall(r"<body\b", fixed, re.I)),
            "main": len(re.findall(r"<main\b", fixed, re.I)),
            "article": len(re.findall(r"<article\b", fixed, re.I)),
            "canonical": len(re.findall(r'rel="canonical"', fixed)),
            "hreflang": len(re.findall(r'hreflang="[^"]+"', fixed)),
        }
        valid = (checks["html"] == checks["head"] == checks["main"] == checks["article"] == 1
                 and checks["body"] == 1 and checks["canonical"] == 1 and checks["hreflang"] == 4)
        wrote = False
        if args.apply and valid and fixed != source:
            dst = BACKUP / r["source_path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
            path.write_text(fixed, encoding="utf-8")
            wrote = True
        report["results"].append({
            "lang": lang, "slug": path.stem, "path": r["source_path"],
            "actions": actions, "checks": checks, "valid": valid, "wrote": wrote,
            "changed": fixed != source,
        })

    report["valid"] = sum(1 for x in report["results"] if x["valid"])
    report["written"] = sum(1 for x in report["results"] if x["wrote"])
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
