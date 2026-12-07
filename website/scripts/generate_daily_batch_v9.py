#!/usr/bin/env python3
"""Render a WorkBuddy-authored three-post daily batch into the approved v9 site.

Content is authored by WorkBuddy (never OpenRouter) and placed as three JSON
payload files under website/data/content_hub/daily_payloads/<YYYY-MM-DD>/:
  s1.json, s2.json, s3.json

Each file has the shape:
  {"slug": {"published","modified","slot","pillar","payload":{EN},"zh_cn":{...}}}

This script validates word bands, renders all three languages, creates the
abstract card art and OG cards, refreshes index/sitemap/llms, and runs every
gate. It exits non-zero before any commit if a gate fails.
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
ROOT = WEB.parent
sys.path.insert(0, str(WEB / "scripts"))

import rebuild_v9 as R  # noqa: E402

PAYLOAD_ROOT = WEB / "data/content_hub/daily_payloads"
FAV_STAMP = "20261204.02"
DIAGRAM_STAMP = "20261205.01"
SLOTS = ["s1", "s2", "s3"]


def coerce_shape(p: dict) -> dict:
    """Accept common payload key variants before normalise() drops a block."""
    matrix = p.get("matrix")
    if isinstance(matrix, dict) and "cols" in matrix and "head" not in matrix:
        matrix["head"] = matrix.pop("cols")
    steps = p.get("flow", {}).get("steps")
    if steps and isinstance(steps[0], str):
        p["flow"]["steps"] = [
            {"name": f"Step {i + 1:02d}", "text": text} for i, text in enumerate(steps)
        ]
    phases = p.get("roadmap", {}).get("phases")
    if phases and all("title" not in x and "name" in x for x in phases):
        p["roadmap"]["phases"] = [
            {"period": f"Phase {i + 1}", "title": x["name"], "desc": x.get("detail", "")}
            for i, x in enumerate(phases)
        ]
    return p


def validate(payload: dict, lang: str) -> None:
    if lang == "en":
        words = R.count_en_words(R.body_text(payload))
        if not 2000 <= words <= 3000:
            raise SystemExit(f"EN body {words} words outside 2000-3000")
    else:
        chars = R.count_cjk(R.body_text(payload))
        if not 3500 <= chars <= 5000:
            raise SystemExit(f"{lang} body {chars} CJK chars outside 3500-5000")


def load_payloads(date_str: str) -> list[tuple[str, dict]]:
    folder = PAYLOAD_ROOT / date_str
    out = []
    for slot in SLOTS:
        path = folder / f"{slot}.json"
        if not path.exists():
            raise SystemExit(f"missing WorkBuddy payload: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if len(data) != 1:
            raise SystemExit(f"{path}: expected exactly one top-level slug")
        slug, item = next(iter(data.items()))
        for key in ("published", "modified", "slot", "pillar", "payload", "zh_cn"):
            if key not in item:
                raise SystemExit(f"{path}: missing key {key}")
        if item["published"] != date_str:
            raise SystemExit(f"{path}: published {item['published']} != {date_str}")
        out.append((slug, item))
    slugs = [s for s, _ in out]
    if len(set(slugs)) != 3:
        raise SystemExit("duplicate slug in daily batch")
    return out


def load_heroes():
    spec = importlib.util.spec_from_file_location("gah", WEB / "scripts/gen_article_heroes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_card(svg_text: str, out: Path) -> None:
    import cairosvg
    from PIL import Image

    png = cairosvg.svg2png(bytestring=svg_text.encode(), output_width=800, output_height=450)
    im = Image.open(io.BytesIO(png)).convert("RGB")
    left = (im.width - 600) // 2
    top = (im.height - 315) // 2
    im.crop((left, top, left + 600, top + 315)).save(out, quality=88)


def render_article(slug: str, item: dict, date_str: str, position: int, heroes) -> None:
    en = R.normalise(coerce_shape(item["payload"]))
    zh = R.normalise(coerce_shape(item["zh_cn"]))
    from opencc import OpenCC
    hk = R.payload_to_hk(zh, OpenCC("s2hk"))
    for lang, payload in (("en", en), ("zh-cn", zh), ("zh-hk", hk)):
        validate(payload, lang)
        path = R.DIRS[lang] / f"{slug}.html"
        if path.exists():
            raise SystemExit(f"duplicate article: {path}")
        svg_path = R.SVG_DIR[lang] / f"{slug}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        R.render_svg_diagram(payload, lang, svg_path)
        if lang == "en":
            R.render_svg_diagram(payload, lang, WEB / "assets/blog/svg" / f"{slug}.svg")
        html = R.render_html(lang, slug, date_str, payload, svg_path)
        if 'name="beehive-slot"' not in html:
            html = html.replace(
                '<meta name="viewport"',
                f'<meta name="beehive-slot" content="{item["slot"]}">\n'
                f'<meta name="beehive-pillar" content="{item["pillar"]}">\n'
                '<meta name="viewport"', 1)
        html = html.replace("article-layout.css?v=20261123.01",
                            f"article-layout.css?v={DIAGRAM_STAMP}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")

    art_dir = WEB / "assets/blog/card-art"
    art_dir.mkdir(parents=True, exist_ok=True)
    svg_text = heroes.make_svg(slug, en["category"], position)
    (art_dir / f"{slug}.svg").write_text(svg_text, encoding="utf-8")
    (WEB / "assets/blog/cards").mkdir(parents=True, exist_ok=True)
    make_card(svg_text, WEB / "assets/blog/cards" / f"{slug}.jpg")


def run(script: str, *args: str) -> None:
    result = subprocess.run([sys.executable, str(WEB / "scripts" / script), *args],
                            cwd=WEB, capture_output=True, text=True)
    print(f"{script}: rc={result.returncode}")
    print((result.stdout + result.stderr)[-500:])
    if result.returncode != 0:
        raise SystemExit(f"FAILED: {script}")


def main() -> int:
    if "--dry-run" in sys.argv:
        print("DRY-RUN: WorkBuddy payload renderer structure OK; no files written")
        return 0
    date_str = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    if "--date" in sys.argv:
        date_str = sys.argv[sys.argv.index("--date") + 1]

    batch = load_payloads(date_str)
    heroes = load_heroes()
    position = len(heroes.index_positions())
    for i, (slug, item) in enumerate(batch):
        render_article(slug, item, date_str, position + i, heroes)
        print(f"rendered {slug} [{item['slot']}/{item['pillar']}]")

    og = [sys.executable, str(WEB / "scripts" / "redesign_social_cards_v2.py"), "--apply", "--force"]
    for slug, _ in batch:
        og += ["--slug", slug]
    result = subprocess.run(og, cwd=WEB, capture_output=True, text=True)
    print(f"OG cards: rc={result.returncode}")
    if result.returncode != 0:
        raise SystemExit("FAILED: OG cards")

    run("backfill_daily_index.py", "--apply")
    # /blog, /zh-cn/blog and /zh-hk/blog are served from the root blog.html
    # files, not from blog/index.html. Sync them in the same batch or the
    # live index keeps serving yesterday's cards.
    subprocess.run([sys.executable, str(ROOT / "_v4" / "sync_blog_index.py"), "--apply"],
                   cwd=ROOT, check=True)
    run("patch_favicon_refs.py", "--apply")
    run("iconify_share_buttons.py", "--apply")
    run("gen_llms_txt.py")
    subprocess.run([sys.executable, str(ROOT / "_v4" / "build_sitemap.py"), "--apply"],
                   cwd=ROOT, check=True)

    gates = [
        [sys.executable, str(ROOT / "_v4" / "verify_card_share_standard.py")],
        [sys.executable, str(ROOT / "_v4" / "verify_v4.py")],
        [sys.executable, str(ROOT / "_v4" / "verify_site.py")],
        [sys.executable, str(WEB / "scripts" / "audit_article_compliance_v9.py")],
        [sys.executable, str(WEB / "scripts" / "verify_calendar_slots.py")],
    ]
    for cmd in gates:
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        name = Path(cmd[1]).name
        print(f"GATE {name}: rc={result.returncode}")
        print((result.stdout + result.stderr)[-400:])
        if result.returncode != 0:
            raise SystemExit(f"BATCH REJECTED by {name}")
    print(f"SUCCESS: {date_str} WorkBuddy batch rendered and validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
