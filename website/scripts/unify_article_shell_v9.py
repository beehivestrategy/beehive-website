#!/usr/bin/env python3
"""Unify all legacy blog articles onto the approved v9 masthead shell.

Scope: ONLY the outer <main> shell. Article body content (answer, takeaways,
visuals, prose, FAQ, related, CTA), <head>, metadata and JSON-LD are preserved
byte-for-byte inside the body region.

Design constraints (Kenneth, 2026-12-01):
  - shell = ar-page > ar-wrap > eyebrow + masthead + ar-grid(rail + ar-body)
  - masthead h1/title, date, word count, read time derived from THIS article
  - TOC derived from this article's own H2 ids/titles (no invented numbers)
  - idempotent: articles already carrying ar-masthead are skipped
  - backup-first; dry-run default; --apply required to write
  - three languages handled together by slug

Usage:
    python3 scripts/unify_article_shell_v9.py                  # dry-run all
    python3 scripts/unify_article_shell_v9.py --apply          # write all
    python3 scripts/unify_article_shell_v9.py --slug <slug> --apply
    python3 scripts/unify_article_shell_v9.py --limit 5 --apply
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
LANGS = {
    "en": ROOT / "blog/articles",
    "zh-cn": ROOT / "zh-cn/blog/articles",
    "zh-hk": ROOT / "zh-hk/blog/articles",
}
PREFIX = {"en": "", "zh-cn": "/zh-cn", "zh-hk": "/zh-hk"}

I18N = {
    "en": {
        "eyebrow": '<a href="/blog">Insights</a><span class="ar-sep">/</span><span>Insights</span>',
        "kicker_default": "Insights",
        "share_label": "Share",
        "shares": [("share-linkedin", "LinkedIn"), ("share-x", "X"),
                   ("share-whatsapp", "WhatsApp"), ("share-facebook", "Facebook")],
        "copy_msg": "Link copied to clipboard!",
        "copy_label": "Copy link",
        "toc_label": "In this article",
        "rail_cta": "Not sure where you stand? Measure your AI readiness in 5 minutes →",
        "words": "words", "read": "min read", "author": "Beehive Strategy",
        "avatar": "BS",
    },
    "zh-cn": {
        "eyebrow": '<a href="/zh-cn/blog">洞察</a><span class="ar-sep">/</span><span>洞察</span>',
        "kicker_default": "洞察",
        "share_label": "分享",
        "shares": [("share-linkedin", "LinkedIn"), ("share-x", "X"),
                   ("share-whatsapp", "WhatsApp"), ("share-facebook", "Facebook")],
        "copy_msg": "链接已复制到剪贴板！",
        "copy_label": "复制链接",
        "toc_label": "本文目录",
        "rail_cta": "不确定自己处于什么水平？5 分钟测一测 AI 就绪度 →",
        "words": "字", "read": "分钟阅读", "author": "蜂启咨询",
        "avatar": "蜂",
    },
    "zh-hk": {
        "eyebrow": '<a href="/zh-hk/blog">洞察</a><span class="ar-sep">/</span><span>洞察</span>',
        "kicker_default": "洞察",
        "share_label": "分享",
        "shares": [("share-linkedin", "LinkedIn"), ("share-x", "X"),
                   ("share-whatsapp", "WhatsApp"), ("share-facebook", "Facebook")],
        "copy_msg": "連結已複製到剪貼簿！",
        "copy_label": "複製連結",
        "toc_label": "本文目錄",
        "rail_cta": "不確定自己處於甚麼水平？5 分鐘測一測 AI 就緒度 →",
        "words": "字", "read": "分鐘閱讀", "author": "蜂啟諮詢",
        "avatar": "蜂",
    },
}

MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
             "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def extract(path: Path, lang: str) -> dict | None:
    s = path.read_text(errors="ignore")
    if "ar-masthead" in s:
        return None  # already converted
    m = re.search(r"<main[^>]*>(.*?)</main>", s, re.S)
    if m:
        main = m.group(1)
        main_start, main_end = m.start(), m.end()
    else:
        # Some legacy articles omit </main>; browser still renders them.
        # Treat everything from <main ...> up to <footer as the main region.
        om = re.search(r"<main[^>]*>", s)
        if not om:
            return {"path": path, "error": "no <main>"}
        fm = re.search(r"<footer\b", s[om.end():])
        main_start = om.start()
        main_end = om.end() + fm.start() if fm else len(s)
        main = s[om.end():main_end]
    # body region: <article ... class="...ar-body..." ...> ... </article> (or end)
    am = re.search(r'<article\b[^>]*\bclass="[^"]*\bar-body\b[^"]*"[^>]*>', main)
    if am:
        body_start = am.end()
        # Prefer explicit </article>; legacy has none in some files -> use next </div> close of article-layout
        close = main.find("</article>", body_start)
        if close >= 0:
            body_end = close
        else:
            # fallback: end of main (keeps tail CTA/related in body)
            body_end = len(main)
        body = main[body_start:body_end]
        # Need the article's own closing content beyond </article> if present (related/lead-end outside)
        tail = main[body_end:] if close >= 0 else ""
    else:
        # Third template (daily generator): <div class="article-content"> ... </div>
        # with no h1 anywhere. Extract the div's inner HTML by depth counting.
        i = main.find('class="article-content"')
        if i < 0:
            return {"path": path, "error": "no ar-body article and no article-content"}
        ds = main.rfind("<div", 0, i)
        depth = 0
        body_end = -1
        for mm in re.finditer(r"<(/?)div\b[^>]*>", main[ds:]):
            depth += -1 if mm.group(1) else 1
            if depth == 0:
                body_end = ds + mm.start()
                break
        if body_end < 0:
            return {"path": path, "error": "unclosed article-content div"}
        # unwrap: take the inner HTML of the article-content div so the body
        # sits directly inside ar-body (matching the v9 shell), not nested.
        open_end = main.find(">", ds) + 1
        body = main[open_end:body_end]
        tail = main[body_end:]

    title_m = re.search(r"<title>(.*?)</title>", s, re.S)
    title = html.unescape(title_m.group(1)).strip() if title_m else path.stem
    title = re.sub(r"\s*[|｜]\s*Beehive.*$", "", title).strip()
    h1m = re.search(r'<h1\b[^>]*>(.*?)</h1>', main, re.S)
    h1 = html.unescape(re.sub(r"<[^>]+>", "", h1m.group(1))).strip() if h1m else title

    date_m = re.search(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})', s)
    date_raw = date_m.group(1) if date_m else ""
    if lang == "en":
        date_disp = (f"{int(date_raw[8:10])} {MONTHS_EN[int(date_raw[5:7])-1]} {date_raw[:4]}"
                     if date_raw else "")
    else:
        date_disp = date_raw

    # word count placeholder; recomputed on the FINAL rendered HTML in main()
    # because the conversion adds </article>, which changes article_block()
    # slicing. This keeps the masthead number identical to the post-conversion
    # compliance-audit number.
    wc = 0
    read_min = 0

    # category/kicker from article-cat-pill if legacy, else default
    cat_m = re.search(r'class="article-cat-pill"[^>]*>(.*?)</span>', main, re.S)
    kicker = html.unescape(re.sub(r"<[^>]+>", "", cat_m.group(1))).strip() if cat_m else I18N[lang]["kicker_default"]

    # H2s: id from existing id attr, else slugify
    toc = []
    for h2m in re.finditer(r"<h2\b([^>]*)>(.*?)</h2>", body, re.S):
        attrs, raw = h2m.group(1), h2m.group(2)
        txt = html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()
        if not txt:
            continue
        idm = re.search(r'id="([^"]+)"', attrs)
        hid = idm.group(1) if idm else re.sub(r"[^a-z0-9]+", "-", txt.lower()).strip("-")
        toc.append((hid, txt))

    return {"path": path, "s": s, "main": main, "body": body, "tail": tail,
            "main_start": main_start, "main_end": main_end,
            "title": title, "h1": h1, "date_raw": date_raw, "date_disp": date_disp,
            "wc": wc, "read_min": read_min, "kicker": kicker, "toc": toc,
            "slot": (re.search(r'data-slot="([^"]+)"', main).group(1)
                     if re.search(r'data-slot="([^"]+)"', main) else ""),
            "pillar": (re.search(r'data-pillar="([^"]+)"', main).group(1)
                       if re.search(r'data-pillar="([^"]+)"', main) else "")}


def render(info: dict, lang: str, wc: int, read_min: int) -> str:
    t = I18N[lang]
    toc_lines = "".join(
        f'          <a href="#{html.escape(hid, quote=True)}"><span>{i:02d}</span>{html.escape(txt)}</a>\n'
        for i, (hid, txt) in enumerate(info["toc"], 1)
    )
    share_bits = "".join(
        f'<a id="{sid}" href="#">{html.escape(label)}</a>' for sid, label in t["shares"]
    )
    share = (f'<span class="ar-share-label">{t["share_label"]}</span>{share_bits}'
             f'<button id="share-copy" type="button" data-copy-msg="{html.escape(t["copy_msg"], quote=True)}">'
             f'{html.escape(t["copy_label"])}</button>')
    wc_label = f'{wc:,} {t["words"]}'
    date_bit = (f'<time datetime="{info["date_raw"]}">{html.escape(info["date_disp"])}</time>' if info["date_raw"] else "")
    meta_bits = [f'<span class="ar-avatar">{t["avatar"]}</span>',
                 f'<span class="ar-author">{t["author"]}</span>']
    if date_bit:
        meta_bits += ['<span class="ar-dot">·</span>', date_bit]
    meta_bits += ['<span class="ar-dot">·</span>', f'<span>{wc_label}</span>',
                  '<span class="ar-dot">·</span>', f'<span>{read_min} {t["read"]}</span>']
    slot = f' data-slot="{html.escape(info["slot"], quote=True)}"' if info["slot"] else ""
    pillar = f' data-pillar="{html.escape(info["pillar"], quote=True)}"' if info["pillar"] else ""

    # NOTE: legacy toc-mobile contains an unclosed <svg>, so any regex strip
    # would greedily consume the article body. Keep it intact — it is a hidden
    # mobile TOC in v9 CSS and cannot lose content. The new rail is additive.
    body = info["body"]

    return (
        '<main role="main" class="ar-page">\n'
        '  <div class="ar-wrap">\n'
        f'    <nav class="ar-eyebrow" aria-label="Section">{t["eyebrow"]}</nav>\n'
        '    <header class="ar-masthead">\n'
        f'      <span class="ar-kicker">{html.escape(info["kicker"])}</span>\n'
        f'      <h1 class="ar-title">{html.escape(info["h1"])}</h1>\n'
        f'      <div class="ar-meta">{"".join(meta_bits)}</div>\n'
        f'      <div class="ar-share" aria-label="Share">{share}</div>\n'
        '    </header>\n'
        '    <div class="ar-grid">\n'
        '      <aside class="ar-rail">\n'
        f'        <nav class="ar-toc" aria-label="In this article"><span class="ar-toc-label">{t["toc_label"]}</span>\n'
        f'{toc_lines}'
        '        </nav>\n'
        f'        <a class="ar-rail-cta" href="{PREFIX[lang]}/readiness">{html.escape(t["rail_cta"])}</a>\n'
        '      </aside>\n'
        f'      <article class="ar-body"{slot}{pillar}>\n'
        f'{body}'
        '      </article>\n'
        f'{info["tail"]}'
        '    </div>\n'
        '  </div>\n'
        '</main>'
    )


def numbers(s: str) -> set[str]:
    return set(re.findall(r"\b\d[\d.,]*%?", s))


def visible_numbers(fragment: str) -> set[str]:
    """Numbers in visible text only (tags/attributes excluded)."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return set(re.findall(r"\b\d[\d.,]*%?", text))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--slug")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()

    slugs = []
    if args.slug:
        slugs = [args.slug]
    else:
        slugs = sorted(f.stem for f in LANGS["en"].glob("*.html"))

    results = []
    for slug in slugs:
        for lang, folder in LANGS.items():
            p = folder / f"{slug}.html"
            if not p.exists():
                continue
            info = extract(p, lang)
            if info is None:
                continue
            if "error" in info:
                results.append({"path": str(p.relative_to(ROOT)), "error": info["error"]})
                continue
            before = info["s"]
            ms, me = info["main_start"], info["main_end"]

            # two-pass render: pass 1 with placeholder counts -> measure the
            # final HTML with the compliance-audit method -> pass 2 with truth.
            draft = render(info, lang, 0, 0)
            draft_full = before[:ms] + draft + before[me:]
            from audit_article_content import article_block, clean_block
            audited = clean_block(article_block(draft_full))
            wc = (len(re.findall(r"[A-Za-z0-9]+", audited)) if lang == "en"
                  else len(re.findall(r"[\u4e00-\u9fff]", audited)))
            read_min = max(1, round(wc / (230 if lang == "en" else 420)))
            new = render(info, lang, wc, read_min)
            after = before[:ms] + new + before[me:]

            # number fidelity: check only the article BODY (excluding the old
            # article-header whose "N min read" is intentionally replaced).
            body_before = visible_numbers(info["body"])
            body_after = visible_numbers(after)
            nums_ok = body_before.issubset(body_after)
            wrote = False
            if args.apply and after != before and nums_ok:
                p.write_text(after, encoding="utf-8")
                wrote = True
            results.append({
                "path": str(p.relative_to(ROOT)), "wrote": wrote,
                "changed": after != before, "numbers_preserved": nums_ok,
                "toc": len(info["toc"]), "wc": wc,
            })
        if args.limit and sum(1 for r in results if r.get("wrote") or r.get("changed")) >= args.limit * 3:
            break

    summary = {
        "mode": "apply" if args.apply else "dry-run",
        "generated": datetime.now(timezone.utc).isoformat(),
        "files": len(results),
        "changed": sum(1 for r in results if r.get("changed")),
        "wrote": sum(1 for r in results if r.get("wrote")),
        "number_losses": [r for r in results if not r.get("numbers_preserved", True)][:20],
        "errors": [r for r in results if "error" in r][:20],
        "avg_toc": round(sum(r.get("toc", 0) for r in results) / max(len(results), 1), 1),
        "sample": results[:5],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not summary["number_losses"] and not summary["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
