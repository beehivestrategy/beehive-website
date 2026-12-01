#!/usr/bin/env python3
"""Rebuild a truncated zh-HK article body from its complete zh-CN sibling.

Only the article body text nodes are replaced, using OpenCC s2hk. The head,
canonical, hreflang, JSON-LD and component markup stay untouched. This follows
the project rule that zh-HK is derived from zh-CN.
"""
import html
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opencc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SLUG = "mcp-model-context-protocol-enterprise-ai-agents.html"
p_cn = ROOT / "zh-cn/blog/articles" / SLUG
p_hk = ROOT / "zh-hk/blog/articles" / SLUG


def body_span(text: str):
    m = re.search(r"<article\b[^>]*>.*?</article>", text, re.S | re.I)
    if not m:
        raise SystemExit("no <article> block")
    return m.start(), m.end()


def text_segments(block: str):
    out = []
    pos = 0
    for m in re.finditer(r"<[^>]+>", block):
        if m.start() > pos:
            out.append((pos, m.start()))
        pos = m.end()
    if pos < len(block):
        out.append((pos, len(block)))
    return out


def main() -> None:
    if not (p_cn.exists() and p_hk.exists()):
        raise SystemExit("missing source file")
    cc = opencc.OpenCC("s2hk")
    cn = p_cn.read_text(encoding="utf-8")
    hk = p_hk.read_text(encoding="utf-8")
    ca, cb = body_span(cn)
    ha, hb = body_span(hk)
    cnb, hkb = cn[ca:cb], hk[ha:hb]
    sc, sh = text_segments(cnb), text_segments(hkb)
    print("segments cn/hk:", len(sc), len(sh))
    if len(sc) != len(sh):
        raise SystemExit("segment count mismatch")

    out = hkb
    for (cs, ce), (hs, he) in reversed(list(zip(sc, sh))):
        if not hkb[hs:he].strip():
            continue
        out = out[:hs] + cc.convert(html.unescape(cnb[cs:ce])) + out[he:]
    new_hk = hk[:ha] + out + hk[hb:]

    keys = ['rel="canonical"', 'hreflang="zh-HK"', 'property="og:image"', '"@type": "Article"']
    for k in keys:
        if hk.count(k) != new_hk.count(k):
            raise SystemExit(f"guard failed: {k}")

    shutil.copy2(p_hk, Path("/tmp/hk_backup_pre_s2hk.html"))
    p_hk.write_text(new_hk, encoding="utf-8")
    print("written bytes:", len(new_hk))


if __name__ == "__main__":
    main()
