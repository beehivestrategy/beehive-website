#!/usr/bin/env python3
"""
bump_assets.py — 统一刷新静态资源缓存戳

改动 styles.css / article.css / main.js 等共享资源后，必须同步刷新
页面里的 ?v= 查询串，否则浏览器逐页命中旧缓存（Kenneth 环境已多次踩坑）。

用法:
  python3 _v4/bump_assets.py [--apply]
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(ROOT, "website")

# 2026-11-13：main.js 新增无 scroll-timeline 引擎的入场动效兜底，统一刷新。
# 2026-11-20.03：main.js 语言切换器补移动菜单链接归一化（全站导航一致性）。
STAMP = "20261120.03"
# 2026-11-20.04：博客 hero/card/cover 图像重绘为统一 IBM 蓝色系（文件名不变，必须加戳）。
IMG_STAMP = "20261120.04"
# accenture.css 单独跟踪：设计系统改版频繁，且 3.5k 篇既有页（blog/industries/legacy）
# 不在 build_v4 的生成范围内，只能靠这里统一改戳，否则旧缓存会吃掉新样式。
# 2026-11-13：§20 全站背景纹理 + CSS 滚动联动动效；.16 修 390px 横向溢出。
# 2026-11-14：新闻/指南/资质/安全四页 ed-* 重设计 + 新增 ed-* helper 类（ed-stat-num 等）。
# 2026-11-14.02：§20 纹理降噪——8n+2 方格改 44px 浅灰(--tex-line-dark)、8n+7 竖向条纹由 6px 厚条改为 1px 细线@26px。
# 2026-11-14.03：背景全面调淡（blog hero/卡片方格 46→72px、--bl-grid-line alpha .035；
#   ed-hero 白点 26→42px、ed-section--alt 圆点 24→40px）；新增 §21 editorial 版式
#   （credentials/security/contact 重设计 + 真实 contact 表单）；补 industries 矩阵 ind-cell-t 等 helper。
# 2026-11-19：§24 hero visual + 差异化无标题卡片封面（blog 六页曾单独升 .05）。
#   2026-11-19.06：补 .lang-dropdown 兼容样式——550 个落地页语言切换器此前无样式
#   全展开重叠。本轮需全局 bump 到 .06 让所有落地页拿到新 CSS（Gate 10 签名只看
#   <main>，不含 head 的 ?v= 戳，故全量改戳不会触发结构硬拦）。
ACC_STAMP = "20261118.06"
# Favicon assets were rebuilt on 2026-11-06 (old PNGs were ~95% transparent).
# Core pages carry an explicit ?v= stamp so browsers cannot keep the blank icon.
FAV_STAMP = "20261204.02"
RULES = [
    (re.compile(r'(/css/(?:styles|article|article-anim|blog-new)\.css)\?v=[\w.]+'), r"\1?v=" + STAMP),
    (re.compile(r'(/js/(?:main|article|article-anim)\.js)\?v=[\w.]+'), r"\1?v=" + STAMP),
    # 2026-11-19：~156 篇旧页的 main.js 无 ?v= 戳，浏览器长期命中旧缓存。
    # 负向前瞻只补真正无戳的引用（有戳的已被上一条规则处理）。
    (re.compile(r'(/js/main\.js)(?!\?v=)'), r"\1?v=" + STAMP),
    (re.compile(r'(/css/accenture\.css)\?v=[\w.]+'), r"\1?v=" + ACC_STAMP),
    (re.compile(r'(/assets/images/(?:favicon-16x16|favicon-32x32|apple-touch-icon)\.png)\?v=[\w.]+'), r"\1?v=" + FAV_STAMP),
    (re.compile(r'(/favicon\.svg)\?v=[\w.]+'), r"\1?v=" + FAV_STAMP),
    # legacy-bridge 2026-11-20：§14.9 博客索引 v7（收起 dashboard 尾部，保留窄浏览条）
    # 2026-11-26.01：文章页 CTA 蓝底改浅色文字（标题/正文/次按钮/统计卡）。
    (re.compile(r'(/css/legacy-bridge\.css)\?v=[\w.]+'), r"\1?v=20261126.01"),
    # 2026-11-20.04：所有衍生图像改蓝色统一色系；同名文件必须靠 ?v= 破缓存。
    (re.compile(r'(/assets/blog/(?:cards|covers|svg)/[^"\' )]+?\.(?:jpg|svg))(?:\?v=[\w.]+)?'),
     r"\1?v=" + IMG_STAMP),
]
SKIP_FIRST = {"_chrome", "_batch_pipeline"}
# verify_site Gate 10 历史豁免页：改戳也算 touched，会被三语同步闸门硬拦。
# 这些页继续由 main.js 运行时兜底，不参与资产戳刷新。
SKIP_FILES = {
    "index.html", "solution.html",
    "zh-cn/index.html", "zh-cn/solution.html",
    "zh-hk/index.html", "zh-hk/solution.html",
}


def targets():
    for dp, dn, fn in os.walk(WEB):
        rel = os.path.relpath(dp, WEB)
        parts = [] if rel == "." else rel.split(os.sep)
        if any(p.startswith("_") for p in parts):
            continue
        if parts and parts[0] in SKIP_FIRST:
            continue
        for f in fn:
            if not f.endswith(".html"):
                continue
            rel = f if not parts else "/".join(parts + [f])
            if rel in SKIP_FILES:
                continue
            yield os.path.join(dp, f)


def main():
    apply = "--apply" in sys.argv
    n = 0
    for p in targets():
        with open(p, encoding="utf-8", errors="ignore") as f:
            s = f.read()
        new = s
        for pat, rep in RULES:
            new = pat.sub(rep, new)
        if new != s:
            n += 1
            if apply:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(new)
    print("bumped %d pages | MODE=%s" % (n, "APPLIED" if apply else "DRY-RUN"))


if __name__ == "__main__":
    main()
