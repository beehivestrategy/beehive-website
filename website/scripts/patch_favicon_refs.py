#!/usr/bin/env python3
"""Idempotently give every public page the current favicon set with a cache stamp.

Article pages historically had no icon links at all, and core pages carried an
older stamp, so browsers kept showing the previous mark. Only the <head> is
decoded and rewritten; the rest of the file is streamed unchanged.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parents[1]
STAMP = "20261204.02"
BACKUP = ROOT.parent / ".workbuddy/favicon_ref_backups/20261204"
LINKS = (
    '<link rel="icon" type="image/png" sizes="32x32" '
    f'href="/assets/images/favicon-32x32.png?v={STAMP}">\n'
    '<link rel="icon" type="image/png" sizes="16x16" '
    f'href="/assets/images/favicon-16x16.png?v={STAMP}">\n'
    '<link rel="icon" type="image/svg+xml" href="/favicon.svg?v=' + STAMP + '">'
)


def patch(path: pathlib.Path, apply: bool) -> bool:
    raw = path.read_bytes()
    cut = raw.find(b"</head>")
    if cut < 0:
        return False
    head = raw[:cut].decode("utf-8", errors="ignore")
    tail = raw[cut:]

    # Remove every existing icon link, then inject one canonical set.
    head_new = re.sub(r'\s*<link[^>]+rel="(?:icon|shortcut icon)"[^>]*>', "", head, flags=re.I)
    if "</head>" not in head_new:
        head_new = head_new.rstrip() + "\n" + LINKS + "\n"
    else:
        head_new = head_new.replace("</head>", LINKS + "\n</head>", 1)
    if head_new == head:
        return False
    if apply:
        dest = BACKUP / path.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        path.write_bytes(head_new.encode("utf-8") + tail)
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    changed = 0
    for path in sorted(ROOT.rglob("*.html")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(("_previews/", "node_modules/")):
            continue
        changed += patch(path, args.apply)
    print(f"{'APPLIED' if args.apply else 'DRY-RUN'} files={changed} stamp={STAMP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
