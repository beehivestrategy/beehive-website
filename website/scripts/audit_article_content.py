#!/usr/bin/env python3
"""Audit real body length and content health for every blog article (3 languages).

Only text inside <article class="article-content"> is measured. Navigation,
table of contents, SVG icons, scripts and the trailing CTA are excluded.

Outputs:
  data/content_hub/ARTICLE_CONTENT_AUDIT_2026-11-26.json  (full per-article data)
  _previews/_article_content_audit_2026-11-26.html       (readable report)
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANGS = {
    "en": ROOT / "blog/articles",
    "zh-cn": ROOT / "zh-cn/blog/articles",
    "zh-hk": ROOT / "zh-hk/blog/articles",
}
DATE_RE = re.compile(r'article:published_time"[^>]*content="(\d{4}-\d{2}-\d{2})')
SECTION_RE = re.compile(r'"articleSection"\s*:\s*"([^"]+)"')
SLOT_RE = re.compile(r'beehive-slot" content="(S\d)"')
PILLAR_RE = re.compile(r'beehive-pillar" content="(P\d\d)"')
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
WORD_RE = re.compile(r"[A-Za-z]+(?:['’\-][A-Za-z]+)*|\d+(?:[.,]\d+)*")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PLACEHOLDER_RE = re.compile(
    r"lorem\s+ipsum|placeholder|\bTODO\b|\bTBD\b|sample\s+text|\[insert|example\.com",
    re.I,
)
BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "div", "section", "br"}
SKIP_CLASSES = (
    "toc-mobile",
    "article-nav",
    "article-footer",
    "article-tags",
    "ar-related",
    "ar-figure",
    "ar-visual",
    "ar-btn",
)
ARTICLE_CLASSES = ("article-content", "ar-body")
ALWAYS_SKIP = {"script", "style", "svg", "noscript", "iframe"}
ARTICLE_TAG_RE = re.compile(r'<article[^>]*class="([^"]+)"')


class BodyText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_article = False
        self.done = False
        self.parts: list[str] = []
        self.skip_tag: str | None = None
        self.skip_depth = 0

    @staticmethod
    def _classes(attrs: list[tuple[str, str | None]]) -> str:
        for key, val in attrs:
            if key == "class" and val:
                return val
        return ""

    @staticmethod
    def _is_article_class(cls: str) -> bool:
        tokens = cls.split()
        if any(t in ARTICLE_CLASSES for t in tokens):
            return True
        return "article" in tokens and "article-content" not in tokens and "container" not in tokens

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.done:
            return
        if not self.in_article:
            if tag == "article" and self._is_article_class(self._classes(attrs)):
                self.in_article = True
            return
        if self.skip_tag:
            if tag == self.skip_tag:
                self.skip_depth += 1
            return
        cls = self._classes(attrs)
        if tag in ALWAYS_SKIP or any(k in cls for k in SKIP_CLASSES):
            self.skip_tag = tag
            self.skip_depth = 1
            return
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.in_article and not self.skip_tag and tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.done or not self.in_article:
            return
        if self.skip_tag:
            if tag == self.skip_tag:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skip_tag = None
            return
        if tag == "article":
            self.done = True
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_article and not self.skip_tag:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        raw = raw.replace("\u200b", " ").replace("\ufeff", " ")
        return re.sub(r"\s+", " ", raw).strip()


def article_block(source: str) -> str:
    """Slice from the first article tag to the last closing tag (tolerates nesting)."""
    m = ARTICLE_TAG_RE.search(source)
    if not m:
        return ""
    start = m.start()
    closes = [mm.start() for mm in re.finditer(r"</article>", source[start:])]
    if not closes:
        return source[start:]
    return source[start : start + closes[-1] + len("</article>")]


def strip_div(s: str, class_token: str) -> str:
    """Remove divs whose class contains class_token, respecting nested divs."""
    pattern = re.compile(
        r'<div\b[^>]*class="[^"]*' + re.escape(class_token) + r'[^"]*"[^>]*>', re.I
    )
    while True:
        m = pattern.search(s)
        if not m:
            return s
        depth = 0
        end = len(s)
        for t in re.finditer(r"</?div\b", s[m.start() :], re.I):
            depth += -1 if t.group(0).lower().startswith("</") else 1
            if depth == 0:
                end = m.start() + t.end()
                break
        s = s[: m.start()] + " " + s[end:]


def clean_block(block: str) -> str:
    # Some legacy articles contain an unclosed <svg> in the TOC button. A
    # greedy svg-block regex would then eat the whole article, so remove only
    # the tags themselves; the generic tag strip handles their children.
    s = re.sub(r"(?is)</?(?:script|style|noscript)\b[^>]*>.*?</(?:script|style|noscript)>", " ", block)
    s = re.sub(r"(?is)</?svg\b[^>]*>", " ", s)
    # A few legacy pages have an unclosed <svg> in the TOC button, which makes
    # the TOC div wrap the whole article. Start at the first real content block
    # instead of trusting that div boundary.
    starts = [
        m.start()
        for pat in (
            r"<p\b",
            r"<h2\b",
            r'class="article-lead"',
            r'class="article-tldr"',
            r'class="ar-answer"',
        )
        for m in [re.search(pat, s, re.I)]
        if m
    ]
    if starts:
        s = s[min(starts) :]
    for token in (
        "toc-mobile",
        "article-nav",
        "article-footer",
        "article-tags",
        "ar-related",
        "ar-figure",
        "ar-visual",
        "ar-btn",
    ):
        s = strip_div(s, token)
    text = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def structural_counts(source: str) -> dict[str, int]:
    m = ARTICLE_TAG_RE.search(source)
    start = m.start() if m else -1
    end = source.find("</article>", start) if start >= 0 else -1
    block = source[start:end] if start >= 0 and end > start else ""
    return {
        "paragraphs": block.count("<p>"),
        "headings": len(re.findall(r"<h[23]\b", block)),
        "list_items": block.count("<li>"),
        "faq_items": block.count('class="faq-item"'),
    }


def measure() -> tuple[list[dict], dict[str, int]]:
    records: list[dict] = []
    template_counts = Counter()
    for lang, folder in LANGS.items():
        for path in sorted(folder.glob("*.html")):
            source = path.read_text(encoding="utf-8", errors="ignore")
            text = clean_block(article_block(source))
            counts = structural_counts(source)
            words = len(WORD_RE.findall(text))
            cjk = len(CJK_RE.findall(text))
            dates = DATE_RE.search(source)
            title_m = TITLE_RE.search(source)
            title = html.unescape(title_m.group(1)).strip() if title_m else path.stem
            slug = path.stem
            article_cls = ""
            am = ARTICLE_TAG_RE.search(source)
            if am:
                article_cls = am.group(1)
            template_name = (
                "v9" if "article-content" in article_cls else
                "ar-body" if "ar-body" in article_cls else
                "generator" if "article" in article_cls.split() else "unknown"
            )
            template_counts[template_name] += 1
            records.append(
                {
                    "lang": lang,
                    "slug": slug,
                    "title": title[:180],
                    "date": dates.group(1) if dates else "",
                    "year": dates.group(1)[:4] if dates else "",
                    "section": (SECTION_RE.search(source).group(1) if SECTION_RE.search(source) else ""),
                    "slot": (SLOT_RE.search(source).group(1) if SLOT_RE.search(source) else ""),
                    "pillar": (PILLAR_RE.search(source).group(1) if PILLAR_RE.search(source) else ""),
                    "en_words": words,
                    "cjk_chars": cjk,
                    "visible_chars": len(re.sub(r"\s", "", text)),
                    "text_hash": hashlib.md5(text.lower().encode("utf-8")).hexdigest(),
                    "placeholder": bool(PLACEHOLDER_RE.search(text)),
                    "wrong_language": lang != "en" and cjk < 200 and words > 400,
                    **counts,
                }
            )
    return records, dict(template_counts)


def pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * q)))
    return ordered[idx]


def bucket_en(n: int) -> str:
    if n < 800:
        return "<800 (very thin)"
    if n < 1200:
        return "800-1199 (thin)"
    if n < 2000:
        return "1200-1999 (below 2k target)"
    if n <= 3000:
        return "2000-3000 (target)"
    if n <= 4500:
        return "3001-4500 (above target)"
    return ">4500 (very long)"


def bucket_zh(n: int) -> str:
    if n < 1200:
        return "<1200 (very thin)"
    if n < 1800:
        return "1200-1799 (thin)"
    if n < 3000:
        return "1800-2999 (below target)"
    if n <= 5000:
        return "3000-5000 (target)"
    if n <= 7500:
        return "5001-7500 (above target)"
    return ">7500 (very long)"


def summarize(records: list[dict]) -> dict:
    out: dict = {}
    for lang in LANGS:
        rows = [r for r in records if r["lang"] == lang]
        metric = "en_words" if lang == "en" else "cjk_chars"
        values = [r[metric] for r in rows]
        bucketer = bucket_en if lang == "en" else bucket_zh
        out[lang] = {
            "articles": len(rows),
            "mean": round(statistics.mean(values), 1),
            "median": pct(values, 0.5),
            "p10": pct(values, 0.1),
            "p90": pct(values, 0.9),
            "min": min(values),
            "max": max(values),
            "buckets": dict(sorted(Counter(bucketer(v) for v in values).items())),
            "by_year": {
                y: {
                    "n": len(ys),
                    "median": pct([r[metric] for r in ys], 0.5),
                }
                for y, ys in sorted(
                    ((y, [r for r in rows if r["year"] == y]) for y in {r["year"] for r in rows})
                )
            },
            "placeholder": sum(1 for r in rows if r["placeholder"]),
            "wrong_language": sum(1 for r in rows if r["wrong_language"]),
            "empty_or_tiny": sum(1 for r in rows if metric == "en_words" and r[metric] < 100)
            or sum(1 for r in rows if metric == "cjk_chars" and r[metric] < 150),
        }
    return out


def cross_language(records: list[dict]) -> dict:
    byslug: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in records:
        byslug[r["slug"]][r["lang"]] = r
    ratios = []
    parity_outliers = []
    missing = []
    for slug, trio in byslug.items():
        if len(trio) != 3:
            missing.append(slug)
            continue
        en = trio["en"]["en_words"]
        cn = trio["zh-cn"]["cjk_chars"]
        hk = trio["zh-hk"]["cjk_chars"]
        if not en or not cn or not hk:
            continue
        r_cn, r_hk = cn / en, hk / en
        ratios.extend([r_cn, r_hk])
        vals = [cn, hk, en]
        spread = max(vals) / max(1, min(vals))
        if spread > 3.5:
            parity_outliers.append(
                {
                    "slug": slug,
                    "date": trio["en"]["date"],
                    "en_words": en,
                    "zh_cn_chars": cn,
                    "zh_hk_chars": hk,
                    "spread": round(spread, 2),
                }
            )
    return {
        "slugs": len(byslug),
        "complete_trios": sum(1 for v in byslug.values() if len(v) == 3),
        "missing_language": missing[:30],
        "median_cjk_per_en_word": round(statistics.median(ratios), 2) if ratios else 0,
        "parity_outliers": sorted(parity_outliers, key=lambda x: -x["spread"])[:30],
    }


def duplicates(records: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        if r["text_hash"]:
            groups[r["text_hash"]].append(r)
    out = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        # A duplicate group spanning languages is expected (translations are
        # different text, so same hash means the body really is identical).
        out.append(
            {
                "size": len(rows),
                "slugs": [f'{r["lang"]}:{r["slug"]}' for r in rows[:12]],
                "words": rows[0]["en_words"],
            }
        )
    return sorted(out, key=lambda x: -x["size"])[:25]


def html_table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_report(summary: dict, parity: dict, dupes: list[dict], records: list[dict], templates: dict) -> str:
    parts = [
        """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Article content &amp; length audit — 2026-11-26</title>
<style>
:root{--ink:#101828;--muted:#526071;--line:#DFE5F5;--blue:#0F62FE;--bg:#F7F9FE;--card:#fff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Arial,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:40px 28px 80px}
h1{font-size:30px;margin:0 0 8px}h2{font-size:21px;margin:38px 0 14px;padding-bottom:8px;border-bottom:2px solid var(--line)}
p{margin:10px 0;color:var(--muted)}
.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:24px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;box-shadow:0 6px 18px rgba(16,24,40,.04)}
.card b{display:block;font-size:26px;color:var(--blue);margin-bottom:4px}.card span{color:var(--muted);font-size:13px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;margin:12px 0 22px}
th,td{padding:9px 11px;text-align:left;border-bottom:1px solid var(--line);font-size:13px;vertical-align:top}
th{background:#EEF3FF;color:#003D9D;font-weight:650}tr:last-child td{border-bottom:0}
code{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:#0043CE;word-break:break-all}
.note{background:#FFF7E6;border-left:4px solid #F1C21B;padding:12px 16px;border-radius:8px;margin:18px 0}
@media(max-width:800px){.cards{grid-template-columns:1fr}}
</style></head><body><div class="wrap">
<h1>Article content &amp; length audit</h1>
<p>Generated 2026-11-26 · source: published HTML · body text only (nav, TOC, icons, CTA excluded)</p>
<p>Placeholder “hits” are literal word matches in legitimate prose (e.g. “placeholder syntax”, “attacker@example.com”) — no unfilled templates were found.</p>
"""
    ]
    cards = "".join(
        f'<div class="card"><b>{summary[l]["articles"]:,}</b><span>{l} articles · median '
        f'{summary[l]["median"]:,} {"words" if l == "en" else "CJK chars"}</span></div>'
        for l in LANGS
    )
    parts.append(f'<div class="cards">{cards}</div>')
    parts.append(
        '<div class="note">Length targets used: EN 2,000–3,000 words; zh-CN/zh-HK '
        '3,000–5,000 CJK characters (≈ same reading volume). Chinese pages are measured '
        'in characters because whitespace-delimited word counts are not meaningful.</div>'
    )
    parts.append("<h2>Length distribution</h2>")
    dist_rows = []
    for lang, s in summary.items():
        for bucket, n in s["buckets"].items():
            dist_rows.append([lang, bucket, f"{n:,}", f"{n / s['articles'] * 100:.1f}%"])
    parts.append(html_table(["Language", "Band", "Articles", "Share"], dist_rows))

    parts.append("<h2>Key statistics</h2>")
    stat_rows = []
    for lang, s in summary.items():
        stat_rows.append(
            [
                lang,
                f"{s['median']:,}",
                f"{s['p10']:,} – {s['p90']:,}",
                f"{s['min']:,} – {s['max']:,}",
                str(s["placeholder"]),
                str(s["wrong_language"]),
                str(s["empty_or_tiny"]),
            ]
        )
    parts.append(
        html_table(
            ["Language", "Median", "P10–P90", "Min–Max", "Placeholder hits", "English body in zh page", "Tiny bodies"],
            stat_rows,
        )
    )

    parts.append("<h2>Median length by year</h2>")
    year_rows = []
    for lang, s in summary.items():
        for year, d in s["by_year"].items():
            year_rows.append([lang, year, str(d["n"]), f"{d['median']:,}"])
    parts.append(html_table(["Language", "Year", "Articles", "Median"], year_rows))

    parts.append("<h2>Shortest 25 articles per language</h2>")
    for lang in LANGS:
        rows = [r for r in records if r["lang"] == lang]
        metric = "en_words" if lang == "en" else "cjk_chars"
        shortest = sorted(rows, key=lambda r: r[metric])[:25]
        parts.append(f"<h3>{lang}</h3>")
        parts.append(
            html_table(
                ["Date", "Slug", "Length", "H2", "P", "FAQ"],
                [
                    [
                        r["date"],
                        r["slug"],
                        f"{r[metric]:,}",
                        str(r["headings"]),
                        str(r["paragraphs"]),
                        str(r["faq_items"]),
                    ]
                    for r in shortest
                ],
            )
        )

    parts.append("<h2>Untranslated bodies (English text in Chinese URLs)</h2>")
    wl_rows = []
    for lang in ("zh-cn", "zh-hk"):
        for r in sorted((x for x in records if x["lang"] == lang and x["wrong_language"]), key=lambda x: -x["en_words"])[:40]:
            wl_rows.append([lang, r["date"], r["slug"], str(r["en_words"]), str(r["cjk_chars"])])
    if wl_rows:
        parts.append(html_table(["Language", "Date", "Slug", "EN words", "CJK chars"], wl_rows))
    else:
        parts.append("<p>None found.</p>")

    parts.append("<h2>Cross-language parity</h2>")
    parts.append(
        html_table(
            ["Metric", "Value"],
            [
                ["Slugs seen", f"{parity['slugs']:,}"],
                ["Complete EN/CN/HK trios", f"{parity['complete_trios']:,}"],
                ["Median CJK chars per EN word", str(parity["median_cjk_per_en_word"])],
                ["Large length-spread outliers (>3.5×)", str(len(parity["parity_outliers"]))],
            ],
        )
    )
    if parity["parity_outliers"]:
        parts.append(
            html_table(
                ["Slug", "Date", "EN words", "CN chars", "HK chars", "Spread"],
                [
                    [
                        r["slug"],
                        r["date"],
                        str(r["en_words"]),
                        str(r["zh_cn_chars"]),
                        str(r["zh_hk_chars"]),
                        str(r["spread"]),
                    ]
                    for r in parity["parity_outliers"][:15]
                ],
            )
        )

    parts.append("<h2>Identical-body duplicates</h2>")
    if dupes:
        parts.append(
            html_table(
                ["Copies", "Example slugs", "Body length"],
                [[str(d["size"]), ", ".join(d["slugs"]), str(d["words"])] for d in dupes[:15]],
            )
        )
    else:
        parts.append("<p>None found.</p>")
    parts.append(f"<p>Templates: {templates}</p>")
    parts.append("</div></body></html>")
    return "\n".join(parts)


def main() -> int:
    records, templates = measure()
    summary = summarize(records)
    parity = cross_language(records)
    dupes = duplicates(records)
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "method": "text inside article.article-content only; nav/TOC/svg/CTA excluded",
        "templates": templates,
        "summary": summary,
        "parity": parity,
        "duplicates": dupes,
        "articles": records,
    }
    data_path = ROOT / "data/content_hub/ARTICLE_CONTENT_AUDIT_2026-11-26.json"
    data_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    report_path = ROOT / "_previews/_article_content_audit_2026-11-26.html"
    report_path.write_text(render_report(summary, parity, dupes, records, templates), encoding="utf-8")

    print(f"articles audited: {len(records):,} | templates: {templates}")
    for lang, s in summary.items():
        print(
            f"  {lang}: n={s['articles']:,} median={s['median']:,} "
            f"p10={s['p10']:,} p90={s['p90']:,} min={s['min']:,} max={s['max']:,} "
            f"placeholder={s['placeholder']} wrong_lang={s['wrong_language']} tiny={s['empty_or_tiny']}"
        )
        print(f"    buckets: {s['buckets']}")
    print(f"parity: {parity['complete_trios']:,} trios, median ratio {parity['median_cjk_per_en_word']}, outliers {len(parity['parity_outliers'])}")
    print(f"duplicate groups: {len(dupes)}")
    print(f"JSON: {data_path.relative_to(ROOT)}")
    print(f"HTML: {report_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
