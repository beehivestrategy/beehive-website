#!/usr/bin/env python3
"""Word-safe OG card renderer with a clean abstract graphic.

Started as a repair for the 12 fallback cards whose character-level wrapping
split English words ("Embed/dings", "transfor/m"). Kenneth approved a site-wide
rollout on 2026-12-01: every article OG card now uses this renderer, the shared
abstract IBM-blue graphic, and a fresh cache stamp.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
BACKUP = WORKSPACE / ".workbuddy/social_card_backups/2026-12-01"
BACKUP_ALL = WORKSPACE / ".workbuddy/social_card_backups/2026-12-01-all"
OLD_STAMP = "20261127.01"
PREV_STAMP = "20261201.01"
PREV2_STAMP = "20261201.02"
NEW_STAMP = "20261207.01"
ALL_STAMPS = ("20261121.01", "20261123.01", OLD_STAMP, PREV_STAMP, PREV2_STAMP, NEW_STAMP)

SHARP_NODE_MODULES = WORKSPACE / "_vault_backups/node_modules-sharp-temp-20261123"

W, H = 1200, 630
INK, SLATE, MUTED = "#101828", "#4A5568", "#8B94A8"
BLUE, BLUE_D = "#0F62FE", "#0043CE"
F_ARIAL = "/System/Library/Fonts/Supplemental/Arial.ttf"
F_ARIAL_B = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
F_CJK = "/System/Library/Fonts/Hiragino Sans GB.ttc"
F_CJK_B = "/System/Library/Fonts/STHeiti Medium.ttc"

TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-./]*|[^\s]")
ASCII_RUN = re.compile(r"^[A-Za-z0-9]")


def font(lang: str, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    if lang.startswith("zh"):
        return ImageFont.truetype(F_CJK_B if bold else F_CJK, size, index=0)
    return ImageFont.truetype(F_ARIAL_B if bold else F_ARIAL, size)


def tokens(text: str, lang: str) -> list[str]:
    out: list[str] = []
    for m in TOKEN_RE.finditer((text or "").strip()):
        t = m.group()
        if lang.startswith("zh") and not ASCII_RUN.match(t):
            out.extend(list(t))  # CJK breaks between characters, never inside latin words
        else:
            out.append(t)
    return out


def separator(lang: str, cur: str, nxt: str) -> str:
    if lang.startswith("zh") and not (ASCII_RUN.match(cur[-1:]) and ASCII_RUN.match(nxt[:1])):
        return ""
    if nxt[:1] in ",.;:!?%)]}’'":
        return ""
    if cur[-1:] in "([{":
        return ""
    return " "


def wrap(draw: ImageDraw.ImageDraw, text: str, f, max_w: int, max_lines: int, lang: str) -> list[str] | None:
    lines: list[str] = []
    cur = ""
    for t in tokens(text, lang):
        cand = t if not cur else cur + separator(lang, cur, t) + t
        if draw.textlength(cand, font=f) <= max_w:
            cur = cand
            continue
        if cur:
            lines.append(cur)
            cur = t
            if len(lines) > max_lines:
                return None
        else:
            cur = t
        if draw.textlength(cur, font=f) > max_w:
            return None  # single token too wide -> caller shrinks the font
    if cur:
        lines.append(cur)
    return lines if len(lines) <= max_lines else None


def fit_lines(draw, text: str, lang: str, max_w: int, max_lines: int,
              max_size: int, min_size: int, bold: bool) -> tuple[list[str], ImageFont.FreeTypeFont]:
    for size in range(max_size, min_size - 1, -2):
        f = font(lang, size, bold)
        lines = wrap(draw, text, f, max_w, max_lines, lang)
        if lines:
            return lines, f
    # Last resort: keep the smallest font and truncate at a token boundary.
    f = font(lang, min_size, bold)
    lines = []
    cur = ""
    for t in tokens(text, lang):
        cand = t if not cur else cur + separator(lang, cur, t) + t
        if draw.textlength(cand, font=f) <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = t
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines and cur:
        lines.append(cur)
    lines = lines[:max_lines]
    last = lines[-1]
    while last and draw.textlength(last + "…", font=f) > max_w:
        last = last[:-1]
    lines[-1] = last.rstrip(" ,;:·") + "…"
    return lines, f


def top_join(draw, text: str, f, max_w: int) -> str:
    if draw.textlength(text, font=f) <= max_w:
        return text
    out = text
    while out and draw.textlength(out + "…", font=f) > max_w:
        out = out[:-1]
    return out.rstrip(" ,;:·") + "…"


def render_diagram(lang: str, slug: str) -> Image.Image | None:
    # Kenneth 2026-12-01: the article's own diagram is an unreadable table at
    # social-card size. Use the shared abstract IBM-blue graphic instead.
    candidates = [
        ROOT / "assets/blog/svg" / f"{slug}.svg",
        ROOT / "assets/blog/svg/en" / f"{slug}.svg",
        ROOT / "assets/blog/svg" / lang / f"{slug}.svg",
    ]
    src = next((p for p in candidates if p.exists()), None)
    if not src:
        return None
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "diagram.png"
        env = dict(os.environ)
        env["NODE_PATH"] = str(SHARP_NODE_MODULES)
        code = (
            "const sharp=require('sharp');"
            f"sharp({json.dumps(str(src))},{{density:180}})"
            ".resize(860,484,{fit:'fill',background:'#ffffff'})"
            ".png().toFile(" + json.dumps(str(out)) + ")"
        )
        r = subprocess.run(["node", "-e", code], env=env, capture_output=True, text=True, timeout=60)
        if r.returncode != 0 or not out.exists():
            print("  diagram render failed:", r.stderr[:200])
            return None
        return Image.open(out).convert("RGBA")


def batch_render_graphics(slugs: list[str], out_dir: Path) -> dict[str, Path]:
    """Render every root abstract SVG in one Node process (fast enough for 1,350)."""
    manifest = {}
    for slug in slugs:
        src = ROOT / "assets/blog/svg" / f"{slug}.svg"
        if src.exists():
            manifest[slug] = str(src)
    out_dir.mkdir(parents=True, exist_ok=True)
    mf = out_dir / "manifest.json"
    mf.write_text(json.dumps(manifest), encoding="utf-8")
    env = dict(os.environ)
    env["NODE_PATH"] = str(SHARP_NODE_MODULES)
    r = subprocess.run(
        ["node", str(ROOT / "scripts/render_diagram_batch.js"), str(mf), str(out_dir)],
        env=env, capture_output=True, text=True, timeout=600,
    )
    if r.returncode != 0:
        raise RuntimeError("batch graphic render failed: " + r.stderr[:500])
    return {slug: out_dir / f"{slug}.png" for slug in manifest}


def render_card(lang: str, slug: str, title: str, desc: str, section: str, date: str,
                graphic_path: Path | None = None) -> Path:
    img = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(img)
    for y in range(H):
        k = min((y / H) * 0.58 + (0.32 if y > H * 0.58 else 0.0), 1.0)
        c = tuple(int(255 + (v - 255) * k) for v in (240, 244, 254))
        d.line((0, y, W, y), fill=c)

    wash = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wash)
    wd.ellipse((W - 320, -280, W + 200, 250), fill=(15, 98, 254, 14))
    wd.ellipse((W - 400, H - 200, W + 120, H + 260), fill=(0, 67, 206, 10))
    img = Image.alpha_composite(img.convert("RGBA"), wash).convert("RGB")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 9, H - 1), fill=BLUE)

    LEFT = 72
    RIGHT_W = 618

    eyebrow = "  ·  ".join(x for x in (section or "Beehive Strategy", date) if x)
    f_eye = font(lang, 20, True)
    d.text((LEFT, 84), top_join(d, eyebrow, f_eye, RIGHT_W), font=f_eye, fill=BLUE)

    t_lines, f_title = fit_lines(d, title, lang, RIGHT_W, 3, 52, 34, True)
    ty = 142
    for line in t_lines:
        d.text((LEFT, ty), line, font=f_title, fill=INK)
        ty += (f_title.size + 12)

    d_lines, f_desc = fit_lines(d, desc, lang, RIGHT_W, 2, 25, 19, False)
    sy = max(ty + 20, 318)
    for line in d_lines:
        d.text((LEFT, sy), line, font=f_desc, fill=SLATE)
        sy += f_desc.size + 12

    d.rectangle((LEFT, H - 132, LEFT + 120, H - 127), fill=BLUE)
    f_brand = font(lang, 27, True)
    f_domain = font(lang, 21)
    d.text((LEFT, H - 110), "Beehive Strategy", font=f_brand, fill=INK)
    d.text((LEFT, H - 70), "beehivestrategy.com", font=f_domain, fill=MUTED)

    diagram = (Image.open(graphic_path).convert("RGBA")
               if graphic_path and graphic_path.exists() else render_diagram(lang, slug))
    if diagram:
        panel = Image.new("RGBA", (430, 306), (255, 255, 255, 246))
        pd = ImageDraw.Draw(panel)
        pd.rounded_rectangle((0, 0, 429, 305), radius=16, fill=(255, 255, 255, 246),
                             outline=(221, 229, 245, 255), width=2)
        art = diagram.resize((406, 228), Image.Resampling.LANCZOS)
        panel.alpha_composite(art, (12, 39))
        img.paste(panel, (720, 92), panel)

    out = ROOT / "assets/blog/social" / lang / f"{slug}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    return out


def article_meta(path: Path) -> dict:
    s = path.read_text(encoding="utf-8", errors="ignore")
    def grab(pattern: str, default: str = "") -> str:
        m = re.search(pattern, s, re.I | re.S)
        return html.unescape(m.group(1)).strip() if m else default
    title = grab(r"<title>(.*?)</title>")
    title = re.sub(r"\s*\|\s*Beehive.*$", "", title)
    desc = grab(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"') or \
           grab(r'<meta[^>]+name="description"[^>]+content="([^"]*)"')
    date = grab(r'<meta[^>]+property="article:published_time"[^>]+content="([^"]*)"')[:10]
    section = grab(r'<meta[^>]+property="article:section"[^>]+content="([^"]*)"') or "Beehive Strategy"
    return {"path": path, "title": title, "description": desc, "date": date, "section": section}


def targets(force: bool = False) -> list[Path]:
    roots = [ROOT / "blog/articles", ROOT / "zh-cn/blog/articles", ROOT / "zh-hk/blog/articles"]
    stamps = ALL_STAMPS if force else (OLD_STAMP,)
    return sorted(p for root in roots for p in root.glob("*.html")
                  if any(s in p.read_text(errors="ignore") for s in stamps))


def all_targets() -> list[Path]:
    roots = [ROOT / "blog/articles", ROOT / "zh-cn/blog/articles", ROOT / "zh-hk/blog/articles"]
    return sorted(p for root in roots for p in root.glob("*.html"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true", help="include cards already migrated to the new stamp")
    ap.add_argument("--all", action="store_true", help="regenerate every article OG card on the site")
    ap.add_argument("--slug", action="append", help="limit to one or more slugs (repeatable)")
    args = ap.parse_args()

    files = all_targets() if args.all else targets(force=args.force)
    if getattr(args, "slug", None):
        wanted = set(args.slug)
        files = [p for p in files if p.stem in wanted]
    if not files:
        print("no articles matched; nothing to do")
        return

    backup_root = BACKUP_ALL if args.all else BACKUP
    report = []

    def process(graphic_map: dict[str, Path] | None = None) -> None:
        for n, path in enumerate(files, 1):
            rel = path.relative_to(ROOT)
            lang = rel.parts[0] if rel.parts[0] in ("zh-cn", "zh-hk") else "en"
            slug = path.stem
            meta = article_meta(path)
            image = ROOT / "assets/blog/social" / lang / f"{slug}.jpg"
            img_backup = backup_root / "images" / lang / f"{slug}.jpg"
            html_backup = backup_root / "html" / rel
            if args.apply:
                img_backup.parent.mkdir(parents=True, exist_ok=True)
                html_backup.parent.mkdir(parents=True, exist_ok=True)
                if image.exists() and not img_backup.exists():
                    shutil.copy2(image, img_backup)
                if not html_backup.exists():
                    shutil.copy2(path, html_backup)
                graphic = graphic_map.get(slug) if graphic_map else None
                out = render_card(lang, slug, meta["title"], meta["description"],
                                  meta["section"], meta["date"], graphic)
                s = path.read_text(encoding="utf-8")
                for old in ALL_STAMPS:
                    s = s.replace(old, NEW_STAMP)
                path.write_text(s, encoding="utf-8")
                image = out
            report.append({"lang": lang, "slug": slug, "title": meta["title"],
                           "image": str(image.relative_to(ROOT)), "exists": image.exists()})
            if n % 500 == 0:
                print(f"  processed {n}/{len(files)}", flush=True)

    if args.apply and args.all:
        with tempfile.TemporaryDirectory(prefix="og_graphics_") as td:
            graphics = batch_render_graphics(sorted({p.stem for p in files}), Path(td))
            print(f"rendered {len(graphics)} abstract graphics", flush=True)
            process(graphics)
    else:
        process()

    summary = {"mode": "apply" if args.apply else "dry-run",
               "scope": "all" if args.all else "fallback",
               "stamp": NEW_STAMP, "articles": len(files),
               "unique_slugs": len({r["slug"] for r in report}),
               "images": len(report),
               "missing": [r for r in report if not r["exists"]][:20],
               "sample": report[:6]}
    out = ROOT / "data/content_hub/OG_CARD_REDESIGN_2026-12-01.json"
    out.write_text(json.dumps({**summary, "rows": report}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
