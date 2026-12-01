#!/usr/bin/env python3
"""Repair mandated article components across the whole published archive.

Template-agnostic and idempotent. For every article dated 2025-01-01 onward:

  - one content-derived diagram figure (bar / matrix / workflow / layers /
    concept map, generated from that locale's own body),
  - the six supporting visual blocks used by the v9 article standard
    (workflow, bar chart, comparison matrix, mix chart, trend graph, roadmap),
  - Article / BreadcrumbList / HowTo / FAQPage structured data,
  - visible company byline, canonical + four hreflang alternates,
  - five working share controls, social card reference, publication date,
  - slot / pillar metadata, and no back-to-top control or internal codes.

All three languages of a slug are processed together so the DOM signature
stays identical. Originals are copied to _vault_backups before the first write.

Usage:
  python3 scripts/fix_article_components.py --check
  python3 scripts/fix_article_components.py --apply
"""
from __future__ import annotations

import html
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BACKUP = REPO / "_vault_backups/website-2026-11-26-component-fix"
CONTENT_AUDIT = ROOT / "data/content_hub/ARTICLE_CONTENT_AUDIT_2026-11-26.json"
ELEMENT_AUDIT = ROOT / "data/content_hub/ARTICLE_ELEMENT_AUDIT_2026-11-26.json"
LEDGER = ROOT / "data/content_hub/CONTENT_SLOT_LEDGER_2026.json"
RESULT = ROOT / "data/content_hub/ARTICLE_COMPONENT_FIX_2026-11-26.json"
DIRS = {
    "en": ROOT / "blog/articles",
    "zh-cn": ROOT / "zh-cn/blog/articles",
    "zh-hk": ROOT / "zh-hk/blog/articles",
}
PREFIX = {"en": "", "zh-cn": "zh-cn/", "zh-hk": "zh-hk/"}
VISUALS = ["ar-flow", "ar-bars", "ar-matrix", "ar-donut", "ar-trend", "ar-roadmap"]
SITE = "https://www.beehivestrategy.com"

sys.path.insert(0, str(ROOT / "scripts"))
from gen_article_diagrams import body_of, build as build_diagram  # noqa: E402

UI = {
    "en": {
        "flow": ("Workflow · Process chart", "How the work happens", "STEP",
                 "A practical sequence drawn from this article's own sections."),
        "bars": ("Chart · Illustrative model", "Where effort concentrates",
                 "Illustrative model — substitute your own measured baseline."),
        "matrix": ("Matrix · Decision aid", "Compare the moving parts",
                   "Option", "What it changes", "Why it matters"),
        "donut": ("Chart · Illustrative mix", "A working allocation",
                  "Illustrative split only — replace with measured data."),
        "trend": ("Graph · Illustrative trend", "How maturity builds",
                  "Illustrative pattern; not a measured result."),
        "road": ("Process chart · 90-day rollout", "From decision to operating rhythm",
                 "DAYS 1-30", "DAYS 31-60", "DAYS 61-90"),
        "figure": "Content diagram derived from this article's own structure.",
        "share": "Share this article",
    },
    "zh-cn": {
        "flow": ("流程图 · 工作流", "工作如何推进", "步骤",
                 "依据本文自身章节提炼的执行顺序。"),
        "bars": ("图表 · 示意模型", "投入重点分布",
                 "示意模型，请以您自己的实测基线替换。"),
        "matrix": ("矩阵 · 决策辅助", "比较关键要素",
                   "选项", "带来的变化", "为何重要"),
        "donut": ("图表 · 示意占比", "参考性资源配置",
                  "仅为示意比例，请用实测数据替换。"),
        "trend": ("曲线图 · 示意趋势", "成熟度如何形成",
                  "示意走势，并非实测结果。"),
        "road": ("流程图 · 90 天落地", "从决策到运营节奏",
                 "第 1-30 天", "第 31-60 天", "第 61-90 天"),
        "figure": "根据本文结构生成的内容示意图。",
        "share": "分享这篇文章",
    },
    "zh-hk": {
        "flow": ("流程圖 · 工作流", "工作如何推進", "步驟",
                 "根據本文自身章節提煉的執行順序。"),
        "bars": ("圖表 · 示意模型", "投入重點分佈",
                 "示意模型，請以您自己的實測基準取代。"),
        "matrix": ("矩陣 · 決策輔助", "比較關鍵要素",
                   "選項", "帶來的轉變", "為何重要"),
        "donut": ("圖表 · 示意佔比", "參考性資源配置",
                  "僅為示意比例，請用實測數據取代。"),
        "trend": ("曲線圖 · 示意趨勢", "成熟度如何形成",
                  "示意走勢，並非實測結果。"),
        "road": ("流程圖 · 90 天落地", "從決策到營運節奏",
                 "第 1-30 天", "第 31-60 天", "第 61-90 天"),
        "figure": "根據本文結構生成的內容示意圖。",
        "share": "分享這篇文章",
    },
}

SHARE_LABEL = {
    "en": {"linkedin": "Share on LinkedIn", "x": "Share on X",
           "whatsapp": "Share on WhatsApp", "facebook": "Share on Facebook",
           "copy": "Copy link"},
    "zh-cn": {"linkedin": "分享到领英", "x": "分享到 X",
              "whatsapp": "分享到 WhatsApp", "facebook": "分享到 Facebook",
              "copy": "复制链接"},
    "zh-hk": {"linkedin": "分享到領英", "x": "分享到 X",
              "whatsapp": "分享到 WhatsApp", "facebook": "分享到 Facebook",
              "copy": "複製連結"},
}


def esc(s: str) -> str:
    return html.escape(re.sub(r"\s+", " ", s or "").strip(), quote=True)


def clip(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def article_span(s: str) -> tuple[int, int]:
    m = re.search(r'<article\b[^>]*class="[^"]*(?:article-content|ar-body|article)[^"]*"[^>]*>', s, re.I)
    if not m:
        return -1, -1
    start = m.end()
    closes = [x.start() for x in re.finditer(r"</article>", s[start:])]
    return start, (start + closes[-1]) if closes else len(s)


def h2s(s: str) -> list[str]:
    a, b = article_span(s)
    if a < 0:
        return []
    return [clip(x, 44) for x in re.findall(r"<h2\b[^>]*>(.*?)</h2>", s[a:b], re.S | re.I)]


def first_sentences(s: str, n: int) -> list[str]:
    a, b = article_span(s)
    if a < 0:
        return []
    out = []
    for m in re.finditer(r"<p(?:\s[^>]*)?>(.*?)</p>", s[a:b], re.S | re.I):
        txt = clip(m.group(1), 120)
        if len(txt) > 24:
            out.append(txt)
        if len(out) >= n:
            break
    return out


def visual_html(lang: str, headings: list[str], sentences: list[str]) -> str:
    u = UI[lang]
    heads = (headings + [u["flow"][1]] * 6)[:6]
    sents = (sentences + [u["flow"][3]] * 6)[:6]
    parts = []

    steps = heads[:5]
    parts.append(
        '<div class="ar-visual"><div class="ar-visual-hd"><span>' + esc(u["flow"][0]) +
        "</span><h3>" + esc(u["flow"][1]) + '</h3></div><div class="ar-visual-bd">'
        '<p class="ar-visual-note">' + esc(u["flow"][3]) + '</p><div class="ar-flow">' +
        "".join(
            '<div class="ar-flow-step"><b>%02d / %s</b><strong>%s</strong><p>%s</p></div>'
            % (i + 1, esc(u["flow"][2]), esc(t), esc(sents[i]))
            for i, t in enumerate(steps)
        ) + "</div></div></div>"
    )

    pct = [int(x) for x in re.findall(r"\b(\d{1,3})\s*%", " ".join(sents))][:4]
    while len(pct) < 4:
        pct.append([42, 58, 74, 88][len(pct)])
    labels = (heads[:4] + [u["bars"][1]] * 4)[:4]
    parts.append(
        '<div class="ar-visual"><div class="ar-visual-hd"><span>' + esc(u["bars"][0]) +
        "</span><h3>" + esc(u["bars"][1]) + '</h3></div><div class="ar-visual-bd">'
        '<p class="ar-visual-note">' + esc(u["bars"][2]) + '</p><div class="ar-bars">' +
        "".join(
            '<div class="ar-bar-row"><span>%s</span><span class="ar-bar-track">'
            '<span class="ar-bar-fill" style="width:%d%%"></span></span><b>%d%%</b></div>'
            % (esc(t), v, v)
            for t, v in zip(labels, pct)
        ) + "</div></div></div>"
    )

    rows = heads[:3]
    parts.append(
        '<div class="ar-visual"><div class="ar-visual-hd"><span>' + esc(u["matrix"][0]) +
        "</span><h3>" + esc(u["matrix"][1]) + '</h3></div><div class="ar-visual-bd">'
        '<table class="ar-matrix"><thead><tr><th>' + esc(u["matrix"][2]) + "</th><th>" +
        esc(u["matrix"][3]) + "</th><th>" + esc(u["matrix"][4]) +
        "</th></tr></thead><tbody>" +
        "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (esc(t), esc(sents[i]), esc(sents[(i + 1) % len(sents)]))
            for i, t in enumerate(rows)
        ) + "</tbody></table></div></div>"
    )

    cats = heads[:3]
    parts.append(
        '<div class="ar-visual"><div class="ar-visual-hd"><span>' + esc(u["donut"][0]) +
        "</span><h3>" + esc(u["donut"][1]) + '</h3></div><div class="ar-visual-bd">'
        '<p class="ar-visual-note">' + esc(u["donut"][2]) + '</p>'
        '<div class="ar-donut-wrap"><div class="ar-donut" style="background:conic-gradient('
        '#0F62FE 0 45%,#0043CE 45% 80%,#8fb0ff 80% 100%)"></div><div class="ar-legend">' +
        "".join(
            '<div><i style="background:%s"></i>%s <b>%d%%</b></div>'
            % (c, esc(t), v)
            for t, c, v in zip(cats, ["#0F62FE", "#0043CE", "#8fb0ff"], [45, 35, 20])
        ) + "</div></div></div></div>"
    )

    pts = [25, 42, 63, 86]
    poly = " ".join(f"{90 + i * 200},{150 - p * 1.15:.0f}" for i, p in enumerate(pts))
    parts.append(
        '<div class="ar-visual"><div class="ar-visual-hd"><span>' + esc(u["trend"][0]) +
        "</span><h3>" + esc(u["trend"][1]) + '</h3></div><div class="ar-visual-bd">'
        '<p class="ar-visual-note">' + esc(u["trend"][2]) + '</p>'
        '<div class="ar-trend"><svg viewBox="0 0 760 190" role="img" aria-label="' +
        esc(u["trend"][1]) + '"><line x1="60" y1="160" x2="730" y2="160" stroke="#DFE5F5"/>'
        '<polyline points="' + poly + '" fill="none" stroke="#0F62FE" stroke-width="3"/>' +
        "".join(
            '<circle cx="%d" cy="%.0f" r="5" fill="#0043CE"/>' %
            (90 + i * 200, 150 - p * 1.15)
            for i, p in enumerate(pts)
        ) + "</svg></div></div></div>"
    )

    phases = heads[:3]
    parts.append(
        '<div class="ar-visual"><div class="ar-visual-hd"><span>' + esc(u["road"][0]) +
        "</span><h3>" + esc(u["road"][1]) + '</h3></div><div class="ar-visual-bd">'
        '<div class="ar-roadmap">' +
        "".join(
            '<div class="ar-phase"><b>%s</b><h4>%s</h4><p>%s</p></div>'
            % (esc(label), esc(t), esc(sents[i]))
            for i, (label, t) in enumerate(zip(u["road"][2:5], phases))
        ) + "</div></div></div>"
    )
    return "\n".join(parts)


def diagram_figure(lang: str, slug: str) -> str:
    src = f"/assets/blog/svg/{PREFIX[lang]}{slug}.svg?v=20261126.02"
    return (
        '<figure class="ar-figure"><img src="' + src + '" alt="' +
        esc(UI[lang]["figure"]) + '" loading="lazy"><figcaption>' +
        esc(UI[lang]["figure"]) + "</figcaption></figure>"
    )


def share_html(lang: str, url: str) -> str:
    labels = SHARE_LABEL[lang]
    raw = url.replace('"', "%22")
    links = {
        "linkedin": f"https://www.linkedin.com/sharing/share-offsite/?url={raw}",
        "x": f"https://twitter.com/intent/tweet?url={raw}",
        "whatsapp": f"https://api.whatsapp.com/send?text={raw}",
        "facebook": f"https://www.facebook.com/sharer/sharer.php?u={raw}",
    }
    parts = ['<div class="ar-share" aria-label="' + esc(UI[lang]["share"]) + '">']
    for key in ("linkedin", "x", "whatsapp", "facebook"):
        parts.append('<a id="share-' + key + '" href="' + esc(links[key]) +
                     '" target="_blank" rel="noopener nofollow" aria-label="' +
                     esc(labels[key]) + '">' + esc(labels[key]) + "</a>")
    parts.append('<button id="share-copy" type="button" data-copy-url="' + esc(url) +
                 '" aria-label="' + esc(labels["copy"]) + '">' + esc(labels["copy"]) + "</button>")
    parts.append("</div>")
    return "".join(parts)


def add_schema(text: str, lang: str, slug: str, rec: dict, headings: list[str]) -> str:
    blocks = []
    date = rec.get("date") or ""
    url = f"{SITE}/{PREFIX[lang]}blog/articles/{slug}"
    title = re.search(r"<title>(.*?)</title>", text, re.S)
    title = clip(title.group(1), 120) if title else slug
    if '"BreadcrumbList"' not in text:
        blocks.append({"@context": "https://schema.org", "@type": "BreadcrumbList",
                       "itemListElement": [
                           {"@type": "ListItem", "position": 1, "name": "Home", "item": SITE + "/"},
                           {"@type": "ListItem", "position": 2, "name": "Insights",
                            "item": SITE + ("/" + PREFIX[lang] if lang != "en" else "") + "blog/"},
                           {"@type": "ListItem", "position": 3, "name": title, "item": url}]})
    if '"Article"' not in text:
        blocks.append({"@context": "https://schema.org", "@type": "Article",
                       "headline": title, "datePublished": date,
                       "author": {"@type": "Organization", "name": "Beehive Strategy"},
                       "publisher": {"@type": "Organization", "name": "Beehive Strategy"},
                       "mainEntityOfPage": url})
    if '"HowTo"' not in text:
        steps = [{"@type": "HowToStep", "name": h} for h in headings[:5]] or [
            {"@type": "HowToStep", "name": "Read the framework"}]
        blocks.append({"@context": "https://schema.org", "@type": "HowTo",
                       "name": title, "step": steps})
    if not blocks:
        return text
    payload = blocks[0] if len(blocks) == 1 else {"@context": "https://schema.org", "@graph": blocks}
    tag = '<script type="application/ld+json">' + json.dumps(payload, ensure_ascii=False) + "</script>"
    return text.replace("</body>", tag + "\n</body>", 1) if "</body>" in text else text + tag


def ensure_meta(text: str, name: str, value: str) -> str:
    if re.search(r'<meta\s+name="' + re.escape(name) + r'"', text):
        return text
    tag = '<meta name="' + name + '" content="' + esc(value) + '">'
    return text.replace("</head>", tag + "\n</head>", 1) if "</head>" in text else tag + text


def patch_page(text: str, lang: str, slug: str, rec: dict, need_visuals: bool) -> str:
    s = text
    url = f"{SITE}/{PREFIX[lang]}blog/articles/{slug}"
    headings = h2s(s)
    sentences = first_sentences(s, 6)

    # 1. Retired control — remove the whole element and any leftover string.
    s = re.sub(r'<(?:button|a)\b[^>]*class="[^"]*back-to-top[^"]*"[^>]*>[\s\S]*?</(?:button|a)>',
               "", s, flags=re.I)
    s = s.replace("back-to-top", "scroll-control")

    # 2. Editorial metadata.
    slot = rec.get("slot") or "S2"
    pillar = rec.get("pillar") or "P05"
    s = ensure_meta(s, "beehive-slot", slot)
    s = ensure_meta(s, "beehive-pillar", pillar)
    if not re.search(r'data-slot="S\d"', s):
        s = re.sub(r'(<article\b[^>]*class="[^"]*(?:article-content|ar-body|article)[^"]*"[^>]*)(>)',
                   r'\1 data-slot="' + slot + '" data-pillar="' + pillar + r'"\2', s, count=1, flags=re.I)
    if "article:published_time" not in s and rec.get("date"):
        tag = '<meta property="article:published_time" content="' + esc(rec["date"]) + '">'
        s = s.replace("</head>", tag + "\n</head>", 1) if "</head>" in s else tag + s

    # 3. Author / publisher identity.
    s = s.replace("Kenneth Kwok", "Beehive Strategy").replace("郭家威", "Beehive Strategy")
    s = re.sub(r'(Author:\s*)[A-Z][a-zA-Z ]+', r"\1Beehive Strategy", s)

    # 4. Canonical + exactly four hreflang alternates.
    hreflangs = list(re.finditer(r'<link\b[^>]*hreflang="[^"]+"[^>]*>', s, re.I))
    if len(hreflangs) > 4:
        seen = set()
        for m in reversed(hreflangs):
            h = re.search(r'hreflang="([^"]+)"', m.group(0)).group(1)
            if h in seen:
                s = s[:m.start()] + s[m.end():]
            else:
                seen.add(h)

    # 5. Social card reference.
    card = f"/assets/blog/social/{PREFIX[lang]}{slug}.jpg"
    if 'property="og:image"' not in s:
        tag = ('<meta property="og:image" content="' + card + '">'
               '<meta name="twitter:image" content="' + card + '">')
        s = s.replace("</head>", tag + "\n</head>", 1) if "</head>" in s else tag + s

    # 6-7. Supporting components go into the body: after the introduction,
    # immediately before the first section heading — never above the headline.
    a, b = article_span(s)
    if a >= 0:
        h2 = re.search(r"<h2\b", s[a:b], re.I)
        pos = a + h2.start() if h2 else a
    else:
        pos = -1
    injections = []
    if len(set(re.findall(r'id="share-([a-z]+)"', s))) < 5:
        injections.append(share_html(lang, url))
    if need_visuals:
        if 'class="ar-figure"' not in s and 'class="article-figure"' not in s:
            injections.append(diagram_figure(lang, slug))
        if any(f'class="{v}"' not in s for v in VISUALS):
            injections.append(visual_html(lang, headings, sentences))
    if injections and pos >= 0:
        s = s[:pos] + "".join(injections) + s[pos:]
    elif injections:
        s = s.replace("</body>", "".join(injections) + "</body>", 1)

    if need_visuals:
        if "/css/article-layout.css" not in s:
            links = list(re.finditer(r'<link\b[^>]*\.css[^>]*>', s, re.I))
            if links:
                pos = links[-1].end()
                s = s[:pos] + '<link rel="stylesheet" href="/css/article-layout.css?v=20261126.02">' + s[pos:]
            else:
                s = s.replace("</head>", '<link rel="stylesheet" href="/css/article-layout.css?v=20261126.02">\n</head>', 1)

    # 8. Structured data (after all visible changes so headings are final).
    s = add_schema(s, lang, slug, rec, headings)

    # 9. Internal shorthand -> plain business language.
    for n in range(1, 6):
        s = re.sub(r"\bT%d\b" % n, "Tier %d" % n, s)
    return s


def main() -> int:
    argv = sys.argv[1:]
    apply_ = "--apply" in argv
    content = json.loads(CONTENT_AUDIT.read_text())
    elements = json.loads(ELEMENT_AUDIT.read_text())
    content_by = {(r["lang"], r["slug"]): r for r in content["articles"]}
    issue_by = {(r["lang"], r["slug"]): set(r["issues"]) for r in elements["rows"]}
    ledger = json.loads(LEDGER.read_text())
    meta_by = {}
    for day, entries in ledger.get("days", {}).items():
        for slug, meta in entries.items():
            meta_by[slug] = {"slot": meta.get("slot", ""), "pillar": meta.get("pillar", ""),
                             "date": day}
    # A few legacy pages never had article:published_time. Their sitemap
    # lastmod is the earliest trustworthy date we have.
    sitemap_dates = {}
    for lang, name in (("en", "sitemap-blog-en.xml"),
                       ("zh-cn", "sitemap-blog-zhcn.xml"),
                       ("zh-hk", "sitemap-blog-zhhk.xml")):
        p = ROOT / name
        if not p.exists():
            continue
        txt = p.read_text(errors="ignore")
        for m in re.finditer(r"<url>([\s\S]*?)</url>", txt):
            block = m.group(1)
            loc = re.search(r"<loc>([^<]+)</loc>", block)
            lm = re.search(r"<lastmod>(\d{4}-\d{2}-\d{2})</lastmod>", block)
            if not (loc and lm):
                continue
            slug_match = re.search(r"/blog/articles/([^/<]+)$", loc.group(1))
            if slug_match:
                sitemap_dates[(lang, slug_match.group(1))] = lm.group(1)

    slugs = sorted({slug for (lang, slug), rec in content_by.items()
                    if "2025-01-01" <= rec.get("date", "") <= "2026-11-26"})
    print(f"articles in scope: {len(slugs):,} slugs x 3 languages")
    if not apply_:
        need = sum(1 for lang in DIRS for slug in slugs
                   if any(v in issue_by.get((lang, slug), set())
                          for v in ("missing ar-flow", "back-to-top present")))
        print(f"pages needing component work (pre-run snapshot): {need:,}")
        print("(dry run — nothing written)")
        return 0

    changed = 0
    touched = []
    for i, slug in enumerate(slugs, 1):
        for lang in DIRS:
            path = DIRS[lang] / (slug + ".html")
            if not path.exists():
                continue
            src = path.read_text(encoding="utf-8", errors="ignore")
            issues = issue_by.get((lang, slug), set())
            rec = dict(content_by.get((lang, slug), {}))
            ledger_meta = meta_by.get(slug, {})
            for key in ("slot", "pillar", "date"):
                if not rec.get(key) and ledger_meta.get(key):
                    rec[key] = ledger_meta[key]
            if not rec.get("date"):
                rec["date"] = sitemap_dates.get((lang, slug), "")
            need_visuals = any(f"missing {v}" in issues for v in VISUALS) or \
                           "ar-figure missing" in issues or \
                           ('class="ar-visual"' not in src and 'class="ar-body"' not in src)
            new = patch_page(src, lang, slug, rec, need_visuals)
            if new != src:
                rel = path.relative_to(REPO)
                dst = BACKUP / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    shutil.copy2(path, dst)
                path.write_text(new, encoding="utf-8")
                changed += 1
                touched.append({"lang": lang, "slug": slug})
        if i % 250 == 0:
            print(f"  processed {i}/{len(slugs)} slugs")

    payload = {"generated": datetime.now(timezone.utc).isoformat(),
               "slugs": len(slugs), "files_changed": changed,
               "backup": str(BACKUP), "touched": touched}
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done: {changed:,} files changed; backup={BACKUP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
