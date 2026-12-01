#!/usr/bin/env python3
"""Normalise zh-HK pages that contain Simplified-only characters.

Model-assisted copy can drift into Simplified Chinese. This pass converts only
text nodes (never tags/attributes) with OpenCC s2hk plus the house corrections
(户→戶, 门→門), preserving all markup, numbers and links.

Dry-run by default; --apply writes with backup.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import fix_article_length as fl  # noqa: E402
from qa_rebuild import SIMPLIFIED_ONLY  # noqa: E402

BACKUP = ROOT.parent / ".workbuddy/hk_script_backups/2026-11-27"


def convert_nodes(source: str) -> str:
    parts = re.split(r"(<[^>]+>)", source)
    for i, part in enumerate(parts):
        if i % 2 or not part.strip():
            continue
        value = html.unescape(part)
        converted = fl.CC.convert(value) if fl.CC else value
        for a, b in fl.HK_FIX.items():
            converted = converted.replace(a, b)
        parts[i] = html.escape(converted, quote=False)
    return "".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    report = {"mode": "apply" if args.apply else "dry-run", "targets": 0, "wrote": 0, "files": []}
    for p in sorted((ROOT / "zh-hk/blog/articles").glob("*.html")):
        s = p.read_text(encoding="utf-8", errors="ignore")
        cleaned = s.replace("简体中文", "")
        leaks = {c for c in cleaned if c in SIMPLIFIED_ONLY}
        if not leaks:
            continue
        report["targets"] += 1
        fixed = convert_nodes(s)
        remaining = {c for c in fixed if c in SIMPLIFIED_ONLY}
        if args.apply and not remaining:
            dst = BACKUP / p.relative_to(ROOT)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            p.write_text(fixed, encoding="utf-8")
            report["wrote"] += 1
        report["files"].append({"path": str(p.relative_to(ROOT)),
                                "leaks": "".join(sorted(leaks)),
                                "remaining": "".join(sorted(remaining))})
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
