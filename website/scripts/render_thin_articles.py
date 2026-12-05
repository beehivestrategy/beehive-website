#!/usr/bin/env python3
"""Render thin-article payloads into full v9 pages (3 languages) + SVG + assets.

Payload source: /tmp/thin_payloads.json  (written by hand / by authoring pass)
Shape: {slug: {"payload": {...normalise() shape...}, ...}}

zh-HK is derived from zh-CN via OpenCC s2hk + house HK_FIX, matching the
documented convention (EN is the structural source of truth).

Usage:
  python3 scripts/render_thin_articles.py --dry-run
  python3 scripts/render_thin_articles.py --apply
  python3 scripts/render_thin_articles.py --apply --slug <slug>
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import rebuild_v9 as R  # noqa: E402

PAYLOADS = Path("/tmp/thin_payloads.json")
BACKUP = ROOT.parent / ".workbuddy/thin_article_backups/2026-12-01"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--slug")
    args = ap.parse_args()

    data = json.loads(PAYLOADS.read_text())
    slugs = [args.slug] if args.slug else list(data)

    from opencc import OpenCC
    conv = OpenCC("s2hk")

    for slug in slugs:
        item = data[slug]
        raw = item["payload"] if "payload" in item else item
        payloads = {"en": R.normalise(raw)}
        # zh-CN: payload may carry a sibling zh_cn block; else translate by hand later
        if "zh_cn" in item:
            payloads["zh-cn"] = R.normalise(item["zh_cn"])
        if "zh_hk" in item:
            payloads["zh-hk"] = R.normalise(item["zh_hk"])
        elif "zh-cn" in payloads:
            payloads["zh-hk"] = R.payload_to_hk(payloads["zh-cn"], conv)

        for lang in ("en", "zh-cn", "zh-hk"):
            if lang not in payloads:
                print(f"  {slug} [{lang}]: NO PAYLOAD (skipped)")
                continue
            payload = payloads[lang]
            # dateModified reflects the rebuild (content materially rewritten),
            # and must never precede the publish date. The publish date comes
            # from payload["published"] so each article keeps its own day.
            payload["modified"] = item.get("modified", "2026-12-02")
            p = R.DIRS[lang] / f"{slug}.html"
            iso = item.get("published", "2026-11-30")
            # EN diagram lives at the SVG root (audit + site convention);
            # zh variants live under their language folder.
            svg = R.SVG_DIR[lang] / f"{slug}.svg"
            if args.apply:
                BACKUP.mkdir(parents=True, exist_ok=True)
                if p.exists():
                    bak = BACKUP / p.relative_to(ROOT)
                    bak.parent.mkdir(parents=True, exist_ok=True)
                    if not bak.exists():
                        shutil.copy2(p, bak)
                R.render_svg_diagram(payload, lang, svg)
                if lang == "en":
                    R.render_svg_diagram(payload, lang, ROOT / "assets/blog/svg" / f"{slug}.svg")
                html_out = R.render_html(lang, slug, iso, payload, svg)
                # inject slot/pillar meta the audit requires
                slot = item.get("slot", "S3")
                pillar = item.get("pillar", "P03")
                if 'name="beehive-slot"' not in html_out:
                    html_out = html_out.replace(
                        '<meta name="viewport"',
                        f'<meta name="beehive-slot" content="{slot}">\n'
                        f'<meta name="beehive-pillar" content="{pillar}">\n'
                        '<meta name="viewport"', 1)
                p.write_text(html_out, encoding="utf-8")
            words = (R.count_en_words(R.body_text(payload)) if lang == "en"
                     else R.count_cjk(R.body_text(payload)))
            print(f"  {slug[:44]:44s} [{lang:6s}] words={words:5d}"
                  f"{'' if args.apply else '  (dry-run)'}")

    if args.apply:
        print("wrote pages + svg; social cards next: node scripts/render_social_cards.js --slugs ...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
