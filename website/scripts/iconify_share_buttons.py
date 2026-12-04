#!/usr/bin/env python3
"""Replace article share-button text with icon-only controls.

The v9 shell and 51 legacy articles both render share actions as text links
("LinkedIn", "X", "Copy link"). This normalises every article to the same
icon-only row while preserving the existing ids, hrefs, target/rel and
data-copy-* attributes so the share JS keeps working untouched.
"""

from __future__ import annotations

import argparse
import html
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKUP = ROOT.parent / ".workbuddy/share_icon_backups/20261204"
LANGS = ["blog/articles", "zh-cn/blog/articles", "zh-hk/blog/articles"]

ICONS = {
    "share-linkedin": (
        "LinkedIn",
        '<path fill="currentColor" d="M4.5 8.8h3.1V20H4.5zM6 3.6a1.8 1.8 0 1 1 0 3.6 1.8 1.8 0 0 1 0-3.6zM10.2 8.8h3v1.5c.5-.9 1.6-1.7 3.2-1.7 2.4 0 3.6 1.6 3.6 4.3V20h-3.1v-6.4c0-1.3-.5-2-1.6-2-1.1 0-1.8.7-1.8 2V20h-3.1z"/>',
    ),
    "share-x": (
        "X",
        '<path fill="currentColor" d="M4 3.5h4.1l4.2 5.7 4.8-5.7H20l-6.4 7.5L20.5 20h-4.1l-4.6-6.2L6.6 20H4l7-8.2z"/>',
    ),
    "share-whatsapp": (
        "WhatsApp",
        '<path fill="currentColor" d="M12 3a8.7 8.7 0 0 0-7.5 13.1L3.2 21l5-1.3A8.7 8.7 0 1 0 12 3zm0 1.9a6.8 6.8 0 0 1 0 13.6 6.8 6.8 0 0 1-3.5-1l-.5-.3-2.1.6.6-2-.3-.5A6.8 6.8 0 0 1 12 4.9z"/><path fill="currentColor" d="M9.1 7.9c.2-.4.4-.4.6-.4h.5c.2 0 .4 0 .6.4l.7 1.6c.1.2 0 .4-.1.5l-.5.6c-.1.1-.2.3-.1.5.3.6 1.3 1.7 2.3 2.2.2.1.4.1.5 0l.5-.5c.1-.2.3-.2.5-.1l1.5.7c.2.1.3.3.3.5s-.1 1.2-.6 1.6c-.5.5-1.2.8-2 .7-1.5-.2-3.4-1.2-4.7-2.7-1.1-1.3-1.9-3-2-4.2 0-.6.1-1.1.5-1.4z"/>',
    ),
    "share-facebook": (
        "Facebook",
        '<path fill="currentColor" d="M14.2 20v-7h2.4l.4-2.8h-2.8V8.4c0-.8.2-1.4 1.4-1.4h1.5V4.5c-.3 0-1.2-.1-2.2-.1-2.2 0-3.7 1.3-3.7 3.8v2.1H8.7V13h2.5v7z"/>',
    ),
    "share-copy": (
        "Copy link",
        '<path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" d="M10.6 13.4a4 4 0 0 0 5.7 0l2.1-2.1a4 4 0 0 0-5.7-5.7l-1.2 1.2"/><path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" d="M13.4 10.6a4 4 0 0 0-5.7 0l-2.1 2.1a4 4 0 0 0 5.7 5.7l1.2-1.2"/>',
    ),
}

BLOCK_RE = re.compile(r'<div class="ar-share"([^>]*)>([\s\S]*?)</div>')


def attr(tag: str, name: str, default: str = "") -> str:
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return html.unescape(m.group(1)) if m else default


def icon_block(container_attrs: str, inner: str) -> str:
    parts = []
    for key in ("share-linkedin", "share-x", "share-whatsapp", "share-facebook"):
        tag = re.search(rf'<a[^>]*id="{key}"[^>]*>', inner)
        href = attr(tag.group(0), "href", "#") if tag else "#"
        label = attr(tag.group(0), "aria-label", f"Share on {ICONS[key][0]}") if tag else f"Share on {ICONS[key][0]}"
        extra = ""
        if tag:
            for a in ("target", "rel"):
                v = attr(tag.group(0), a)
                if v:
                    extra += f' {a}="{v}"'
        parts.append(
            f'<a id="{key}" href="{href}"{extra} aria-label="{label}" title="{label}">'
            f'<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">{ICONS[key][1]}</svg></a>'
        )
    btn = re.search(r'<button[^>]*id="share-copy"[^>]*>', inner)
    battrs = ""
    if btn:
        for a in ("data-copy-msg", "data-copy-url", "data-copy-text"):
            v = attr(btn.group(0), a)
            if v:
                battrs += f' {a}="{v}"'
    label = attr(btn.group(0), "aria-label", "Copy link") if btn else "Copy link"
    parts.append(
        f'<button id="share-copy" type="button"{battrs} aria-label="{label}" title="{label}">'
        f'<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">{ICONS["share-copy"][1]}</svg></button>'
    )
    aria = attr("<div " + container_attrs + ">", "aria-label", "Share")
    return f'<div class="ar-share" aria-label="{aria}">' + "".join(parts) + "</div>"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    changed = files = 0
    for base in LANGS:
        for path in sorted((ROOT / base).glob("*.html")):
            src = path.read_text(encoding="utf-8")
            out, n = BLOCK_RE.subn(
                lambda m: icon_block(m.group(1), m.group(2)) if "share-linkedin" in m.group(2) else m.group(0),
                src,
            )
            if n == 0 or out == src:
                continue
            changed += n
            files += 1
            if args.apply:
                dest = BACKUP / path.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
                path.write_text(out, encoding="utf-8")
    print(f"{'APPLIED' if args.apply else 'DRY-RUN'} files={files} blocks={changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
