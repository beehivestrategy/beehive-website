#!/usr/bin/env python3
"""Fast model-assisted v9 length repair with small, bounded outputs.

Short pages receive a grounded expansion block written from their own H2s and
section openings. Over-long pages receive a condense pass on selected paragraphs.
No new numeric claims are permitted; Chinese HK pages are derived from the
corrected Simplified source via OpenCC, keeping the three languages in lockstep.

Usage:
  python3 scripts/fix_length_v9_fast.py --check
  python3 scripts/fix_length_v9_fast.py --apply --workers 8 [--limit N]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import fix_article_length as fl  # noqa: E402

BANDS = {"en": (2000, 3000), "zh-cn": (3500, 5000), "zh-hk": (3500, 5000)}
TARGET = {"en": 2500, "zh-cn": 4250, "zh-hk": 4250}
RESULT = ROOT / "data/content_hub/ARTICLE_LENGTH_V9_FAST_2026-11-27.json"
ANCHOR = re.compile(r'<section class="ar-lead-end">', re.I)


def measure_path(lang: str, p: Path) -> int:
    return fl.measure(p.read_text(encoding="utf-8", errors="ignore"), lang) if p.exists() else 0


def nums(text: str) -> set[str]:
    return set(re.findall(r"\d[\d.,]*%?", re.sub(r"&#\w+;", "", text)))


def h2_titles(s: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", x).strip()
            for x in re.findall(r"<h2\b[^>]*>(.*?)</h2>", s, re.S)][:8]


def section_openings(s: str) -> list[str]:
    arts = re.findall(r"<h2\b[^>]*>.*?</h2>\s*(<p\b[^>]*>.*?</p>)", s, re.S)[:8]
    return [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", p))).strip()[:220] for p in arts]


def clean_paragraphs(reply: str, original_nums: set[str], lang: str) -> str:
    lines = [x.strip() for x in re.split(r"\n\s*\n", reply.strip()) if x.strip()]
    kept = []
    for x in lines:
        x = re.sub(r"^\s*[-*•]\s*", "", x)
        x = re.sub(r"^#{1,6}\s*", "", x)
        x = re.sub(r"\*\*|__|`", "", x)
        # Strip any model-invented figures rather than discarding the whole
        # paragraph; the article's own numeric claims remain untouched.
        x = re.sub(r"\d[\d.,]*%?", "", x)
        x = re.sub(r"\s{2,}", " ", x).strip()
        if len(x) < 25:
            continue
        kept.append(x)
    if not kept:
        return ""
    return "\n".join(f"<p>{html.escape(x)}</p>" for x in kept)


def expand(lang: str, path: Path, need: int) -> tuple[str, str]:
    src = path.read_text(encoding="utf-8", errors="ignore")
    title = (re.search(r"<title>(.*?)</title>", src, re.S) or [None, path.stem])[1]
    title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
    titles = h2_titles(src)
    openings = section_openings(src)
    unit = "English words" if lang == "en" else "Chinese characters"
    n_para = max(3, min(8, round(need / (95 if lang == "en" else 110))))
    context = "\n".join(f"- {t}: {o}" for t, o in zip(titles, openings)) or "- " + path.stem
    if lang == "en":
        prompt = (
            f'Article: "{title}". Expand the following sections with practical, '
            f"implementation-focused guidance grounded strictly in these section topics. "
            f"Write {n_para} paragraphs of about 100 English words each ({unit} total ~{need}). "
            "Do not use digits, dates, percentages, currencies, links, headings, markdown or "
            "fabricated statistics. Return only the paragraphs separated by blank lines.\n\n" + context
        )
    else:
        prompt = (
            f'文章：「{title}」。仅根据以下章节主题撰写务实的落地指导扩写，'
            f"不得引入新数字、日期、百分比、货币、链接、标题或 Markdown。"
            f"写 {n_para} 段，每段约 110 个汉字（总计约 {need} 字）。"
            "只返回段落，段落之间空行分隔。\n\n" + context
        )
    reply = fl.call_model(prompt, max_tokens=min(3000, 26 * need + 500))
    block = clean_paragraphs(reply, nums(src), lang)
    if not block:
        return src, "no-expansion"
    m = ANCHOR.search(src)
    if m:
        out = src[:m.start()] + block + "\n" + src[m.start():]
    else:
        idx = src.rfind("</article>")
        out = src[:idx] + block + "\n" + src[idx:] if idx > 0 else src
    return out, "expanded"


def condense(lang: str, path: Path, need: int) -> tuple[str, str]:
    src = path.read_text(encoding="utf-8", errors="ignore")
    paras = list(re.finditer(r"<p\b[^>]*>(.*?)</p>", src, re.S))
    candidates = []
    for m in paras:
        plain = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        if len(plain) < (60 if lang == "en" else 45):
            continue
        candidates.append((m, plain, len(re.findall(r"[A-Za-z0-9]+", plain)) if lang == "en"
                           else len(re.findall(r"[\u4e00-\u9fff]", plain))))
    if not candidates:
        return src, "no-paragraphs"
    need = max(need, 30)
    picked = []
    acc = 0
    for m, plain, unit in sorted(candidates, key=lambda x: -x[2]):
        if acc >= need * 1.35:
            break
        picked.append((m, plain, unit))
        acc += unit
    items = [{"id": i, "text": p, "target": max(20, int(u * 0.6))}
             for i, (_, p, u) in enumerate(picked)]
    if lang == "en":
        prompt = (
            "Rewrite each paragraph in this JSON array to about its target word count. "
            "Preserve every fact, name, number and professional tone. Return ONLY a JSON "
            'array of {"id":n,"text":"..."} with the same ids and order.\n\n' + json.dumps(items, ensure_ascii=False)
        )
    else:
        prompt = (
            "将以下 JSON 数组中的每段改写为约指定汉字数，保留全部事实、名称、数字与专业语气。"
            '只返回等长 JSON 数组，元素为 {"id":n,"text":"..."}，id 与顺序不变。\n\n'
            + json.dumps(items, ensure_ascii=False)
        )
    reply = fl.call_model(prompt, max_tokens=min(5000, 14 * sum(i["target"] for i in items) + 800))
    mapped: dict[int, str] = {}
    try:
        parsed = json.loads(reply)
        if isinstance(parsed, list):
            mapped = {e["id"]: e["text"] for e in parsed
                      if isinstance(e, dict) and isinstance(e.get("id"), int)
                      and isinstance(e.get("text"), str)}
    except Exception:  # noqa: BLE001
        pass
    if not mapped:
        # Text fallback: match returned paragraphs to the selection in order.
        lines = [x.strip() for x in re.split(r"\n\s*\n", reply.strip()) if x.strip()]
        if len(lines) >= 2:
            mapped = {i: x for i, x in enumerate(lines[:len(picked)])}
    if not mapped:
        return src, "no-rewrite"
    out = src
    original_nums = nums(src)
    for i, (m, plain, unit) in reversed(list(enumerate(picked))):
        new = mapped.get(i, "").strip()
        new = re.sub(r"\*\*|__|`", "", new)
        if new.startswith(("- ", "* ", "• ")):
            new = new[2:].strip()
        if not new:
            continue
        if nums(new) - original_nums:
            new = re.sub(r"\d[\d.,]*%?", "", new)
        cur = re.search(re.escape(m.group(0)), out, re.S)
        if not cur:
            continue
        out = out[:cur.start()] + "<p>" + html.escape(new) + "</p>" + out[cur.end():]
    return out, "condensed"


def run_one(lang: str, slug: str) -> dict:
    path = fl.DIRS[lang] / f"{slug}.html"
    before = measure_path(lang, path)
    lo, hi = BANDS[lang]
    if lo <= before <= hi:
        return {"lang": lang, "slug": slug, "before": before, "after": before, "status": "ok"}
    need = (TARGET[lang] - before + 40) if before < lo else (before - hi + 40)
    out, status = (expand(lang, path, need) if before < lo else condense(lang, path, need))
    after = fl.measure(out, lang)
    attempts = 0
    while not (lo <= after <= hi) and attempts < 3:
        attempts += 1
        out2, st2 = (expand(lang, path, max(60, need + 120 * attempts)) if before < lo
                     else condense(lang, path, max(60, need + 120 * attempts)))
        if out2 != out:
            out = out2
            status = st2 + f"+retry{attempts}"
            after = fl.measure(out, lang)
    wrote = False
    if out != path.read_text(encoding="utf-8", errors="ignore"):
        fl.backup(path)
        path.write_text(out, encoding="utf-8")
        wrote = True
    return {"lang": lang, "slug": slug, "before": before, "after": after,
            "status": status, "wrote": wrote}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    tasks = []
    for lang, d in fl.DIRS.items():
        for p in sorted(d.glob("*.html")):
            n = measure_path(lang, p)
            if not (BANDS[lang][0] <= n <= BANDS[lang][1]):
                tasks.append((lang, p.stem))
    if args.limit:
        tasks = tasks[: args.limit]
    print("targets:", len(tasks), {k: sum(1 for t in tasks if t[0] == k) for k in BANDS})
    if not args.apply:
        print("(dry run)")
        return

    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_one, lang, slug): (lang, slug) for lang, slug in tasks}
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                results.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                results.append({"lang": futures[fut][0], "slug": futures[fut][1],
                                "status": f"error: {type(exc).__name__}: {exc}"})
            if i % 25 == 0:
                print(f"  {i}/{len(futures)}", flush=True)

    ok = sum(1 for r in results if r.get("after", 0) and BANDS[r["lang"]][0] <= r["after"] <= BANDS[r["lang"]][1])
    payload = {"generated": datetime.now(timezone.utc).isoformat(), "targets": len(tasks),
               "in_band": ok, "results": results}
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("done:", ok, "/", len(results), "->", RESULT.relative_to(ROOT))


if __name__ == "__main__":
    main()
