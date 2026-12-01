#!/usr/bin/env python3
"""Generate the 12 missing 1200x630 social share cards and correct their meta.

Style mirrors scripts/render_social_cards.js: white -> #F0F4FE wash, blue left
bar, section eyebrow, large localised headline, one-line summary, the article's
own diagram on the right, and the Beehive Strategy wordmark footer.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / "data/content_hub/ARTICLE_V9_COMPLIANCE_AUDIT_2026-11-27.json"
SOCIAL = ROOT / "assets/blog/social"
SVG = ROOT / "assets/blog/svg"
BASE = "https://www.beehivestrategy.com"

W, H = 1200, 630
INK, SLATE, MUTED = "#101828", "#4A5568", "#8B94A8"
BLUE, BLUE_D = "#0F62FE", "#0043CE"
F_ARIAL = "/System/Library/Fonts/Supplemental/Arial.ttf"
F_ARIAL_B = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
F_CJK = "/System/Library/Fonts/Hiragino Sans GB.ttc"
F_CJK_B = "/System/Library/Fonts/STHeiti Medium.ttc"


def font(lang: str, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    if lang.startswith("zh"):
        return ImageFont.truetype(F_CJK_B if bold else F_CJK, size, index=0)
    return ImageFont.truetype(F_ARIAL_B if bold else F_ARIAL, size)


def fit_lines(draw: ImageDraw.ImageDraw, text: str, f, max_w: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    cur = ""
    for ch in text:
        trial = cur + ch
        if draw.textlength(trial, font=f) > max_w and cur:
            lines.append(cur.rstrip())
            cur = ch
        else:
            cur = trial
    if cur:
        lines.append(cur.rstrip())
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and draw.textlength(last + "…", font=f) > max_w:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


def render_card(lang: str, slug: str, title: str, description: str, section: str, date: str) -> Path:
    out_dir = SOCIAL / lang
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{slug}.jpg"

    img = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(img)
    for y in range(H):
        k = (y / H) * 0.55 + (0.35 if y > H * 0.6 else 0.0)
        c = tuple(int(255 + (a - 255) * min(k, 1.0)) for a in (240, 244, 254))
        d.line((0, y, W, y), fill=c)

    wash = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wash)
    wd.ellipse((W - 300, -260, W + 220, 260), fill=(15, 98, 254, 12))
    wd.ellipse((W - 380, H - 180, W + 100, H + 260), fill=(0, 67, 206, 10))
    img = Image.alpha_composite(img.convert("RGBA"), wash).convert("RGB")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 9, H), fill=BLUE)

    eyebrow = "  ·  ".join(x for x in (section, date) if x)
    if eyebrow:
        d.text((72, 82), eyebrow, font=font(lang, 21, True), fill=BLUE)

    f_title = font(lang, 45, True)
    title_lines = fit_lines(d, title, f_title, 610, 2)
    y = 122
    for line in title_lines:
        d.text((70, y), line, font=f_title, fill=INK)
        y += 60

    f_desc = font(lang, 24)
    desc_y = max(258, y + 18)
    for line in fit_lines(d, description, f_desc, 610, 3)[:2]:
        d.text((72, desc_y), line, font=f_desc, fill=SLATE)
        desc_y += 36

    # article diagram, inside a soft rounded panel
    src = SVG / lang / f"{slug}.svg"
    if not src.exists():
        src = SVG / "en" / f"{slug}.svg"
    if src.exists():
        svg = src.read_text(encoding="utf-8")
        with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as tf:
            patched = re.sub(r'font-family="[^"]*"', 'font-family="Arial"', svg)
            # ImageMagick's MSVG renderer paints SVG gradients black; the cards
            # use a flat white preview background instead.
            patched = re.sub(r'fill="url\(#[^)]*\)"', 'fill="#ffffff"', patched)
            tf.write(patched)
            tmp_svg = Path(tf.name)
        tmp_png = tmp_svg.with_suffix(".png")
        try:
            subprocess.run(
                ["magick", "-font", F_ARIAL, "-background", "white", str(tmp_svg),
                 "-resize", "840x472", str(tmp_png)],
                check=True, capture_output=True,
            )
            panel = Image.new("RGBA", (450, 300), (255, 255, 255, 235))
            pd = ImageDraw.Draw(panel)
            pd.rounded_rectangle((0, 0, 449, 299), radius=16, fill=(255, 255, 255, 248),
                                 outline=(221, 229, 245, 255), width=2)
            diagram = Image.open(tmp_png).convert("RGBA").resize((420, 236), Image.Resampling.LANCZOS)
            panel.alpha_composite(diagram, (15, 32))
            img.paste(panel, (708, 96), panel)
        finally:
            tmp_svg.unlink(missing_ok=True)
            tmp_png.unlink(missing_ok=True)

    d = ImageDraw.Draw(img)
    d.rectangle((72, 468, 182, 473), fill=BLUE)
    d.text((70, 490), "Beehive Strategy", font=font(lang, 27, True), fill=INK)
    d.text((70, 532), "beehivestrategy.com", font=font(lang, 22), fill=MUTED)

    img.save(out, "JPEG", quality=82, optimize=True, progressive=True)
    return out


def meta_fix(source: str, lang: str, slug: str) -> str:
    url = f"{BASE}/assets/blog/social/{lang}/{slug}.jpg?v=20261127.01"
    source = re.sub(
        r'(<meta[^>]+(?:property="og:image"|name="twitter:image")[^>]+content=")[^"]+(")',
        lambda m: m.group(1) + url + m.group(2), source, flags=re.I,
    )
    return source


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    data = json.loads(AUDIT.read_text(encoding="utf-8"))
    targets = [r for r in data["rows"] if "social_card" in r["failed"]]
    report = []
    for r in targets:
        path = ROOT / r["source_path"]
        lang = r["lang"]
        slug = path.stem
        s = path.read_text(encoding="utf-8", errors="ignore")
        title = html.unescape(re.search(r"<title>(.*?)</title>", s, re.S).group(1))
        title = re.sub(r"\s*\|\s*Beehive.*$", "", title).strip()
        desc_m = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"', s, re.I)
        if not desc_m:
            desc_m = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]*)"', s, re.I)
        desc = html.unescape(desc_m.group(1)).strip() if desc_m else title
        date_m = re.search(r'<meta[^>]+property="article:published_time"[^>]+content="([^"]+)"', s, re.I)
        date = date_m.group(1)[:10] if date_m else ""
        section = "Beehive Strategy"
        if args.apply:
            out = render_card(lang, slug, title, desc, section, date)
            fixed = meta_fix(s, lang, slug)
            path.write_text(fixed, encoding="utf-8")
        else:
            out = SOCIAL / lang / f"{slug}.jpg"
        report.append({
            "lang": lang, "slug": slug, "path": str(path.relative_to(ROOT)),
            "image": str(out.relative_to(ROOT)), "image_exists": out.exists(),
        })
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", "count": len(report),
                      "results": report}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
