#!/usr/bin/env python3
"""Gate: blog index card standard + icon-only share controls.

Kenneth 2026-12-04: every index card must be its own abstract hero art, never
the article's five-step workflow diagram, and every share action must be an
icon rather than a text link.

Run standalone or from verify_site.py. Exit 1 on any violation.
"""

from __future__ import annotations

import hashlib
import pathlib
import re
import sys

WEB = pathlib.Path(__file__).resolve().parents[1] / "website"
INDEXES = ["blog/index.html", "zh-cn/blog/index.html", "zh-hk/blog/index.html"]
ARTICLE_DIRS = ["blog/articles", "zh-cn/blog/articles", "zh-hk/blog/articles"]
CARD_RE = re.compile(r"/assets/blog/cards/([^\"'?]+)\.jpg")
SHARE_RE = re.compile(r'<div class="ar-share"([^>]*)>([\s\S]*?)</div>')
TEXT_RE = re.compile(r">\s*(?:Share on (?:LinkedIn|X|WhatsApp|Facebook)|LinkedIn|WhatsApp|Facebook|Copy link)\s*<")


def check(web: pathlib.Path = WEB) -> list[str]:
    problems: list[str] = []
    slugs: set[str] = set()
    for rel in INDEXES:
        path = web / rel
        if not path.exists():
            problems.append(f"missing index: {rel}")
            continue
        found = set(CARD_RE.findall(path.read_text(encoding="utf-8", errors="ignore")))
        slugs |= found
        if len(found) < 1300:
            problems.append(f"{rel}: only {len(found)} card refs")
    if not slugs:
        return problems + ["no card references found"]

    missing = [s for s in slugs if not (web / "assets/blog/cards" / f"{s}.jpg").exists()]
    if missing:
        problems.append(f"{len(missing)} card JPGs missing (e.g. {missing[0]})")

    no_art = [s for s in slugs if not (web / "assets/blog/card-art" / f"{s}.svg").exists()]
    if no_art:
        problems.append(f"{len(no_art)} card-art SVGs missing (e.g. {no_art[0]})")

    workflow = []
    for s in list(slugs):
        p = web / "assets/blog/card-art" / f"{s}.svg"
        if not p.exists():
            continue
        src = p.read_text(encoding="utf-8", errors="ignore")
        vb = re.search(r'viewBox="([^"]+)"', src)
        texts = len(re.findall(r"<text", src))
        if not vb or vb.group(1).strip() != "0 0 800 450" or texts > 1:
            workflow.append(s)
    if workflow:
        problems.append(
            f"{len(workflow)} cards are not the abstract 800x450 hero art (e.g. {workflow[0]})"
        )

    hashes = [hashlib.md5((web / "assets/blog/cards" / f"{s}.jpg").read_bytes()).hexdigest()
              for s in slugs if (web / "assets/blog/cards" / f"{s}.jpg").exists()]
    if hashes:
        unique_ratio = len(set(hashes)) / len(hashes)
        if unique_ratio < 0.999:
            problems.append(f"card uniqueness {unique_ratio:.3%} below 99.9%")

    missing_figures = 0
    missing_section = 0
    for base in ARTICLE_DIRS:
        for p in (web / base).glob("*.html"):
            s = p.read_text(encoding="utf-8", errors="ignore")
            if "article:section" not in s or '"articleSection"' not in s:
                missing_section += 1
            for lang, slug in re.findall(r"/assets/blog/svg/(en|zh-cn|zh-hk)/([a-z0-9-]+)\.svg", s):
                if not (web / "assets/blog/svg" / lang / f"{slug}.svg").exists():
                    missing_figures += 1
    if missing_figures:
        problems.append(f"{missing_figures} article diagram images are missing")
    if missing_section:
        problems.append(f"{missing_section} article pages lack article:section metadata")

    serif_svgs = 0
    for svg in (web / "assets/blog/svg").rglob("*.svg"):
        head = svg.read_bytes()[:4096].decode("utf-8", errors="ignore")
        m = re.search(r"<svg\b[^>]*>", head)
        if not m or "font-family=" not in m.group(0):
            serif_svgs += 1
    if serif_svgs:
        problems.append(f"{serif_svgs} diagram SVGs have no font-family")

    for served, indexed in (("blog.html", "blog/index.html"),
                            ("zh-cn/blog.html", "zh-cn/blog/index.html"),
                            ("zh-hk/blog.html", "zh-hk/blog/index.html")):
        a = (web / served).read_text(encoding="utf-8", errors="ignore")
        b = (web / indexed).read_text(encoding="utf-8", errors="ignore")
        dates_a = re.findall(r'data-date="([^"]+)"', a)
        dates_b = re.findall(r'data-date="([^"]+)"', b)
        if dates_a != dates_b:
            problems.append(f"{served} is out of sync with {indexed} ({len(dates_a)} vs {len(dates_b)} cards)")

    redirect_lines = [l.strip() for l in (web / "_redirects").read_text(
        encoding="utf-8", errors="ignore").splitlines() if l.strip() and not l.lstrip().startswith("#")]
    catch_all = "/* /404.html 404"
    if redirect_lines and redirect_lines[-1] != catch_all:
        problems.append("redirect catch-all /* /404.html 404 must be the final _redirects rule")
    if len(redirect_lines) > 2000:
        problems.append(f"_redirects has {len(redirect_lines)} rules (Cloudflare static limit 2000)")
    seen_dynamic = False
    for line in redirect_lines:
        if line == catch_all:
            continue
        fields = line.split()
        if len(fields) < 3:
            continue
        is_dynamic = "*" in fields[0] or ":" in fields[0]
        if is_dynamic:
            seen_dynamic = True
        elif seen_dynamic:
            problems.append("static redirect appears after a dynamic rule; Cloudflare will drop it")
            break

    legacy_links = 0
    for p in web.rglob("*.html"):
        rel = p.relative_to(web).as_posix()
        if rel.startswith(("_previews/", "_chrome/", "node_modules/", "templates/", "workbuddy/", "data/", "scripts/", "_batch_pipeline/", "beehive-homepage-draft/", "seo-audit-summary/")):
            continue
        s = p.read_text(encoding="utf-8", errors="ignore")
        legacy_links += len(re.findall(r'href="(/[^\"]+\.html)"', s))
        legacy_links += len(re.findall(r'href="(/zh-tw/[^\"]*)"', s))
    if legacy_links:
        problems.append(f"{legacy_links} internal links still use .html or /zh-tw/ legacy URLs")

    sys.path.insert(0, str(web / "scripts"))
    import rebuild_v9  # noqa: E402

    expected_stamp = rebuild_v9.ASSET_V
    stale_stamps = 0
    for p in web.rglob("*.html"):
        rel = p.relative_to(web).as_posix()
        if rel.startswith(("_previews/", "_chrome/", "node_modules/", "templates/", "workbuddy/", "data/", "scripts/", "_batch_pipeline/")):
            continue
        s = p.read_bytes()[:131072].decode("utf-8", errors="ignore")
        for url_stamp in re.findall(r"/assets/blog/(?:cards|svg|social)/[^\"?]+\?v=([\w.]+)", s):
            if url_stamp != expected_stamp:
                stale_stamps += 1
    if stale_stamps:
        problems.append(f"{stale_stamps} blog image URLs use a stale stamp (want {expected_stamp})")

    no_favicon = unstamped = 0
    for p in web.rglob("*.html"):
        rel = p.relative_to(web).as_posix()
        if rel.startswith(("_previews/", "_chrome/", "node_modules/", "templates/", "workbuddy/", "data/", "scripts/", "_batch_pipeline/")):
            continue
        head = p.read_bytes()[:131072].decode("utf-8", errors="ignore")
        if "/favicon.svg?v=" not in head:
            no_favicon += 1
        for m in re.finditer(r'rel="(?:icon|shortcut icon)"[^>]*href="([^"]+)"', head, re.I):
            if "?v=" not in m.group(1):
                unstamped += 1
    if no_favicon:
        problems.append(f"{no_favicon} pages lack the SVG favicon link")
    if unstamped:
        problems.append(f"{unstamped} icon links have no cache stamp")

    blocks = 0
    bad_text = bad_svg = no_css = 0
    for base in ARTICLE_DIRS:
        for p in (web / base).glob("*.html"):
            s = p.read_text(encoding="utf-8", errors="ignore")
            for m in SHARE_RE.finditer(s):
                if "share-linkedin" not in m.group(2):
                    continue
                blocks += 1
                block = m.group(0)
                if "<svg" not in block:
                    bad_svg += 1
                if TEXT_RE.search(block):
                    bad_text += 1
                if "article-layout.css" not in s:
                    no_css += 1
    if blocks < 4000:
        problems.append(f"only {blocks} share blocks found")
    if bad_svg:
        problems.append(f"{bad_svg} share blocks are not icon-based")
    if bad_text:
        problems.append(f"{bad_text} share blocks still contain visible text labels")
    if no_css:
        problems.append(f"{no_css} article pages with share blocks lack article-layout.css")
    return problems


def main() -> int:
    issues = check()
    if issues:
        for i in issues:
            print("❌", i)
        return 1
    print("✅ card & share standard PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
