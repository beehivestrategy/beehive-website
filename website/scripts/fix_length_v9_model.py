#!/usr/bin/env python3
"""Model-assisted length repair against the approved v9 band.

Reuses the proven rewrite/translation pipeline in fix_article_length.py but
binds it to the v9 band (EN 2,000-3,000; zh-CN / zh-HK 3,500-5,000) and to the
current on-disk state, so earlier deterministic repairs are respected.

zh-HK copy is derived from the corrected Simplified source via OpenCC s2hk,
which keeps the three languages in lockstep.

Usage:
  python3 scripts/fix_length_v9_model.py --check
  python3 scripts/fix_length_v9_model.py --apply --workers 8 [--limit N]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import fix_article_length as fl  # noqa: E402

V9_BANDS = {"en": (2000, 3000), "zh-cn": (3500, 5000), "zh-hk": (3500, 5000)}
fl.LOW_HIGH.update(V9_BANDS)
fl.END.update({"en": 2500, "zh-cn": 4250, "zh-hk": 4250})
fl.BACKUP = ROOT.parent / ".workbuddy/article_length_backups/2026-11-27-model"
RESULT = ROOT / "data/content_hub/ARTICLE_LENGTH_V9_FIX_2026-11-27.json"


def out_of_band(lang: str, path: Path) -> tuple[bool, int]:
    if not path.exists():
        return False, 0
    n = fl.measure(path.read_text(encoding="utf-8", errors="ignore"), lang)
    lo, hi = V9_BANDS[lang]
    return not (lo <= n <= hi), n


def title_of(path: Path, fallback: str) -> str:
    if not path.exists():
        return fallback
    s = path.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"<title>(.*?)</title>", s, re.S)
    return fl.html.unescape(m.group(1)).strip() if m else fallback


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    tasks = []
    for lang, d in fl.DIRS.items():
        for p in sorted(d.glob("*.html")):
            bad, n = out_of_band(lang, p)
            if bad:
                tasks.append((lang, p.stem, n))
    if args.limit:
        tasks = tasks[: args.limit]
    print(f"targets: {len(tasks)} " + str({k: sum(1 for t in tasks if t[0] == k)
                                           for k in V9_BANDS}))
    if not args.apply:
        print("(dry run — nothing written)")
        return

    slugs = sorted({s for _, s, _ in tasks})
    results = []

    def run(lang: str, slug: str) -> dict:
        path = fl.DIRS[lang] / f"{slug}.html"
        en_path = fl.DIRS["en"] / f"{slug}.html"
        title = title_of(en_path if en_path.exists() else path, slug)
        src = path.read_text(encoding="utf-8", errors="ignore")
        before = fl.measure(src, lang)
        new, status = fl.rewrite_one(path, lang, title, src)
        for _ in range(2):
            if fl.in_band(lang, fl.measure(new, lang)):
                break
            trial, st2 = fl.rewrite_one(path, lang, title, new)
            if trial == new:
                break
            new = trial
            status = st2
        after = fl.measure(new, lang)
        if not fl.in_band(lang, after):
            status = f"still-out({before}->{after})"
        if new != src:
            fl.backup(path)
            path.write_text(new, encoding="utf-8")
        return {"lang": lang, "slug": slug, "before": before, "after": after,
                "status": status}

    def run_zh(slug: str) -> list[dict]:
        cn = fl.DIRS["zh-cn"] / f"{slug}.html"
        hk = fl.DIRS["zh-hk"] / f"{slug}.html"
        out = []
        cn_src = cn.read_text(encoding="utf-8", errors="ignore") if cn.exists() else ""
        if cn_src:
            before = fl.measure(cn_src, "zh-cn")
            new, status = fl.rewrite_one(cn, "zh-cn", title_of(cn, slug), cn_src)
            for _ in range(2):
                if fl.in_band("zh-cn", fl.measure(new, "zh-cn")):
                    break
                trial, st2 = fl.rewrite_one(cn, "zh-cn", title_of(cn, slug), new)
                if trial == new:
                    break
                new = trial
                status = st2
            after = fl.measure(new, "zh-cn")
            if not fl.in_band("zh-cn", after):
                status = f"still-out({before}->{after})"
            if new != cn_src:
                fl.backup(cn)
                cn.write_text(new, encoding="utf-8")
            cn_src = new
            out.append({"lang": "zh-cn", "slug": slug, "before": before,
                        "after": after, "status": status})
        if hk.exists():
            hk_src = hk.read_text(encoding="utf-8", errors="ignore")
            before = fl.measure(hk_src, "zh-hk")
            new_hk = fl.to_hk(cn_src, hk_src) if cn_src else hk_src
            after = fl.measure(new_hk, "zh-hk")
            if not fl.in_band("zh-hk", after) and cn_src:
                trial, st2 = fl.rewrite_one(hk, "zh-hk", title_of(hk, slug), new_hk)
                if fl.in_band("zh-hk", fl.measure(trial, "zh-hk")):
                    new_hk, after, st2 = trial, fl.measure(trial, "zh-hk"), st2
            status = "derived-from-cn" if fl.in_band("zh-hk", after) else f"still-out({before}->{after})"
            if new_hk != hk_src:
                fl.backup(hk)
                hk.write_text(new_hk, encoding="utf-8")
            out.append({"lang": "zh-hk", "slug": slug, "before": before,
                        "after": after, "status": status})
        return out

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {}
        for slug in slugs:
            bad_en, _ = out_of_band("en", fl.DIRS["en"] / f"{slug}.html")
            bad_cn, _ = out_of_band("zh-cn", fl.DIRS["zh-cn"] / f"{slug}.html")
            bad_hk, _ = out_of_band("zh-hk", fl.DIRS["zh-hk"] / f"{slug}.html")
            if bad_en:
                futures[pool.submit(run, "en", slug)] = ("en", slug)
            if bad_cn or bad_hk:
                futures[pool.submit(run_zh, slug)] = ("zh", slug)
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                res = fut.result()
                results.extend(res if isinstance(res, list) else [res])
            except Exception as exc:  # noqa: BLE001
                results.append({"lang": futures[fut][0], "slug": futures[fut][1],
                                "status": f"error: {type(exc).__name__}: {exc}"})
            if i % 20 == 0:
                print(f"  processed {i}/{len(futures)}", flush=True)

    good = {"fixed", "derived-from-cn", "ok"}
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "bands": V9_BANDS, "targets": len(tasks),
        "ok": sum(1 for r in results if r["status"] in good),
        "needs_review": [r for r in results if r["status"] not in good],
        "results": results,
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("done:", payload["ok"], "/", len(results), "review:", len(payload["needs_review"]))
    print("result:", RESULT.relative_to(ROOT))


if __name__ == "__main__":
    main()
