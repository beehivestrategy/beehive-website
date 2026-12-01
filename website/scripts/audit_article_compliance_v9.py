#!/usr/bin/env python3
"""Audit every article against the confirmed v9 gate and the v9 trilingual sample.

Confirmed with Kenneth on 2026-11-27 (see Obsidian requirements register):
  - length: EN 2,000-3,000 words; zh-CN / zh-HK 3,500-5,000 CJK characters
  - sample: website/_previews/_preview_article_v9_{en,zh_cn,zh_hk}.html
  - review links: local staged preview + public canonical URL
  - machine-checkable rules get PASS/FAIL; the remaining depth rules are listed
    as manual review with evidence counts, never silently passed

Outputs:
  data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json
  data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.csv
  _previews/_article_v9_compliance_audit_2026-11-27.html
"""
from __future__ import annotations

import csv
import html
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_article_content import (  # noqa: E402
    CJK_RE, DATE_RE, PILLAR_RE, SLOT_RE, TITLE_RE, WORD_RE,
    article_block, clean_block,
)
from qa_rebuild import SIMPLIFIED_ONLY  # noqa: E402

LANGS = {"en": ROOT / "blog/articles", "zh-cn": ROOT / "zh-cn/blog/articles",
         "zh-hk": ROOT / "zh-hk/blog/articles"}
SVG_PREFIX = {"en": "", "zh-cn": "zh-cn/", "zh-hk": "zh-hk/"}
VISUALS = ("ar-flow", "ar-bars", "ar-matrix", "ar-donut", "ar-trend", "ar-roadmap")
SHARE_IDS = ("share-linkedin", "share-x", "share-whatsapp", "share-facebook", "share-copy")
SCHEMAS = ("Article", "BreadcrumbList", "HowTo", "FAQPage")
BANNED_PRICE = ("HK$88", "HK$4,880", "HK$15,000", "HKD 15,000", "HK$3,888",
                "HK$4,800", "HK$25,000", "HK$68,000")
CODE_RE = re.compile(r"\b(?:T[1-5]|RK\d|PF\d)\b")
PRICE_JSON_RE = re.compile(r'"price"\s*:\s*"?\d[\d.]*"?')
LOCAL_BASE = "http://127.0.0.1:8099/"
SAMPLE_LINKS = {
    "en": "http://127.0.0.1:8099/_previews/_preview_article_v9_en.html",
    "zh-cn": "http://127.0.0.1:8099/_previews/_preview_article_v9_zh_cn.html",
    "zh-hk": "http://127.0.0.1:8099/_previews/_preview_article_v9_zh_hk.html",
}

CHECK_LABELS = {
    "length": "Length inside v9 band",
    "language": "Body in the correct language",
    "shell": "Approved ar-body shell",
    "answer": "Answer-first GEO block",
    "takeaways": "Key takeaways block",
    "visuals": "Six in-body visual blocks",
    "diagram": "Content diagram figure + SVG file",
    "social_card": "og:image social-card file exists",
    "schemas": "Four JSON-LD schema types",
    "author": "Beehive Strategy author, no personal byline",
    "shares": "Five share controls",
    "inline_cta": "Inline lead CTA",
    "closing_paths": "Three-path closing block",
    "rail_cta": "Sidebar readiness CTA",
    "related": "Three related articles",
    "metadata": "Canonical + 4 hreflang + OG/Twitter image",
    "dates": "Published and modified dates",
    "slot_pillar": "Slot and pillar metadata",
    "skeleton": "One html/head/main/article; body explicit or HTML5-implicit",
    "clean_copy": "No section sign / internal codes / prices",
    "hk_script": "zh-HK free of simplified-only characters",
}
MANUAL_LABELS = {
    "answer_first": "Citable claim in first two sentences",
    "statistics": "At least 3 named statistics / dates / percentages",
    "question_h2": "Question-phrased H2s with the answer immediately after",
    "internal_links": "Internal links to related pillars",
    "modified_freshness": "dateModified refreshed for substantive edits",
    "illustrative_labels": "Donut / trend visuals explicitly labelled illustrative",
}


def meta_content(source: str, key: str) -> str:
    patterns = (
        r'<meta\s+[^>]*?(?:property|name)="' + re.escape(key) + r'"[^>]*?content="([^"]+)"',
        r'<meta\s+[^>]*?content="([^"]+)"[^>]*?(?:property|name)="' + re.escape(key) + r'"',
    )
    for pattern in patterns:
        m = re.search(pattern, source, re.I)
        if m:
            return html.unescape(m.group(1))
    return ""


def has_class(source: str, token: str) -> bool:
    return bool(re.search(r'class="[^"]*\b' + re.escape(token) + r'\b[^"]*"', source))


def url_exists(value: str) -> bool:
    if not value:
        return False
    path = urlparse(value).path.lstrip("/")
    return bool(path) and (ROOT / path).exists()


def related_count(source: str) -> int:
    best = 0
    for token in ("ar-related", "related-articles", "related-posts", "sidebar-related-list"):
        for m in re.finditer(r'class="[^"]*\b' + re.escape(token) + r'\b[^"]*"', source):
            chunk = source[m.start():m.start() + 9000]
            best = max(best, len(re.findall(r'href="[^"]*/blog/articles/', chunk)))
    return best


def audit_one(lang: str, path: Path) -> dict:
    source = path.read_text(encoding="utf-8", errors="ignore")
    article = article_block(source)
    text = clean_block(article)
    words = len(WORD_RE.findall(text))
    cjk = len(CJK_RE.findall(text))
    size = words if lang == "en" else cjk
    low, high = (2000, 3000) if lang == "en" else (3500, 5000)

    date = DATE_RE.search(source)
    title_m = TITLE_RE.search(source)
    title = html.unescape(title_m.group(1)).strip() if title_m else path.stem
    cm = (re.search(r'<link\s+[^>]*rel="canonical"[^>]*href="([^"]+)"', source, re.I)
          or re.search(r'<link\s+[^>]*href="([^"]+)"[^>]*rel="canonical"', source, re.I))
    canonical = html.unescape(cm.group(1)) if cm else ""
    if not canonical:
        canonical = f"https://www.beehivestrategy.com/{path.relative_to(ROOT).as_posix()[:-5]}"
    local = LOCAL_BASE + path.relative_to(ROOT).as_posix()

    share_set = set(re.findall(r'id="(share-[a-z]+)"', source))
    hreflangs = len(re.findall(r'hreflang="[^"]+"', source))
    figure_ok = has_class(source, "ar-figure") or has_class(source, "article-figure")
    svg = ROOT / "assets/blog/svg" / SVG_PREFIX[lang] / (path.stem + ".svg")
    skeleton = {tag: len(re.findall(r'<' + tag + r'\b', source))
                for tag in ("html", "head", "body", "main", "article")}
    plain = re.sub(r"<[^>]+>", " ", article)
    plain = re.sub(r"\s+", " ", html.unescape(plain))

    checks = {
        "length": low <= size <= high,
        "language": lang == "en" or not (cjk < 200 and words > 400),
        "shell": bool(re.search(r'<article[^>]*class="[^"]*\bar-body\b', source)),
        "answer": has_class(source, "ar-answer") or "answer target" in plain.lower()
                  or "In short" in article,
        "takeaways": has_class(source, "ar-takeaways") or "Key takeaways" in article
                     or "要点" in article,
        "visuals": all(has_class(source, token) for token in VISUALS),
        "diagram": figure_ok and svg.exists(),
        "social_card": url_exists(meta_content(source, "og:image")),
        "schemas": all('"' + s + '"' in source for s in SCHEMAS),
        "author": '"Beehive Strategy"' in source and not re.search(r"Kenneth Kwok|Author:\s*[A-Z]", source),
        "shares": all(sid in share_set for sid in SHARE_IDS),
        "inline_cta": has_class(source, "ar-lead-inline") or 'href="/contact"' in article,
        "closing_paths": (has_class(source, "ar-lead-end")
                          and len(re.findall(r'class="ar-path"', source)) >= 3)
                         or "Three ways to move forward" in article,
        "rail_cta": has_class(source, "ar-rail-cta") or 'href="/readiness"' in source,
        "related": related_count(source) >= 3,
        "metadata": 'rel="canonical"' in source and hreflangs == 4
                    and bool(meta_content(source, "og:image"))
                    and bool(meta_content(source, "twitter:image")),
        "dates": bool(date) and bool(meta_content(source, "article:modified_time")),
        "slot_pillar": bool(SLOT_RE.search(source)) and bool(PILLAR_RE.search(source)),
        "skeleton": (skeleton["html"] == 1 and skeleton["head"] == 1
                     and skeleton["main"] == 1 and skeleton["article"] == 1
                     and skeleton["body"] in (0, 1)),  # HTML5 allows an implicit body
        "clean_copy": ("§" not in plain and not CODE_RE.search(plain)
                       and not any(p in source for p in BANNED_PRICE)
                       and not PRICE_JSON_RE.search(source)),
        "hk_script": lang != "zh-hk" or not {
            c for c in source.replace("简体中文", "") if c in SIMPLIFIED_ONLY
        },
    }

    h2s = [re.sub(r"<[^>]+>", " ", h).strip() for h in
           re.findall(r"<h2\b[^>]*>(.*?)</h2>", article, re.S)]
    q_h2 = sum(bool(re.search(r"[?？]|\b(?:what|why|how|when|who|which|should|can|does|is|are|do)\b",
                              h, re.I)) for h in h2s)
    manual = {
        "answer_first": "manual",
        "statistics": f"{len(re.findall(r'\d+[.,]?\d*%?', text))} numeric tokens",
        "question_h2": f"{q_h2}/{len(h2s)} H2s phrased as questions",
        "internal_links": f"{len(re.findall(r'href=\"/', article))} internal links",
        "modified_freshness": meta_content(source, "article:modified_time") or "missing",
        "illustrative_labels": f"{source.count('class=\"ar-visual-note\"')} illustrative notes",
    }
    failed = [name for name, ok in checks.items() if not ok]
    return {
        "lang": lang,
        "slug": path.stem,
        "title": title[:180],
        "date": date.group(1) if date else "",
        "size": size,
        "band": f"{low}-{high}",
        "status": "PASS" if not failed else "FAIL",
        "failed": failed,
        "checks": checks,
        "manual": manual,
        "skeleton": skeleton,
        "local_url": local,
        "public_url": canonical,
        "source_path": path.relative_to(ROOT).as_posix(),
    }


def render_html(rows: list[dict], summary: dict) -> str:
    counts = Counter(r["status"] for r in rows)
    by_lang = Counter((r["lang"], r["status"]) for r in rows)
    failures = Counter(f for r in rows for f in r["failed"])
    summary_cards = "".join(
        f'<div class="card"><span>{html.escape(label)}</span><strong>{value}</strong></div>'
        for label, value in (
            ("Articles", len(rows)), ("PASS", counts["PASS"]), ("FAIL", counts["FAIL"]),
            ("EN FAIL", by_lang[("en", "FAIL")]), ("zh-CN FAIL", by_lang[("zh-cn", "FAIL")]),
            ("zh-HK FAIL", by_lang[("zh-hk", "FAIL")]),
        )
    )
    fail_rows = "".join(
        f"<tr><td>{html.escape(k)}</td><td>{v}</td></tr>"
        for k, v in failures.most_common()
    )
    sample_links = " · ".join(
        f'<a href="{html.escape(url)}" target="_blank">{html.escape(lang)} sample</a>'
        for lang, url in SAMPLE_LINKS.items()
    )
    trs = []
    for i, r in enumerate(rows, 1):
        chips = " ".join(f'<span class="chip">{html.escape(CHECK_LABELS.get(f, f))}</span>'
                         for f in r["failed"])
        manual = " · ".join(f"{html.escape(MANUAL_LABELS[k])}: {html.escape(str(v))}"
                            for k, v in r["manual"].items())
        trs.append(
            f'<tr data-lang="{r["lang"]}" data-status="{r["status"]}" '
            f'data-fail="{html.escape(" ".join(r["failed"]))}" '
            f'data-search="{html.escape((r["title"] + " " + r["slug"]).lower())}">'
            f'<td>{i}</td><td>{r["lang"]}</td><td>{r["date"]}</td>'
            f'<td><a href="{html.escape(r["local_url"])}" target="_blank">{html.escape(r["title"][:78])}</a>'
            f'<div class="slug">{html.escape(r["slug"])}</div></td>'
            f'<td class="num">{r["size"]} / {r["band"]}</td>'
            f'<td class="status {r["status"].lower()}">{r["status"]}</td>'
            f'<td>{chips}</td><td class="manual">{manual}</td>'
            f'<td><a href="{html.escape(r["local_url"])}" target="_blank">local</a> · '
            f'<a href="{html.escape(r["public_url"])}" target="_blank">public</a></td></tr>'
        )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Blog article compliance audit — v9 gate · 2026-11-27</title>
<style>
:root{{--ink:#161616;--muted:#525252;--line:#dde1e6;--bg:#f7f8fa;--panel:#fff;--blue:#0f62fe;--bad:#a2191f;--good:#0e6027}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
main{{max-width:1600px;margin:0 auto;padding:28px 20px 60px}}h1{{font-size:26px;margin:0 0 6px}}h2{{font-size:18px;margin:28px 0 10px}}
a{{color:var(--blue)}}.sub{{color:var(--muted);margin-bottom:18px}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px}}.card span{{display:block;color:var(--muted);font-size:12px}}.card strong{{font-size:22px}}
.panel{{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:14px;margin-top:14px}}
.controls{{display:flex;flex-wrap:wrap;gap:10px;align-items:center}}select,input{{padding:7px 9px;border:1px solid var(--line);border-radius:6px;background:#fff;color:var(--ink)}}
input{{min-width:280px}}table{{border-collapse:collapse;width:100%;background:var(--panel);font-size:12px}}th,td{{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}}
th{{position:sticky;top:0;background:#eef2f7;z-index:1}}tr:hover td{{background:#f5f8ff}}.slug{{color:var(--muted);font-size:11px}}
.num{{white-space:nowrap}}.status{{font-weight:700}}.status.pass{{color:var(--good)}}.status.fail{{color:var(--bad)}}
.chip{{display:inline-block;background:#fde8e8;color:#8b1319;border-radius:4px;padding:1px 5px;margin:0 3px 3px 0;font-size:11px}}
.manual{{color:var(--muted);max-width:360px}}code{{background:#eef2f7;padding:1px 4px;border-radius:3px}}
.note{{background:#fff8e6;border:1px solid #f0dca4;padding:10px 12px;border-radius:6px}}
</style></head><body><main>
<h1>Blog article compliance audit — confirmed v9 standard</h1>
<div class="sub">Generated {html.escape(summary['generated'])} · 4,050 articles · EN 2,000–3,000 words / zh-CN + zh-HK 3,500–5,000 CJK · approved sample: v9 trilingual previews</div>
<div class="cards">{summary_cards}</div>
<div class="panel"><strong>Approved sample</strong><div>{sample_links}</div>
<div class="note" style="margin-top:10px">Local links show the current staged files; public links point to the canonical production URL, which still serves the older deployed build until <code>DEPLOY-PROD</code>.</div></div>
<div class="panel"><strong>Failed checks by count</strong><table><thead><tr><th>Check</th><th>Articles</th></tr></thead><tbody>{fail_rows}</tbody></table></div>
<h2>Per-article review list</h2>
<div class="panel controls">
<select id="lang"><option value="">All languages</option><option value="en">EN</option><option value="zh-cn">zh-CN</option><option value="zh-hk">zh-HK</option></select>
<select id="status"><option value="">All status</option><option value="FAIL">Non-compliant only</option><option value="PASS">Compliant only</option></select>
<select id="check"><option value="">Any failed check</option>{''.join(f'<option value="{k}">{html.escape(v)}</option>' for k,v in CHECK_LABELS.items())}</select>
<input id="search" placeholder="Search title or slug"><span id="shown"></span>
</div>
<table><thead><tr><th>#</th><th>Lang</th><th>Date</th><th>Article</th><th>Length</th><th>Status</th><th>Failed checks</th><th>Manual review evidence</th><th>Links</th></tr></thead>
<tbody id="rows">{''.join(trs)}</tbody></table>
<script>
const rows=[...document.querySelectorAll('#rows tr')];
const lang=document.getElementById('lang'),status=document.getElementById('status'),check=document.getElementById('check'),search=document.getElementById('search'),shown=document.getElementById('shown');
function filter(){{let n=0;const l=lang.value,s=status.value,c=check.value,q=search.value.trim().toLowerCase();
rows.forEach(r=>{{const ok=(!l||r.dataset.lang===l)&&(!s||r.dataset.status===s)&&(!c||r.dataset.fail.split(' ').includes(c))&&(!q||r.dataset.search.includes(q));r.style.display=ok?'':'none';if(ok)n++;}});
shown.textContent=n+' of '+rows.length+' shown';}}
[lang,status,check,search].forEach(e=>e.addEventListener('input',filter));filter();
</script>
</main></body></html>"""


def main() -> int:
    rows = []
    for lang, folder in LANGS.items():
        for path in sorted(folder.glob("*.html")):
            rows.append(audit_one(lang, path))
    generated = datetime.now(timezone.utc).isoformat()
    summary = {
        "generated": generated,
        "sample": "website/_previews/_preview_article_v9_{en,zh_cn,zh_hk}.html",
        "length_bands": {"en": [2000, 3000], "zh-cn": [3500, 5000], "zh-hk": [3500, 5000]},
        "articles": len(rows),
        "pass": sum(r["status"] == "PASS" for r in rows),
        "fail": sum(r["status"] == "FAIL" for r in rows),
        "by_lang": {lang: {"pass": sum(r["lang"] == lang and r["status"] == "PASS" for r in rows),
                           "fail": sum(r["lang"] == lang and r["status"] == "FAIL" for r in rows)}
                    for lang in LANGS},
        "failed_checks": dict(Counter(f for r in rows for f in r["failed"]).most_common()),
    }
    out_dir = ROOT / "data/content_hub"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out_dir / "ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["lang", "date", "slug", "title", "size", "band", "status", "failed_checks",
                    "local_url", "public_url", "source_path"])
        for r in rows:
            w.writerow([r["lang"], r["date"], r["slug"], r["title"], r["size"], r["band"],
                        r["status"], "|".join(r["failed"]), r["local_url"], r["public_url"],
                        r["source_path"]])
    with (out_dir / "ARTICLE_V9_NONCOMPLIANT_2026-11-27.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["lang", "date", "slug", "title", "size", "band", "failed_checks",
                    "local_url", "public_url", "source_path"])
        for r in rows:
            if r["status"] == "FAIL":
                w.writerow([r["lang"], r["date"], r["slug"], r["title"], r["size"], r["band"],
                            "|".join(r["failed"]), r["local_url"], r["public_url"],
                            r["source_path"]])
    report = ROOT / "_previews/_article_v9_compliance_audit_2026-11-27.html"
    report.write_text(render_html(rows, summary), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("HTML:", report.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
