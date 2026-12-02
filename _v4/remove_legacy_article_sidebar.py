#!/usr/bin/env python3
"""Remove the legacy .toc-sidebar grid row from v9 article pages.

Old articles were converted to the v9 shell but kept a second sidebar inside
.ar-grid. With grid-template-columns: 230px 1fr that sidebar wraps into a new
row, leaving an empty right column. New v9 articles do not have this row.

The script also removes the stray second </article> left behind by the old
template. Idempotent; use --apply to write files.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import shutil
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASES = (
    ROOT / "website/blog/articles",
    ROOT / "website/zh-cn/blog/articles",
    ROOT / "website/zh-hk/blog/articles",
)
BACKUP_ROOT = ROOT / ".workbuddy/legacy_sidebar_backups"

ASIDE_START = re.compile(r'<aside class="toc-sidebar"[^>]*>')
DOUBLE_ARTICLE = re.compile(r"</article>\s*</article>")


def transform(text: str) -> tuple[str, bool, bool]:
    removed_aside = False
    removed_extra = False

    m = ASIDE_START.search(text)
    while m:
        # Match the closing tag at the same nesting depth (a few pages contain
        # a second legacy aside nested inside the first one).
        depth = 0
        end = None
        for tag in re.finditer(r"<aside\b|</aside>", text[m.end():]):
            if tag.group().startswith("</"):
                if depth == 0:
                    end = m.end() + tag.end()
                    break
                depth -= 1
            else:
                depth += 1
        if end is None:
            break
        text = text[:m.start()] + text[end:]
        removed_aside = True
        m = ASIDE_START.search(text, m.start())

    text2, n = DOUBLE_ARTICLE.subn("</article>", text)
    if n:
        text = text2
        removed_extra = True

    return text, removed_aside, removed_extra


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup_dir = BACKUP_ROOT / stamp
    changed = 0
    aside_count = 0
    extra_count = 0
    per_lang: dict[str, int] = {}

    for base in BASES:
        n_lang = 0
        for path in sorted(base.glob("*.html")):
            text = path.read_text(encoding="utf-8")
            out, had_aside, had_extra = transform(text)
            if out == text:
                continue
            n_lang += 1
            changed += 1
            aside_count += int(had_aside)
            extra_count += int(had_extra)
            if args.apply:
                dest = backup_dir / path.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
                path.write_text(out, encoding="utf-8")
        per_lang[str(base.relative_to(ROOT))] = n_lang

    print(f"mode={'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"files changed: {changed}")
    print(f"removed aside rows: {aside_count}")
    print(f"removed stray </article>: {extra_count}")
    for k, v in per_lang.items():
        print(f"  {k}: {v}")
    if args.apply:
        print(f"backup: {backup_dir}")


if __name__ == "__main__":
    main()
