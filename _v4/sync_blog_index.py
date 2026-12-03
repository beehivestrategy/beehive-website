#!/usr/bin/env python3
"""Sync the complete blog index into the file that actually serves /blog.

Cloudflare Pages resolves /blog to website/blog.html before blog/index.html, so
the two drift apart whenever the index is regenerated. This copies the index,
keeps the GTM container (which the index template does not carry), and rewrites
relative card links to absolute paths so they resolve from /blog without a
trailing slash.
"""

from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "website"
GTM = "GTM-MFSTHW7"
STAMP = dt.date.today().isoformat()
BACKUP = ROOT.parent / ".workbuddy/blog_index_backups" / f"{STAMP}-sync"

LANGS = [
    ("en", SITE / "blog" / "index.html", SITE / "blog.html", "/blog/articles/"),
    ("zh-cn", SITE / "zh-cn" / "blog" / "index.html", SITE / "zh-cn" / "blog.html", "/zh-cn/blog/articles/"),
    ("zh-hk", SITE / "zh-hk" / "blog" / "index.html", SITE / "zh-hk" / "blog.html", "/zh-hk/blog/articles/"),
]

GTM_SNIPPET = (
    "<script>(function(w,d,s,l,i){w[l]=w[l]||[];w[l].push({'gtm.start':"
    "new Date().getTime(),event:'gtm.js'});var f=d.getElementsByTagName(s)[0],"
    "j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;"
    "j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;"
    f"f.parentNode.insertBefore(j,f);}})(window,document,'script','dataLayer','{GTM}');</script>"
)
NOSCRIPT = (
    f'<noscript><iframe src="https://www.googletagmanager.com/ns.html?id={GTM}" '
    'height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>'
)


def build(index_html: str, absolute_prefix: str) -> str:
    out = index_html.replace('href="articles/', f'href="{absolute_prefix}')
    if GTM not in out:
        m = re.search(r'(<meta\s+charset=["\']?UTF-8["\']?\s*/?>)', out, re.I)
        if m:
            out = out[: m.end()] + "\n    " + GTM_SNIPPET + out[m.end():]
        m = re.search(r"<body[^>]*>", out, re.I)
        if m:
            out = out[: m.end()] + "\n" + NOSCRIPT + out[m.end():]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    for lang, src, dst, prefix in LANGS:
        if not src.exists():
            print(f"  ! missing index: {src}")
            continue
        out = build(src.read_text(encoding="utf-8"), prefix)
        old = dst.read_text(encoding="utf-8") if dst.exists() else ""
        cards = len(re.findall(r'<article class="blog-card', out))
        absolute = out.count(f'href="{prefix}')
        relative = len(re.findall(r'href="articles/', out))
        print(f"  {lang:6s} cards={cards:5d} absolute_links={absolute:5d} relative_left={relative:3d} changed={out != old}")
        if args.apply:
            BACKUP.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                shutil.copy2(dst, BACKUP / f"{lang}-blog.html")
            dst.write_text(out, encoding="utf-8")

    print(f"\n{'APPLIED' if args.apply else 'DRY-RUN'}")
    if args.apply:
        print(f"backups: {BACKUP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
