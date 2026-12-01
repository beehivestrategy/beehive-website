#!/usr/bin/env python3
"""Render a standalone post-conversion v9 report from the audit JSON."""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
d = json.loads((ROOT / "data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json").read_text(encoding="utf-8"))
s, rows = d["summary"], d["rows"]
fail = Counter(f for r in rows for f in r["failed"])
by = Counter((r["lang"], r["status"]) for r in rows)

cards = "".join(
    f'<div class="card"><span>{html.escape(k)}</span><strong>{v}</strong></div>'
    for k, v in (
        ("Articles", s["articles"]), ("PASS", s["pass"]), ("FAIL", s["fail"]),
        ("EN PASS", by[("en", "PASS")]), ("zh-CN PASS", by[("zh-cn", "PASS")]),
        ("zh-HK PASS", by[("zh-hk", "PASS")]),
    )
)
fc = "".join(f"<tr><td>{html.escape(k)}</td><td>{v}</td></tr>" for k, v in fail.most_common())
trs = []
for r in rows:
    if not r["failed"]:
        continue
    checks = ", ".join(r["failed"])
    trs.append(
        f'<tr data-lang="{r["lang"]}" data-status="{r["status"]}">'
        f'<td>{r["lang"]}</td><td>{r["date"]}</td>'
        f'<td><a href="{html.escape(r["local_url"])}" target="_blank">{html.escape(r["title"][:70])}</a></td>'
        f'<td>{r["size"]}/{r["band"]}</td><td>{r["status"]}</td>'
        f'<td>{html.escape(checks)}</td></tr>'
    )

doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>v9 conversion result · 2026-11-27</title>
<style>
:root{{--ink:#161616;--mut:#555;--line:#dde1e6;--bg:#f7f8fa;--blue:#0f62fe}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,sans-serif}}
main{{max-width:1400px;margin:auto;padding:28px 20px}}h1{{font-size:24px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}}
.card{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:12px}}
.card span{{display:block;color:var(--mut);font-size:12px}}.card strong{{font-size:22px}}
.panel{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:14px;margin-top:14px}}
table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;font-size:12px}}
th{{background:#eef2f7;position:sticky;top:0}}a{{color:var(--blue)}}
.note{{background:#fff8e6;border:1px solid #f0dca4;padding:10px;border-radius:6px}}
</style></head><body><main>
<h1>Article v9 shell conversion — result</h1>
<p class="note">Generated {html.escape(s['generated'])}. Legacy templates converted to the approved v9 shell across all three languages. Remaining items are content-layer (length), structural skeleton, and missing social-card assets — not template issues.</p>
<div class="cards">{cards}</div>
<div class="panel"><strong>Remaining failed checks</strong><table><tr><th>Check</th><th>Articles</th></tr>{fc}</table></div>
<h2>Remaining non-compliant articles ({len(trs)})</h2>
<table><tr><th>Lang</th><th>Date</th><th>Article</th><th>Length</th><th>Status</th><th>Failed checks</th></tr>{''.join(trs)}</table>
</main></body></html>"""

out = ROOT / "_previews/_article_v9_after_conversion_2026-11-27.html"
out.write_text(doc, encoding="utf-8")
print("wrote", out.relative_to(ROOT), "bytes", len(doc))
