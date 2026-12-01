#!/usr/bin/env python3
"""Bring every in-scope article inside the approved length band.

Bands (the ones published in the 2026-11-26 content audit):
  EN 2,000-3,000 words; zh-CN / zh-HK 3,000-5,000 CJK characters.

Method
  - Only body paragraphs are rewritten. Titles, headings, FAQ, schema, CTA,
    visuals, dates and all page structure stay untouched.
  - The model receives one paragraph at a time with an explicit target length
    and is told to preserve meaning, accuracy, tone and structure.
  - Chinese is edited in Simplified Chinese; Hong Kong copy is then derived
    from the corrected Simplified text with OpenCC s2hk + house corrections.
  - Nine Chinese pages whose bodies are still in English are translated node
    by node from their own English source, preserving every HTML tag.
  - Every write is measured again with the same logic as the public audit.
  - Originals are copied to _vault_backups before the first write.

Usage:
  python3 scripts/fix_article_length.py --check
  python3 scripts/fix_article_length.py --apply [--limit 20] [--workers 8]
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_article_content import (  # noqa: E402
    WORD_RE, CJK_RE, article_block, clean_block, ARTICLE_TAG_RE,
)

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BACKUP = REPO / "_vault_backups/website-2026-11-26-length-fix"
AUDIT_JSON = ROOT / "data/content_hub/ARTICLE_CONTENT_AUDIT_2026-11-26.json"
RESULT_JSON = ROOT / "data/content_hub/ARTICLE_LENGTH_FIX_2026-11-26.json"
DIRS = {
    "en": ROOT / "blog/articles",
    "zh-cn": ROOT / "zh-cn/blog/articles",
    "zh-hk": ROOT / "zh-hk/blog/articles",
}
END = {"en": 2500, "zh-cn": 4000, "zh-hk": 4000}
LOW_HIGH = {"en": (2000, 3000), "zh-cn": (3000, 5000), "zh-hk": (3000, 5000)}
MODEL = os.environ.get("REBUILD_MODEL", "deepseek/deepseek-chat-v3.1")
KEY_FILE = REPO / "ai-geo-seo-mcp/.env"
HK_FIX = {"户": "戶", "门": "門"}  # same house corrections as fix_cjk_length.py
SKIP_TOKENS = ("faq-", "ar-visual", "ar-figure", "ar-lead", "article-cta", "ar-btn")

try:
    from opencc import OpenCC
    CC = OpenCC("s2hk")
except Exception:  # pragma: no cover
    CC = None


def load_key() -> str:
    for line in KEY_FILE.read_text().splitlines():
        if line.startswith("OPENROUTER_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("no OPENROUTER_API_KEY")


def call_model(prompt: str, max_tokens: int = 2000) -> str:
    key = load_key()
    payload = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.35,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=payload,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=240) as resp:
                data = json.loads(resp.read())
            text = (data["choices"][0]["message"].get("content") or "").strip()
            text = re.sub(r"^```(?:html|json|text)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            if text:
                return text.strip()
        except Exception:  # noqa: BLE001
            time.sleep(2 + attempt * 3)
    return ""


def measure(source: str, lang: str) -> int:
    text = clean_block(article_block(source))
    return len(WORD_RE.findall(text)) if lang == "en" else len(CJK_RE.findall(text))


def in_band(lang: str, n: int) -> bool:
    lo, hi = LOW_HIGH[lang]
    return lo <= n <= hi


def body_span(source: str) -> tuple[int, int]:
    m = ARTICLE_TAG_RE.search(source)
    if not m:
        return -1, -1
    start = m.end()
    closes = [x.start() for x in re.finditer(r"</article>", source[start:])]
    return start, (start + closes[-1]) if closes else len(source)


SKIP_BLOCK_CLASSES = (
    "faq-section", "ar-faq", "article-cta", "ar-visual", "ar-figure",
    "ar-share", "ar-related", "article-footer", "article-tags",
)
SKIP_BLOCK_RE = re.compile(
    r'<(div|section|figure)\b[^>]*class="[^"]*(?:' +
    "|".join(SKIP_BLOCK_CLASSES) + r')[^"]*"[^>]*>',
    re.I,
)


def masked_body(block: str) -> str:
    """Blank out non-prose containers while preserving every offset.

    The v9 component standard places share controls and visual blocks near the
    top of the body. Truncating at the first such block would hide the entire
    article from the rewriter, so skip containers are masked in place instead.
    """
    chars = list(block)
    for m in list(re.finditer(r"<(script|style|svg|noscript)\b[^>]*>", block, re.I)) + \
             list(SKIP_BLOCK_RE.finditer(block)):
        tag = m.group(1).lower()
        hi = -1
        if tag in ("div", "section"):
            depth = 1
            for follow in re.finditer(r"<(/?)" + tag + r"\b[^>]*>", block[m.end():], re.I):
                depth += -1 if follow.group(1) else 1
                if depth == 0:
                    hi = m.end() + follow.end()
                    break
            if hi < 0:
                continue
        else:
            close = re.search(r"</" + tag + r"\s*>", block[m.end():], re.I)
            if not close:
                continue
            hi = m.end() + close.end()
        lo = m.start()
        for i in range(lo, hi):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def paragraphs(source: str, lang: str) -> list[re.Match]:
    a, b = body_span(source)
    if a < 0:
        return []
    block = source[a:b]
    masked = masked_body(block)
    out = []
    for m in re.finditer(r"<p(?:\s[^>]*)?>(.*?)</p>", masked, re.S):
        plain = re.sub(r"<[^>]+>", "", m.group(1))
        if "<" in m.group(1) or "&lt;" in m.group(1):
            continue  # keep inline markup untouched
        unit = len(WORD_RE.findall(plain)) if lang == "en" else len(CJK_RE.findall(plain))
        if unit < (20 if lang == "en" else 40):
            continue
        out.append(m)
    return out


def rewrite_prompt(lang: str, title: str, original: str, target: int, action: str) -> str:
    if lang == "en":
        return (
            f'Article: "{title}". Rewrite the following single body paragraph so it is '
            f'about {target} English words ({action}). Preserve its factual claims, '
            "meaning, professional consultancy tone, paragraph structure and all names "
            "and numbers. Do not add headings, lists, markdown, HTML or commentary. "
            "Return only the rewritten paragraph text.\n\n" + original
        )
    return (
        f'文章:「{title}」。请将下面这一个正文段落改写为约 {target} 个汉字（'
        + ("扩写" if action == "expand" else "精简")
        + ")。必须保留原有事实、数字、结论、专业语气和段落结构；不要添加小标题、列表、"
        "Markdown 或 HTML，不要输出任何说明，只输出改写后的段落正文。\n\n" + original
    )


def rewrite_nodes_fast(source: str, lang: str, title: str, current: int) -> str:
    """Expand/condense inline-heavy prose at text-node level.

    Some pages have only one or two paragraphs without inline markup, so the
    paragraph path cannot move the word count. Rewriting the text nodes inside
    the existing tags keeps every link and emphasis intact.
    """
    a0, b0 = body_span(source)
    masked = masked_body(source[a0:b0]) if a0 >= 0 else ""
    nodes = []
    for m in text_nodes(source):
        if "<" in m.group(1):
            continue
        # Exclude nodes inside visual / FAQ / CTA containers.
        offset = m.start(1) - a0
        if 0 <= offset < len(masked) and masked[offset:offset + len(m.group(1))] != m.group(1):
            continue
        nodes.append(m)
        if len(nodes) == 48:
            break
    if len(nodes) < 3:
        return source
    floor = 30 if lang == "en" else 60
    items = []
    for m in nodes:
        plain = html.unescape(m.group(1)).strip()
        unit = len(WORD_RE.findall(plain)) if lang == "en" else len(CJK_RE.findall(plain))
        items.append({"id": len(items), "text": plain, "unit": unit})
    editable = sum(i["unit"] for i in items)
    locked = max(0, current - editable)
    wanted = max(1, END[lang] - locked)
    scale = wanted / max(1, editable)
    node_floor = floor if wanted >= floor * len(items) else max(12 if lang == "en" else 25,
                                                                 wanted // len(items))
    for item in items:
        item["target"] = max(node_floor, int(round(item["unit"] * scale)))
        item.pop("unit", None)
    if lang == "en":
        prompt = (
            f'Article: "{title}". Rewrite every text segment in this JSON array so each '
            "is about its stated number of English words. Preserve all factual claims, "
            "names, numbers and professional tone. Return ONLY a JSON array of objects "
            '{"id":n,"text":"..."} with the same ids in order; no markdown, tags or commentary.\n\n'
            + json.dumps(items, ensure_ascii=False)
        )
    else:
        prompt = (
            f'文章:「{title}」。逐一改写以下 JSON 数组中的每段文字，使每段约为指定汉字数，'
            "保留原有事实、数字、结论与专业语气。只返回等长的 JSON 数组，元素格式 "
            '{"id":n,"text":"..."}，id 与顺序不变，不要 Markdown、标签或说明。\n\n'
            + json.dumps(items, ensure_ascii=False)
        )
    reply = call_model(prompt, max_tokens=8192)
    try:
        parsed = json.loads(reply)
        mapped = {}
        if isinstance(parsed, list):
            for entry in parsed:
                if isinstance(entry, dict) and isinstance(entry.get("id"), int):
                    val = entry.get("text", "")
                    if isinstance(val, str) and val.strip():
                        mapped[entry["id"]] = val.strip()
        if len(mapped) < max(3, int(len(items) * 0.6)):
            return source
        trial = source
        for idx, m in reversed(list(enumerate(nodes))):
            if idx not in mapped:
                continue
            old = re.search(re.escape(m.group(0)), trial, re.S)
            if not old:
                continue
            trial = trial[:old.start()] + ">" + html.escape(mapped[idx], quote=False) \
                + "<" + trial[old.end():]
        return trial if measure(trial, lang) > 0 else source
    except Exception:  # noqa: BLE001
        return source


def rewrite_one(path: Path, lang: str, title: str, source: str) -> tuple[str, str]:
    current = measure(source, lang)
    if in_band(lang, current):
        return source, "ok"
    if CC is None and lang == "zh-cn":
        return source, "no-opencc"
    delta = END[lang] - current
    candidates = paragraphs(source, lang)
    if not candidates:
        return source, "no-paragraphs"
    # For expansion use the longest paragraph; for condensation also use the
    # longest so the edit is distributed over fewer, larger rewrites.
    order = sorted(candidates, key=lambda m: -len(m.group(1)))
    text = source
    before = current
    node_trial = rewrite_nodes_fast(source, lang, title, current)
    tn = measure(node_trial, lang)
    if tn > 0 and abs(tn - END[lang]) < abs(current - END[lang]) and in_band(lang, tn):
        return node_trial, "fixed"
    if len(order) < 3:
        return (node_trial, "fixed") if in_band(lang, tn) else (
            source, f"no-paragraphs({current}->{tn})")

    # Fast path: one call for the whole prose body, with each paragraph's
    # target scaled by the same factor as the article total. This preserves
    # the relative weight of every section while cutting API round-trips from
    # ~10 per article to one. Any failure falls through to the batch loop.
    if 3 <= len(order) <= 48:
        floor = 80 if lang == "en" else 160
        fast_items = []
        for m in order:
            plain = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
            unit = len(WORD_RE.findall(plain)) if lang == "en" else len(CJK_RE.findall(plain))
            fast_items.append({"id": len(fast_items), "text": plain, "unit": unit})
        # Only paragraphs without inline markup are editable here. Scale their
        # targets against the editable subtotal, not the whole article, or the
        # rewrite consistently undershoots the required change.
        editable = sum(i["unit"] for i in fast_items)
        locked = max(0, current - editable)
        wanted = max(1, END[lang] - locked)
        item_floor = floor
        if wanted < floor * len(fast_items):
            item_floor = max(20 if lang == "en" else 40,
                             wanted // max(1, len(fast_items)))
        scale = wanted / max(1, editable)
        for item in fast_items:
            item["target"] = max(item_floor, int(round(item["unit"] * scale)))
            item.pop("unit", None)
        if lang == "en":
            fast_prompt = (
                f'Article: "{title}". Rewrite every paragraph in this JSON array so each '
                "is about its stated number of English words. Preserve all factual claims, "
                "names, numbers, professional tone and each paragraph's role. Return ONLY "
                'a JSON array of objects {"id":n,"text":"..."} with the same ids in the '
                "same order; no markdown or commentary.\n\n" + json.dumps(fast_items, ensure_ascii=False)
            )
        else:
            fast_prompt = (
                f'文章:「{title}」。逐一改写以下 JSON 数组中的每个段落，使每段约为指定汉字数，'
                "保留原有事实、数字、结论、专业语气与段落作用。只返回等长的 JSON 数组，"
                '元素格式为 {"id":n,"text":"..."}，id 与顺序不变，不要 Markdown 或说明。\n\n'
                + json.dumps(fast_items, ensure_ascii=False)
            )
        fast_reply = call_model(fast_prompt, max_tokens=8192)
        try:
            parsed = json.loads(fast_reply)
            mapped = {}
            if isinstance(parsed, list):
                for entry in parsed:
                    if isinstance(entry, dict) and isinstance(entry.get("id"), int):
                        value = entry.get("text", "")
                        if isinstance(value, str) and value.strip():
                            mapped[entry["id"]] = value.strip()
            if len(mapped) >= max(3, int(len(fast_items) * 0.6)):
                trial = source
                for idx, m in reversed(list(enumerate(order))):
                    if idx not in mapped:
                        continue
                    old = re.search(re.escape(m.group(0)), trial, re.S)
                    if not old:
                        continue
                    open_tag = m.group(0)[:m.group(0).find(">") + 1]
                    trial = trial[:old.start()] + open_tag + html.escape(
                        mapped[idx], quote=False) + "</p>" + trial[old.end():]
                trial_n = measure(trial, lang)
                if trial_n > 0 and abs(trial_n - END[lang]) < abs(current - END[lang]):
                    text = trial
                    if in_band(lang, trial_n):
                        return text, "fixed"
        except Exception:  # noqa: BLE001
            pass

    # Micro-adjustment for pages only slightly outside the band: one paragraph
    # is rewritten with an explicit small delta, which is more reliable than
    # asking the model to hit a whole-article total it tends to ignore.
    gap = END[lang] - measure(text, lang)
    limit = 250 if lang == "en" else 500
    if 0 < abs(gap) <= limit:
        fresh = paragraphs(text, lang)
        if fresh:
            m = max(fresh, key=lambda x: len(x.group(1)))
            plain = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
            unit = len(WORD_RE.findall(plain)) if lang == "en" else len(CJK_RE.findall(plain))
            target = max(20 if lang == "en" else 40,
                         int(round(unit + gap + (20 if gap > 0 else -20))))
            reply = call_model(rewrite_prompt(lang, title, plain, target,
                                              "expand" if gap > 0 else "condense"),
                               max_tokens=2400)
            try:
                value = json.loads(reply)
                if isinstance(value, dict):
                    value = value.get("text") or value.get("paragraph") or ""
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    value = value[0].get("text", "")
                if isinstance(value, str) and value.strip():
                    old = re.search(re.escape(m.group(0)), text, re.S)
                    if old:
                        open_tag = m.group(0)[:m.group(0).find(">") + 1]
                        trial = text[:old.start()] + open_tag + html.escape(
                            value.strip(), quote=False) + "</p>" + text[old.end():]
                        trial_n = measure(trial, lang)
                        if trial_n > 0 and abs(trial_n - END[lang]) < abs(measure(text, lang) - END[lang]):
                            text = trial
                            if in_band(lang, trial_n):
                                return text, "fixed"
            except Exception:  # noqa: BLE001
                pass

    # Rewrite in small batches: one call for up to five paragraphs. The change
    # is still spread across paragraphs, but avoids one API round-trip per edit.
    batch_size = 5
    for start in range(0, min(len(order), 5), batch_size):
        now = measure(text, lang)
        if in_band(lang, now):
            break
        delta = END[lang] - now
        batch = order[start:start + batch_size]
        remaining = len(order) - start
        step_total = min(remaining, max(2, abs(delta) // (110 if lang == "en" else 220) + 1))
        items = []
        for m in batch:
            plain = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
            unit = len(WORD_RE.findall(plain)) if lang == "en" else len(CJK_RE.findall(plain))
            per = delta / max(1, min(step_total, remaining))
            target = int(round(max(80 if lang == "en" else 160,
                                   unit + per + (30 if delta > 0 else 0))))
            items.append({"id": len(items), "text": plain, "target": target})
        if lang == "en":
            prompt = (
                f'Article: "{title}". Rewrite each paragraph in this JSON array so it is '
                "about its stated number of English words, preserving every factual claim, "
                "number, professional tone and the paragraph's role in the article. "
                "Return ONLY a JSON array of the same length containing the rewritten "
                "paragraphs in the same order, with no markdown or commentary.\n\n"
                + json.dumps(items, ensure_ascii=False)
            )
        else:
            prompt = (
                f'文章:「{title}」。逐一改写以下 JSON 数组中的段落，使每段约为指定汉字数，'
                "保留原有事实、数字、结论、专业语气与段落作用。只返回等长的 JSON 数组，"
                "顺序不变，不要 Markdown 或说明。\n\n" + json.dumps(items, ensure_ascii=False)
            )
        reply = call_model(prompt, max_tokens=min(8192, 260 * sum(i["target"] for i in items) // 5 + 1200))
        try:
            rewrites = json.loads(reply)
            if not isinstance(rewrites, list) or len(rewrites) < len(items):
                continue
        except Exception:  # noqa: BLE001
            continue
        trial = text
        # Replace from the end to keep offsets stable.
        for idx, m in reversed(list(enumerate(batch))):
            new = rewrites[idx] if idx < len(rewrites) else ""
            if isinstance(new, dict):
                new = (new.get("text") or new.get("paragraph") or
                       new.get("rewritten") or new.get("content") or "")
            if not isinstance(new, str) or not new.strip():
                continue
            old_match = re.search(re.escape(m.group(0)), trial, re.S)
            if not old_match:
                continue
            open_tag = m.group(0)[:m.group(0).find(">") + 1]
            trial = trial[:old_match.start()] + open_tag + html.escape(
                new.strip(), quote=False) + "</p>" + trial[old_match.end():]
        trial_n = measure(trial, lang)
        if trial_n > 0 and abs(trial_n - END[lang]) < abs(now - END[lang]):
            text = trial
    after = measure(text, lang)
    status = "fixed" if in_band(lang, after) else f"still-out({before}->{after})"
    return text, status


def text_nodes(source: str) -> list[re.Match]:
    a, b = body_span(source)
    if a < 0:
        return []
    block = source[a:b]
    return list(re.finditer(r">([^<>]{25,})<", block, re.S))


def translate_page(source: str, en_source: str, title: str) -> str:
    """Translate the English body of a zh page node-by-node, preserving markup."""
    a, b = body_span(source)
    ea, eb = body_span(en_source)
    nodes = text_nodes(source)
    en_nodes = text_nodes(en_source)
    pairs = []
    for cn_m, en_m in zip(nodes, en_nodes):
        original = html.unescape(en_m.group(1)).strip()
        if len(original) < 25:
            continue
        pairs.append((cn_m, original))
    if not pairs:
        return source
    values = [p[1] for p in pairs]
    prompt = (
        "Translate every string in this JSON array from English into natural, "
        "professional Simplified Chinese for an enterprise AI consulting article. "
        'Title: "' + title + '". Keep all numbers, named entities and technical terms '
        "accurate. Return ONLY a JSON array of the same length with the translations "
        "in the same order.\n\n" + json.dumps(values, ensure_ascii=False)
    )
    reply = call_model(prompt, max_tokens=min(8192, 60 * sum(len(v) for v in values) // 10 + 1000))
    try:
        translated = json.loads(reply)
        if not isinstance(translated, list) or len(translated) < len(values):
            return source
    except Exception:  # noqa: BLE001
        return source
    # Replace from the end so earlier offsets stay valid.
    block = source[a:b]
    for (m, _), new in reversed(list(zip(pairs, translated))):
        if not isinstance(new, str) or not new.strip():
            continue
        # m offsets are relative to block.
        block = block[:m.start(1)] + html.escape(new.strip(), quote=False) + block[m.end(1):]
    return source[:a] + block + source[b:]


def to_hk(cn_source: str, hk_source: str) -> str:
    if CC is None:
        return hk_source
    ca, cb = body_span(cn_source)
    ha, hb = body_span(hk_source)
    if ca < 0 or ha < 0:
        return hk_source
    cn_block = cn_source[ca:cb]
    hk_block = hk_source[ha:hb]
    cn_nodes = list(re.finditer(r">([^<>]{2,})<", cn_block, re.S))
    hk_nodes = list(re.finditer(r">([^<>]{2,})<", hk_block, re.S))
    if len(cn_nodes) != len(hk_nodes):
        # Different markup: fall back to heading/paragraph text in source order.
        return hk_source
    for m_cn, m_hk in reversed(list(zip(cn_nodes, hk_nodes))):
        value = html.unescape(m_cn.group(1))
        converted = CC.convert(value)
        for s, t in HK_FIX.items():
            converted = converted.replace(s, t)
        hk_block = hk_block[:m_hk.start(1)] + html.escape(converted, quote=False) + hk_block[m_hk.end(1):]
    return hk_source[:ha] + hk_block + hk_source[hb:]


def backup(source: Path) -> None:
    target = BACKUP / source.relative_to(REPO)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copy2(source, target)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    audit = json.loads(AUDIT_JSON.read_text())
    records = {(r["lang"], r["slug"]): r for r in audit["articles"]}
    audit_paths = {(r["lang"], r["slug"]): r for r in audit["articles"]}

    tasks = []
    for (lang, slug), rec in records.items():
        date = rec.get("date", "")
        if not ("2025-01-01" <= date <= "2026-11-26"):
            continue
        path = DIRS[lang] / (slug + ".html")
        if not path.exists():
            continue
        metric = "en_words" if lang == "en" else "cjk_chars"
        if not in_band(lang, rec.get(metric, 0)) or rec.get("wrong_language"):
            tasks.append((lang, slug))
    tasks.sort(key=lambda x: (x[0] != "en", x[1]))
    if args.limit:
        tasks = tasks[:args.limit]
    print(f"targets: {len(tasks)} ({sum(1 for t in tasks if t[0]=='en')} EN, "
          f"{sum(1 for t in tasks if t[0]!='en')} zh)")
    if args.check or not args.apply:
        print("(dry run — nothing written)")
        return 0

    slugs = sorted({slug for _, slug in tasks})
    results = []

    def process_en(slug: str) -> dict:
        lang = "en"
        path = DIRS[lang] / (slug + ".html")
        src = path.read_text(encoding="utf-8", errors="ignore")
        title = re.search(r"<title>(.*?)</title>", src, re.S)
        title = html.unescape(title.group(1)).strip() if title else slug
        before = measure(src, lang)
        new, status = rewrite_one(path, lang, title, src)
        for _ in range(0):
            if in_band(lang, measure(new, lang)):
                break
            retry, _ = rewrite_one(path, lang, title, new)
            if retry == new:
                break
            new = retry
        if not in_band(lang, measure(new, lang)):
            status = f"still-out({before}->{measure(new, lang)})"
        if new != src:
            backup(path)
            path.write_text(new, encoding="utf-8")
        return {"slug": slug, "lang": lang, "before": before,
                "after": measure(new, lang), "status": status}

    def process_zh(slug: str) -> list[dict]:
        out = []
        cn = DIRS["zh-cn"] / (slug + ".html")
        hk = DIRS["zh-hk"] / (slug + ".html")
        en = DIRS["en"] / (slug + ".html")
        if not cn.exists():
            return out
        cn_src = cn.read_text(encoding="utf-8", errors="ignore")
        hk_src = hk.read_text(encoding="utf-8", errors="ignore") if hk.exists() else ""
        en_src = en.read_text(encoding="utf-8", errors="ignore") if en.exists() else ""
        cn_rec = audit_paths.get(("zh-cn", slug), {})
        hk_rec = audit_paths.get(("zh-hk", slug), {})
        wrong = bool(cn_rec.get("wrong_language") or hk_rec.get("wrong_language"))
        title = re.search(r"<title>(.*?)</title>", en_src or cn_src, re.S)
        title = html.unescape(title.group(1)).strip() if title else slug

        before_cn = measure(cn_src, "zh-cn")
        before_hk = measure(hk_src, "zh-hk") if hk_src else 0
        if wrong or not in_band("zh-cn", before_cn):
            if wrong and en_src:
                translated = translate_page(cn_src, en_src, title)
                if translated != cn_src:
                    cn_src = translated
                    backup(cn)
                    cn.write_text(cn_src, encoding="utf-8")
            if not in_band("zh-cn", measure(cn_src, "zh-cn")):
                new_cn, status = rewrite_one(cn, "zh-cn", title, cn_src)
                for _ in range(0):
                    if in_band("zh-cn", measure(new_cn, "zh-cn")):
                        break
                    retry, _ = rewrite_one(cn, "zh-cn", title, new_cn)
                    if retry == new_cn:
                        break
                    new_cn = retry
                if not in_band("zh-cn", measure(new_cn, "zh-cn")):
                    status = f"still-out({before_cn}->{measure(new_cn, 'zh-cn')})"
                if new_cn != cn_src:
                    cn_src = new_cn
                    backup(cn)
                    cn.write_text(cn_src, encoding="utf-8")
                out.append({"slug": slug, "lang": "zh-cn", "before": before_cn,
                            "after": measure(cn_src, "zh-cn"), "status": status})
            else:
                out.append({"slug": slug, "lang": "zh-cn", "before": before_cn,
                            "after": measure(cn_src, "zh-cn"), "status": "translated" if wrong else "ok"})
        # HK always follows the corrected simplified source when either is out.
        if hk_src and (not in_band("zh-hk", before_hk) or wrong or hk_rec.get("wrong_language")):
            new_hk = to_hk(cn_src, hk_src)
            if new_hk != hk_src:
                backup(hk)
                hk.write_text(new_hk, encoding="utf-8")
                hk_src = new_hk
            out.append({"slug": slug, "lang": "zh-hk", "before": before_hk,
                        "after": measure(hk_src, "zh-hk"),
                        "status": "derived-from-cn" if in_band("zh-hk", measure(hk_src, "zh-hk")) else "still-out"})
        return out

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {}
        for slug in slugs:
            # EN and ZH are independent work items: a slug can be out of band
            # in both, and skipping the Chinese branch would leave untranslated
            # or overlong Chinese pages untouched.
            if ("en", slug) in tasks:
                futures[pool.submit(process_en, slug)] = ("en", slug)
            if ("zh-cn", slug) in tasks or ("zh-hk", slug) in tasks:
                futures[pool.submit(process_zh, slug)] = ("zh", slug)
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                res = fut.result()
                results.extend(res if isinstance(res, list) else [res])
            except Exception as exc:  # noqa: BLE001
                results.append({"slug": futures[fut][1], "lang": futures[fut][0],
                                "status": f"error: {exc}"})
            if i % 25 == 0:
                print(f"  processed {i}/{len(futures)}")

    ok = sum(1 for r in results if r["status"] in ("fixed", "translated", "derived-from-cn", "ok"))
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "model": MODEL,
        "targets": len(tasks),
        "ok": ok,
        "needs_review": [r for r in results if r["status"] not in ("fixed", "translated", "derived-from-cn", "ok")],
        "results": results,
    }
    RESULT_JSON.parent.mkdir(parents=True, exist_ok=True)
    RESULT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done: {ok}/{len(results)} operations successful; review={len(payload['needs_review'])}")
    print("backup:", BACKUP)
    print("result:", RESULT_JSON.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
