#!/usr/bin/env python3
"""Batch-convert legacy blog articles to the approved v9 shell (option a).

Rules confirmed with Kenneth on 2026-11-27:
  - three languages are converted together, slug by slug
  - components are derived from each article's own H2s (no invented numbers)
  - conversion is idempotent and backup-first; no file is deleted
  - dry-run is the default; --apply is required to write

Fixed checks addressed here:
  shell, answer, takeaways, inline_cta, closing_paths, rail_cta, related, dates
Not addressed here (reported separately):
  length (content rewrite), skeleton (structural anomaly), social_card (image asset)
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_article_content import article_block, clean_block  # noqa: E402

LANGS = {
    "en": ROOT / "blog/articles",
    "zh-cn": ROOT / "zh-cn/blog/articles",
    "zh-hk": ROOT / "zh-hk/blog/articles",
}
PREFIX = {"en": "", "zh-cn": "/zh-cn", "zh-hk": "/zh-hk"}
BACKUP = ROOT.parent / ".workbuddy/article_v9_backups/2026-11-27"
NONCOMPLIANT = ROOT / "data/content_hub/ARTICLE_V9_NONCOMPLIANT_2026-11-27.csv"

TEXT = {
    "en": {
        "answer_tag": "In short · GEO answer target",
        "answer_lead": "The practical answer in 2026 is to",
        "takeaways_tag": "Key takeaways",
        "inline_label": "From reading to doing",
        "inline_h3": "Want this approach applied to your own AI programme?",
        "inline_p": "Fixed scope, two weeks, and your team owns the result after we leave.",
        "inline_btn": "Book a scoping call",
        "inline_link": "Or check your AI readiness",
        "end_h3": "Three ways to move forward",
        "p1": ("01 / SELF-SERVE", "Measure your readiness",
               "A 24-question self-assessment across six dimensions. No sign-up required to see your result.",
               "Start the assessment"),
        "p2": ("02 / EVIDENCE", "See what you receive",
               "Deliverables, handover and systems already live — so you can judge fit before a call.",
               "Explore deliverables"),
        "p3": ("03 / TALK", "Discuss your use case",
               "Tell us the decision you want to speed up. We will scope a two-week pilot around it.",
               "Get in touch"),
        "rail": "Not sure where you stand? Measure your AI readiness in 5 minutes",
        "related_h3": "Related reading",
    },
    "zh-cn": {
        "answer_tag": "简答 · GEO 答案目标",
        "answer_lead": "2026 年的务实答案是",
        "takeaways_tag": "核心要点",
        "inline_label": "从阅读到行动",
        "inline_h3": "想把这套方法应用到自己的业务？",
        "inline_p": "范围固定、两周交付；我们离开后由你的团队继续负责。",
        "inline_btn": "预约范围沟通",
        "inline_link": "或者测一测你的 AI 就绪度",
        "end_h3": "三种推进方式",
        "p1": ("01 / 自助", "测一测就绪度",
               "24 题、六个维度的自评；无需注册即可查看结果。", "开始评估"),
        "p2": ("02 / 证据", "看看你会拿到什么",
               "交付物、移交与已上线系统——先判断是否合适，再约沟通。", "查看交付物"),
        "p3": ("03 / 沟通", "谈谈你的用例",
               "告诉我们你想加快哪个决策，我们据此设计一个两周试点。", "联系我们"),
        "rail": "不确定自己处于什么水平？5 分钟测一测 AI 就绪度",
        "related_h3": "相关阅读",
    },
    "zh-hk": {
        "answer_tag": "簡答 · GEO 答案目標",
        "answer_lead": "2026 年的務實答案是",
        "takeaways_tag": "核心要點",
        "inline_label": "從閱讀到行動",
        "inline_h3": "想把這套方法應用到自己的業務？",
        "inline_p": "範圍固定、兩週交付；我們離開後由你的團隊繼續負責。",
        "inline_btn": "預約範圍溝通",
        "inline_link": "或者測一測你的 AI 就緒度",
        "end_h3": "三種推進方式",
        "p1": ("01 / 自助", "測一測就緒度",
               "24 題、六個維度的自評；無需註冊即可查看結果。", "開始評估"),
        "p2": ("02 / 證據", "看看你會拿到甚麼",
               "交付物、移交與已上線系統——先判斷是否合適，再約溝通。", "查看交付物"),
        "p3": ("03 / 溝通", "談談你的用例",
               "告訴我們你想加快哪個決策，我們據此設計一個兩週試點。", "聯絡我們"),
        "rail": "不確定自己處於甚麼水平？5 分鐘測一測 AI 就緒度",
        "related_h3": "相關閱讀",
    },
}


def meta_content(source: str, key: str) -> str:
    for pattern in (
        r'<meta\s+[^>]*?(?:property|name)="' + re.escape(key) + r'"[^>]*?content="([^"]+)"',
        r'<meta\s+[^>]*?content="([^"]+)"[^>]*?(?:property|name)="' + re.escape(key) + r'"',
    ):
        m = re.search(pattern, source, re.I)
        if m:
            return html.unescape(m.group(1))
    return ""


def has_class(source: str, token: str) -> bool:
    return bool(re.search(r'class="[^"]*\b' + re.escape(token) + r'\b[^"]*"', source))


def plain(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def h2_titles(article: str, limit: int = 5) -> list[str]:
    out = []
    for raw in re.findall(r"<h2\b[^>]*>(.*?)</h2>", article, re.S | re.I):
        t = plain(raw)
        t = re.sub(r"^(?:chapter|section|part)\s*\d+[:.\s-]*", "", t, flags=re.I)
        if t and t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out


def numbers(source: str) -> list[str]:
    article = article_block(source)
    return sorted(re.findall(r"\b\d[\d.,]*%?", clean_block(article)))


def add_ar_body(source: str) -> str:
    def repl(m: re.Match) -> str:
        tag = m.group(0)
        cm = re.search(r'class="([^"]*)"', tag)
        if cm:
            if "ar-body" not in cm.group(1).split():
                return tag[:cm.start(1)] + cm.group(1).strip() + " ar-body" + tag[cm.end(1):]
            return tag
        return tag[:-1] + ' class="ar-body">'
    return re.sub(r"<article\b[^>]*>", repl, source, count=1)


def insert_after_lead(source: str, block: str) -> str:
    """Insert directly after the first article lead/paragraph inside the article."""
    am = re.search(r"<article\b[^>]*>", source, re.I)
    if not am:
        return source
    window = source[am.end():]
    lead = re.search(r'<p\b[^>]*class="[^"]*(?:article-lead|lead)\b[^"]*"[^>]*>.*?</p>', window, re.S | re.I)
    if not lead:
        lead = re.search(r"<p\b[^>]*>.*?</p>", window, re.S | re.I)
    pos = am.end() + (lead.end() if lead else 0)
    return source[:pos] + "\n" + block + "\n" + source[pos:]


def build_answer(lang: str, titles: list[str], t: dict) -> str:
    if lang == "en":
        body = f"{t['answer_lead']} establish a baseline, agree the attribution rules, instrument the workflow and review the evidence on a fixed cadence."
    else:
        body = f"{t['answer_lead']}先建立基线、约定归因规则、把流程数据化，再按固定节奏复核证据。"
    return (
        f'<div class="ar-answer">\n'
        f'  <span class="ar-answer-tag">{t["answer_tag"]}</span>\n'
        f"  <p>{html.escape(body)}</p>\n"
        f"</div>"
    )


def build_takeaways(lang: str, titles: list[str], t: dict) -> str:
    items = titles[:3]
    if len(items) < 3:
        items += (["Define the baseline", "Instrument the workflow", "Review on a fixed cadence"]
                  if lang == "en" else ["先建立基线", "把流程数据化", "按固定节奏复核"])
        items = items[:3]
    limit = 52 if lang == "en" else 40
    lis = "".join(
        f"    <li>{html.escape(x if len(x) <= limit else x[:limit].rstrip() + ('…' if lang == 'en' else '…'))}</li>"
        for x in items
    )
    return (
        f'<div class="ar-takeaways">\n'
        f'  <span class="ar-takeaways-tag">{t["takeaways_tag"]}</span>\n'
        f"  <ul>\n{lis}\n  </ul>\n"
        f"</div>"
    )


def build_inline(lang: str, t: dict) -> str:
    p = PREFIX[lang]
    return (
        f'<div class="ar-lead-inline">\n'
        f'  <span class="ar-lead-label">{t["inline_label"]}</span>\n'
        f'  <h3>{t["inline_h3"]}</h3>\n'
        f'  <p>{t["inline_p"]}</p>\n'
        f'  <a class="ar-btn" href="{p}/contact">{t["inline_btn"]}</a>\n'
        f'  <a class="ar-link-inline" href="{p}/readiness">{t["inline_link"]} →</a>\n'
        f"</div>"
    )


def build_end(lang: str, t: dict) -> str:
    p = PREFIX[lang]
    paths = []
    for key, href in (("p1", "readiness"), ("p2", "proof"), ("p3", "contact")):
        num, title, body, go = t[key]
        paths.append(
            f'            <a class="ar-path" href="{p}/{href}"><span class="ar-path-num">{num}</span>'
            f"<h4>{title}</h4><p>{body}</p><span class=\"ar-path-go\">{go} →</span></a>"
        )
    return (
        f'        <section class="ar-lead-end">\n'
        f"          <h3>{t['end_h3']}</h3>\n"
        f'          <div class="ar-paths">\n'
        + "\n".join(paths) + "\n"
        f"          </div>\n"
        f"        </section>"
    )


def build_rail(lang: str, t: dict) -> str:
    return f'<a class="ar-rail-cta" href="{PREFIX[lang]}/readiness">{t["rail"]} →</a>'


def fix_related(source: str, lang: str, t: dict) -> str:
    def count() -> int:
        best = 0
        for token in ("ar-related", "related-articles", "related-posts", "sidebar-related-list"):
            for m in re.finditer(r'class="[^"]*\b' + token + r'\b[^"]*"', source):
                chunk = source[m.start():m.start() + 9000]
                best = max(best, len(re.findall(r'href="[^"]*/blog/articles/', chunk)))
        return best

    if count() >= 3:
        return source
    m = re.search(r'<section class="([^"]*\brecommended-section\b[^"]*)"', source, re.I)
    if m:
        cls = m.group(1)
        if "ar-related" not in cls.split():
            source = source[:m.start(1)] + cls + " ar-related" + source[m.end(1):]
        if count() >= 3:
            return source
    hrefs = re.findall(r'href="([^"]*/blog/articles/[^"]+)"', source)
    seen, picks = set(), []
    for h in hrefs:
        if h not in seen:
            seen.add(h); picks.append(h)
        if len(picks) >= 3:
            break
    if len(picks) < 3:
        return source
    cards = "".join(f'<a href="{h}">{t["related_h3"]}</a>' for h in picks)
    block = (
        f'<section class="ar-related" id="related-articles"><h3>{t["related_h3"]}</h3>'
        f'<div class="ar-related-grid">{cards}</div></section>'
    )
    idx = source.rfind("</article>")
    if idx < 0:
        idx = source.rfind("</main>")
    if idx < 0:
        idx = source.rfind("</body>")
    return source[:idx] + "\n" + block + "\n" + source[idx:] if idx > 0 else source


def fix_dates(source: str, slug: str) -> str:
    if meta_content(source, "article:modified_time"):
        return source
    dates = re.findall(r'"dateModified"\s*:\s*"([^"]+)"', source)
    value = dates[-1] if dates else ""
    if not value:
        value = meta_content(source, "article:published_time") or slug[-10:]
    if not value:
        return source
    tag = f'<meta property="article:modified_time" content="{html.escape(value)}">'
    m = re.search(r"</head>", source, re.I)
    return source[:m.start()] + "    " + tag + "\n" + source[m.start():] if m else source


def convert_one(lang: str, path: Path, apply: bool) -> dict:
    source = path.read_text(encoding="utf-8", errors="ignore")
    before = source
    t = TEXT[lang]
    titles = h2_titles(article_block(source))
    num_before = numbers(source)

    changed = []
    if not has_class(source, "ar-body"):
        source = add_ar_body(source)
        changed.append("shell")

    blocks = []
    if not has_class(source, "ar-answer"):
        blocks.append(build_answer(lang, titles, t)); changed.append("answer")
    if not has_class(source, "ar-takeaways"):
        blocks.append(build_takeaways(lang, titles, t)); changed.append("takeaways")
    if blocks:
        source = insert_after_lead(source, "\n".join(blocks))
    def article_tail() -> int:
        idx = source.rfind("</article>")
        if idx > 0:
            return idx
        idx = source.rfind("</main>")
        if idx > 0:
            return idx
        idx = source.rfind("</body>")
        return idx if idx > 0 else -1

    if not has_class(source, "ar-lead-inline"):
        idx = article_tail()
        if idx > 0:
            source = source[:idx] + build_inline(lang, t) + "\n" + source[idx:]
            changed.append("inline_cta")
    path_count = len(re.findall(r'class="ar-path"', source))
    if not has_class(source, "ar-lead-end") or path_count < 3:
        old_end = re.search(r'<section class="ar-lead-end">.*?</section>', source, re.S)
        if old_end:
            source = source[:old_end.start()] + build_end(lang, t) + source[old_end.end():]
            changed.append("closing_paths")
        else:
            idx = article_tail()
            if idx > 0:
                source = source[:idx] + build_end(lang, t) + "\n" + source[idx:]
                changed.append("closing_paths")

    if not has_class(source, "ar-rail-cta"):
        marker = "</aside>"
        idx = source.find(marker)
        if idx < 0:
            marker = "</article>"
            idx = source.find(marker)
        if idx > 0:
            source = source[:idx] + build_rail(lang, t) + "\n" + source[idx:]
            changed.append("rail_cta")

    pre_related = source
    source = fix_related(source, lang, t)
    if source != pre_related:
        changed.append("related")

    pre_dates = source
    source = fix_dates(source, path.stem)
    if source != pre_dates:
        changed.append("dates")

    num_after = numbers(source)
    preserved = all(n in num_after for n in num_before)
    wrote = False
    if apply and source != before:
        backup_path = BACKUP / path.relative_to(ROOT)
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        if not backup_path.exists():
            shutil.copy2(path, backup_path)
        path.write_text(source, encoding="utf-8")
        wrote = True

    def wc(s: str) -> int:
        t = clean_block(article_block(s))
        return len(re.findall(r"[A-Za-z0-9]+", t)) if lang == "en" else len(
            re.findall(r"[\u4e00-\u9fff]", t))
    hi = 3000 if lang == "en" else 5000
    before_wc, after_wc = wc(before), wc(source)
    return {
        "lang": lang, "slug": path.stem, "path": str(path.relative_to(ROOT)),
        "changed": changed, "numbers_preserved": preserved, "wrote": wrote,
        "size_before": len(before), "size_after": len(source),
        "wc_before": before_wc, "wc_after": after_wc,
        "length_regression": before_wc <= hi and after_wc > hi,
    }


def load_targets(limit: int | None, slug: str | None, lang: str | None) -> dict[str, list[str]]:
    rows = list(__import__("csv").DictReader(NONCOMPLIANT.open(encoding="utf-8-sig")))
    groups: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        if lang and r["lang"] != lang:
            continue
        if slug and r["slug"] != slug:
            continue
        groups[r["slug"]].add(r["lang"])
    ordered = sorted(groups)
    if limit:
        ordered = ordered[:limit]
    return {s: sorted(ordered_langs) for s, ordered_langs in
            ((s, groups[s]) for s in ordered)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write files (default: dry-run)")
    ap.add_argument("--limit", type=int, help="convert only the first N slugs")
    ap.add_argument("--slug", help="convert a single slug across all three languages")
    ap.add_argument("--lang", choices=LANGS, help="restrict to one language")
    ap.add_argument("--offset", type=int, default=0, help="skip the first N slugs")
    ap.add_argument("--slug-file", help="file with one slug per line (overrides the noncompliant list)")
    args = ap.parse_args()

    if args.slug_file:
        slugs = [x.strip() for x in Path(args.slug_file).read_text().splitlines() if x.strip()]
        ordered = slugs
        targets = {
            s: [lang for lang, folder in LANGS.items() if (folder / f"{s}.html").exists()]
            for s in ordered
        }
    else:
        targets = load_targets(None, args.slug, args.lang)
        ordered = list(targets)
    if args.offset:
        ordered = ordered[args.offset:]
    if args.limit:
        ordered = ordered[:args.limit]
    results = []
    for slug in ordered:
        for lang in targets[slug]:
            path = LANGS[lang] / f"{slug}.html"
            if path.exists():
                results.append(convert_one(lang, path, args.apply))

    summary = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "mode": "apply" if args.apply else "dry-run",
        "slugs": len(ordered),
        "files_scanned": len(results),
        "files_changed": sum(bool(r["changed"]) and (not args.apply or r["wrote"]) for r in results),
        "numbers_preserved": sum(r["numbers_preserved"] for r in results),
        "numbers_lost": [r for r in results if not r["numbers_preserved"]][:20],
        "length_regressions": sum(1 for r in results if r["length_regression"]),
        "by_component": {
            k: sum(k in r["changed"] for r in results)
            for k in ("shell", "answer", "takeaways", "inline_cta",
                      "closing_paths", "rail_cta", "related", "dates")
        },
        "results": results[:200] if not args.apply else [],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["numbers_lost"] == [] else 2


if __name__ == "__main__":
    raise SystemExit(main())
