#!/usr/bin/env python3
"""Instrument the core marketing pages with the GTM container.

Problem: GTM-MFSTHW7 is present on all ~4,115 article pages but absent from
most of the 17 core marketing pages in each language. Those pages are where
leads are actually captured (contact form, /readiness assessment), so GA4 sees
article traffic only and reports zero key events.

This script is idempotent, dry-run by default, and backs up every file it
touches to .workbuddy/gtm_instrumentation_backups/<date>/<lang>/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "website"
GTM_ID = "GTM-MFSTHW7"

HEAD_SNIPPET = (
    "<script>(function(w,d,s,l,i){w[l]=w[l]||[];w[l].push({'gtm.start':"
    "new Date().getTime(),event:'gtm.js'});var f=d.getElementsByTagName(s)[0],"
    "j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;"
    "j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;"
    "f.parentNode.insertBefore(j,f);})"
    f"(window,document,'script','dataLayer','{GTM_ID}');</script>"
)

NOSCRIPT = (
    f'<noscript><iframe src="https://www.googletagmanager.com/ns.html?id={GTM_ID}" '
    'height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>'
)

# Public core pages that carry the conversion path. Pages that already ship the
# container (security / credentials / solution) are handled by the idempotency
# guard, so listing them is harmless.
CORE_PAGES = [
    "index.html",
    "about.html",
    "what-we-do.html",
    "how-we-work.html",
    "proof.html",
    "partners.html",
    "guides.html",
    "contact.html",
    "readiness.html",
    "blog.html",
    "training.html",
    "security.html",
    "credentials.html",
    "solution.html",
    "news/index.html",
    "news/enterprise-ai-readiness-five-break-points.html",
    "news/free-ai-readiness-self-assessment-live.html",
]

LANGS = {"en": "", "zh-cn": "zh-cn/", "zh-hk": "zh-hk/"}

CHARSET_RE = re.compile(r'(<meta\s+charset=["\']?UTF-8["\']?\s*/?>)', re.I)
HEAD_RE = re.compile(r"<head[^>]*>", re.I)
BODY_RE = re.compile(r"<body[^>]*>", re.I)


def inject(text: str) -> tuple[str, list[str]]:
    """Return (new_text, actions). actions is empty when nothing changed."""
    actions: list[str] = []

    if GTM_ID in text:
        return text, actions

    # 1) Head snippet, as high as possible.
    m = CHARSET_RE.search(text)
    if m:
        text = text[: m.end()] + "\n    " + HEAD_SNIPPET + text[m.end() :]
        actions.append("head:after-charset")
    else:
        m = HEAD_RE.search(text)
        if not m:
            return text, actions
        text = text[: m.end()] + "\n    " + HEAD_SNIPPET + text[m.end() :]
        actions.append("head:after-head")

    # 2) noscript fallback right after <body>.
    m = BODY_RE.search(text)
    if m:
        text = text[: m.end()] + "\n" + NOSCRIPT + text[m.end() :]
        actions.append("body:noscript")

    return text, actions


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    args = ap.parse_args()

    stamp = dt.date.today().isoformat()
    backup_root = ROOT / ".workbuddy" / "gtm_instrumentation_backups" / stamp

    changed = 0
    skipped = 0
    missing = 0
    for lang, prefix in LANGS.items():
        for rel in CORE_PAGES:
            path = SITE / prefix / rel
            if not path.exists():
                missing += 1
                continue
            src = path.read_text(encoding="utf-8")
            out, actions = inject(src)
            if not actions:
                skipped += 1
                continue
            changed += 1
            print(f"  {'+':1s} {prefix + rel:58s} {','.join(actions)}")
            if args.apply:
                dest = backup_root / lang / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
                path.write_text(out, encoding="utf-8")

    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(
        f"\n{mode}: changed={changed} already_ok={skipped} missing={missing} "
        f"targets={len(LANGS) * len(CORE_PAGES)}"
    )
    if args.apply and changed:
        print(f"backups: {backup_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
