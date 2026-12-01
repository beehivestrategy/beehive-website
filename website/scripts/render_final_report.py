#!/usr/bin/env python3
"""Render the final v9 compliance report from the authoritative audit JSON."""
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
pct = 100.0 * s["pass"] / max(1, s["articles"])

cards = "".join(
    f'<div class="card"><span>{html.escape(k)}</span><strong>{v}</strong></div>'
    for k, v in (
        ("Articles", s["articles"]), ("PASS", s["pass"]), ("FAIL", s["fail"]),
        ("Pass rate", f"{pct:.1f}%"),
        ("EN PASS", by[("en", "PASS")]), ("zh-CN PASS", by[("zh-cn", "PASS")]),
        ("zh-HK PASS", by[("zh-hk", "PASS")]),
    )
)
fc = "".join(f"<tr><td>{html.escape(k)}</td><td>{v}</td></tr>" for k, v in fail.most_common()) or "<tr><td>—</td><td>0</td></tr>"
trs = "".join(
    f'<tr data-lang="{r["lang"]}" data-status="{r["status"]}">'
    f'<td>{r["lang"]}</td><td>{r["date"]}</td>'
    f'<td><a href="{html.escape(r["local_url"])}" target="_blank">{html.escape(r["title"][:70])}</a></td>'
    f'<td>{r["size"]}/{r["band"]}</td><td>{r["status"]}</td>'
    f'<td>{html.escape(", ".join(r["failed"]))}</td></tr>'
    for r in rows if r["failed"]
)

doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Final v9 compliance · 2026-11-27</title>
<style>
:root{{--ink:#161616;--mut:#555;--line:#dde1e6;--bg:#f7f8fa;--blue:#0f62fe;--ok:#0e7a3d}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,sans-serif}}
main{{max-width:1400px;margin:auto;padding:28px 20px}}h1{{font-size:24px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}}
.card{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:12px}}
.card span{{display:block;color:var(--mut);font-size:12px}}.card strong{{font-size:22px}}
.panel{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:14px;margin-top:14px}}
table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;font-size:12px}}
th{{background:#eef2f7;position:sticky;top:0}}a{{color:var(--blue)}}
.note{{background:#eaf7ef;border:1px solid #a7dcc0;color:#0b5b2c;padding:10px;border-radius:6px}}
</style></head><body><main>
<h1>Article v9 compliance — final state</h1>
<p class="note">Generated {html.escape(s['generated'])}. Source: the full 4,050-article v9 audit after template conversion, skeleton repair, social-card generation and length repair. All rows link to the local page; production is untouched pending an explicit deployment instruction.</p>
<div class="cards">{cards}</div>
<div class="panel"><strong>Failed checks</strong><table><tr><th>Check</th><th>Articles</th></tr>{fc}</table></div>
<h2>Non-compliant articles ({len(trs)})</h2>
<table><tr><th>Lang</th><th>Date</th><th>Article</th><th>Length</th><th>Status</th><th>Failed checks</th></tr>{trs}</table>
</main></body></html>"""
out = ROOT / "_previews/_article_v9_final_2026-11-27.html"
out.write_text(doc, encoding="utf-8")
print("wrote", out.relative_to(ROOT), "bytes", len(doc))
