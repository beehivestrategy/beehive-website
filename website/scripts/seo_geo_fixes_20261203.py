#!/usr/bin/env python3
"""Targeted SEO/GEO fixes derived from GSC 2026-09-02..12-01 data.

1. `best-chatbi-tools-...` has a truncated EN meta description
   ("enterprises rapidly adopti Discover how ...") and generic zh copy.
   Replace with answer-first descriptions that include the exact query.
2. Two retail-segmentation articles share an identical H1 and therefore an
   identical index card. The newer one actually contains a 90-day build-and-
   prove cycle, so retitle it to that distinct intent. This removes the
   duplicate card and reduces keyword cannibalisation.

Idempotent, dry-run by default, backs up touched files.
"""

from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKUP = ROOT.parent / ".workbuddy" / "seo_geo_backups" / dt.date.today().isoformat()

# path -> (old, new, reason)
FIXES: dict[str, list[tuple[str, str, str]]] = {
    "blog/articles/best-chatbi-tools-2026-enterprise-comparison.html": [
        (
            '<meta name="description" content="The conversational BI market has exploded in 2026, with enterprises rapidly adopti Discover how Beehive Strategy can help you implement conversational BI.">',
            '<meta name="description" content="Compare the best ChatBI tools for enterprises in 2026 on governance, semantic-layer support, deployment time and ownership transfer — plus when a governed conversational BI deployment beats a standalone tool.">',
            "truncated EN description",
        )
    ],
    "zh-cn/blog/articles/best-chatbi-tools-2026-enterprise-comparison.html": [
        (
            '<meta name="description" content="探讨2026年最佳ChatBI工具企业横评在企业分析领域的最新发展，分析采用趋势和实用指导。 探索蜂启咨询面对企业团队的对话式BI解决方案。">',
            '<meta name="description" content="2026年企业ChatBI工具怎么选？按治理能力、语义层支持、部署周期与团队接管四项对比，并说明何时受治理的对话式BI部署优于单点工具。">',
            "generic zh-CN description",
        )
    ],
    "zh-hk/blog/articles/best-chatbi-tools-2026-enterprise-comparison.html": [
        (
            '<meta name="description" content="探討2026年最佳ChatBI工具企業橫評在企業分析領域的最新發展，分析採用趨勢和實用指導。 探索蜂啟諮詢面對企業團隊的對話式BI解決方案。">',
            '<meta name="description" content="2026年企業ChatBI工具點樣揀？按管治能力、語意層支援、部署週期同團隊接班四項比較，並說明何時受管治的對話式BI部署優過單點工具。">',
            "generic zh-HK description",
        )
    ],
    "blog/articles/ai-customer-segmentation-retail-20260117.html": [
        (
            "<title>AI Customer Segmentation for Retail: Beyond Demographics</title>",
            "<title>AI Customer Segmentation for Retail: A 90-Day Plan | Beehive Strategy</title>",
            "duplicate title",
        ),
        (
            '<h1 class="ar-title">AI Customer Segmentation for Retail: Beyond Demographics</h1>',
            '<h1 class="ar-title">AI Customer Segmentation for Retail: A 90-Day Plan</h1>',
            "duplicate H1 / identical card",
        ),
        (
            '<meta name="description" content="Advanced segmentation strategies using AI and behavioral data. Learn about clustering algorithms, dynamic segments, and personalization.">',
            '<meta name="description" content="A 90-day plan for AI customer segmentation in retail: consolidate behavioural data, ship the first governed segment, measure incremental margin, then scale beyond demographics.">',
            "generic description",
        ),
    ],
    "zh-cn/blog/articles/ai-customer-segmentation-retail-20260117.html": [
        (
            "<title>零售AI客户细分：超越人口统计学 | Beehive Strategy</title>",
            "<title>零售AI客户细分：90天落地路线图 | Beehive Strategy</title>",
            "duplicate title",
        ),
        (
            '<h1 class="ar-title">零售AI客户细分：超越人口统计学</h1>',
            '<h1 class="ar-title">零售AI客户细分：90天落地路线图</h1>',
            "duplicate H1 / identical card",
        ),
        (
            '<meta name="description" content="利用AI和行为数据的高级细分策略。了解聚类算法、动态细分和个性化。">',
            '<meta name="description" content="零售AI客户细分的90天落地路线图：整合行为数据、上线第一个受治理的客群、衡量增量毛利，再扩大到人口统计之外的细分。">',
            "generic description",
        ),
    ],
    "zh-hk/blog/articles/ai-customer-segmentation-retail-20260117.html": [
        (
            "<title>零售AI客戶細分：超越人口統計學 | Beehive Strategy</title>",
            "<title>零售AI客戶細分：90天落地路線圖 | Beehive Strategy</title>",
            "duplicate title",
        ),
        (
            '<h1 class="ar-title">零售AI客戶細分：超越人口統計學</h1>',
            '<h1 class="ar-title">零售AI客戶細分：90天落地路線圖</h1>',
            "duplicate H1 / identical card",
        ),
        (
            '<meta name="description" content="運用AI與行為數據的進階客戶細分策略。了解聚類演算法、動態細分及個人化。">',
            '<meta name="description" content="零售AI客戶細分的90天落地路線圖：整合行為數據、上線第一個受治理的客群、衡量增量毛利，再擴大至人口統計以外的細分。">',
            "generic description",
        ),
    ],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    changed = misses = 0
    for rel, pairs in FIXES.items():
        path = ROOT / rel
        if not path.exists():
            print(f"  ! missing {rel}")
            continue
        src = path.read_text(encoding="utf-8")
        out = src
        hits = []
        for old, new, reason in pairs:
            if old in out:
                out = out.replace(old, new, 1)
                hits.append(reason)
            elif new not in out:
                misses += 1
                print(f"  ? anchor not found: {rel} :: {reason}")
        if out != src:
            changed += 1
            print(f"  + {rel:70s} {', '.join(hits)}")
            if args.apply:
                dest = BACKUP / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
                path.write_text(out, encoding="utf-8")

    print(f"\n{'APPLIED' if args.apply else 'DRY-RUN'} changed={changed} missed_anchors={misses}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
