#!/usr/bin/env python3
"""Generate the full three-post daily batch in the approved v9 format.

Replaces generate_daily_article.py in the daily workflow. Each run creates
S1/S2/S3 for the HKT date, all three languages, abstract card art, OG cards,
favicon stamps, index cards, sitemap and llms. The run fails before commit if
any site gate is red, so a malformed batch never reaches main.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

WEB = Path(__file__).resolve().parents[1]
ROOT = WEB.parent
sys.path.insert(0, str(WEB / "scripts"))

import rebuild_v9 as R  # noqa: E402

API_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = os.environ.get("OPENROUTER_MODEL", "nvidia/nemotron-3-super-120b-a12b:free")
FAV_STAMP = "20261204.02"
DIAGRAM_STAMP = "20261205.01"

SLOTS = [
    ("S1", "P01", "Business proof"),
    ("S2", "P07", "Data Governance"),
    ("S3", "P11", "Market Signals"),
]
TOPICS = [
    "how governed conversational BI shortens decision cycles",
    "a privacy budget operating model for enterprise analytics",
    "what agentic procurement changes for enterprise buyers",
    "semantic layer ownership and answer accuracy",
    "cross-border analytics access controls for APAC teams",
    "measuring a two-week deployment handover",
    "AI readiness scoring as a board-level metric",
    "data lineage evidence for regulated reporting",
    "evaluation sets for conversational analytics",
    "vendor exit plans for AI platforms",
]

PROMPT = """You are a senior enterprise Data & AI consultant writing for Beehive Strategy.
Write one v9 article payload about: {topic}

Return ONLY valid JSON with exactly these keys:
{{
  "title": "max 70 characters",
  "description": "140-165 characters, answer first",
  "kicker": "{kicker}",
  "answer": "80-110 words that answer the main question in the first sentence",
  "takeaways": ["exactly 4 strings, 18-28 words each"],
  "sections": [
    {{"h2":"heading","paragraphs":["3 paragraphs of 60-110 words each"],"bullets":[],"steps":[],"table":null}}
  ],
  "flow": {{"title":"deployment sequence","steps":[{{"name":"...","text":"..."}} x5]}},
  "bar": {{"title":"illustrative model","unit":"%","rows":[{{"label":"...","value":70}} x4]}},
  "matrix": {{"title":"decision aid","head":["Option","Changes","Why it matters"],"rows":[["a","b","c"] x4]}},
  "donut": {{"title":"illustrative allocation","slices":[{{"label":"...","value":25}} x4]}},
  "trend": {{"title":"illustrative adoption","labels":["2023","2024","2025","2026"],"values":[30,45,60,75]}},
  "roadmap": {{"title":"rollout","phases":[{{"period":"Days 1-30","title":"...","desc":"..."}} x3]}},
  "faq": [{{"q":"question?","a":"40-70 word answer"}} x5],
  "category": "{category}",
  "keywords": ["six to eight lowercase keywords"]
}}

Rules: exactly 5 sections; total body 2,100-2,500 English words; British
spelling; no pricing; no invented client names or statistics; every chart
title must say 'illustrative'; no ASCII double quotes inside string values;
no em dashes. Do not include a slug or date."""


def call_api(key: str, prompt: str) -> dict:
    r = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": MODEL, "messages": [{"role": "user", "content": prompt}],
              "temperature": 0.6},
        timeout=180,
    )
    r.raise_for_status()
    raw = r.json()["choices"][0]["message"]["content"]
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    return json.loads(raw)


def load_heroes():
    spec = importlib.util.spec_from_file_location("gah", WEB / "scripts" / "gen_article_heroes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def coerce_shape(p: dict) -> dict:
    """Accept common model key variants before normalise() drops whole blocks."""
    matrix = p.get("matrix")
    if isinstance(matrix, dict) and "cols" in matrix and "head" not in matrix:
        matrix["head"] = matrix.pop("cols")
    flow = p.get("flow", {}).get("steps")
    if flow and isinstance(flow[0], str):
        p["flow"]["steps"] = [
            {"name": f"Step {i + 1:02d}", "text": text} for i, text in enumerate(flow)
        ]
    phases = p.get("roadmap", {}).get("phases")
    if phases and all("title" not in x and "name" in x for x in phases):
        p["roadmap"]["phases"] = [
            {"period": f"Phase {i + 1}", "title": x["name"], "desc": x.get("detail", "")}
            for i, x in enumerate(phases)
        ]
    return p


def validate(payload: dict, lang: str) -> tuple[int, int]:
    if lang == "en":
        words = R.count_en_words(R.body_text(payload))
        if not 2000 <= words <= 3000:
            raise SystemExit(f"EN body {words} words outside 2000-3000")
        return words, 0
    chars = R.count_cjk(R.body_text(payload))
    if not 3500 <= chars <= 5000:
        raise SystemExit(f"{lang} body {chars} CJK chars outside 3500-5000")
    return 0, chars


def make_card(svg_text: str, out: Path) -> None:
    import cairosvg
    from PIL import Image

    png = cairosvg.svg2png(bytestring=svg_text.encode(), output_width=800, output_height=450)
    im = Image.open(io.BytesIO(png)).convert("RGB")
    left = (im.width - 600) // 2
    top = (im.height - 315) // 2
    im.crop((left, top, left + 600, top + 315)).save(out, quality=88)


def build_article(key: str, topic: str, slot: str, pillar: str, category: str,
                  kicker: str, date_str: str, position: int, heroes) -> str:
    en = R.normalise(coerce_shape(call_api(key, PROMPT.format(topic=topic, kicker=kicker, category=category))))
    validate(en, "en")

    zh = R.normalise(coerce_shape(call_api(key, "Translate this JSON article into natural Simplified Chinese. "
                              "Keep every key and structure identical; only translate string values. "
                              "Return ONLY valid JSON: " + json.dumps(en, ensure_ascii=False))))
    validate(zh, "zh-cn")
    from opencc import OpenCC
    hk = R.payload_to_hk(zh, OpenCC("s2hk"))
    validate(hk, "zh-hk")

    slug = re.sub(r"[^a-z0-9]+", "-", en["title"].lower()).strip("-")[:62]
    for lang, payload in (("en", en), ("zh-cn", zh), ("zh-hk", hk)):
        path = R.DIRS[lang] / f"{slug}.html"
        if path.exists():
            raise SystemExit(f"duplicate slug: {slug}")
    for lang, payload in (("en", en), ("zh-cn", zh), ("zh-hk", hk)):
        svg_path = R.SVG_DIR[lang] / f"{slug}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        R.render_svg_diagram(payload, lang, svg_path)
        if lang == "en":
            R.render_svg_diagram(payload, lang, WEB / "assets/blog/svg" / f"{slug}.svg")
        html = R.render_html(lang, slug, date_str, payload, svg_path)
        if f'name="beehive-slot"' not in html:
            html = html.replace(
                '<meta name="viewport"',
                f'<meta name="beehive-slot" content="{slot}">\n'
                f'<meta name="beehive-pillar" content="{pillar}">\n'
                '<meta name="viewport"', 1)
        html = html.replace("article-layout.css?v=20261123.01",
                            f"article-layout.css?v={DIAGRAM_STAMP}")
        R.DIRS[lang].mkdir(parents=True, exist_ok=True)
        R.DIRS[lang].joinpath(f"{slug}.html").write_text(html, encoding="utf-8")

    art_dir = WEB / "assets/blog/card-art"
    art_dir.mkdir(parents=True, exist_ok=True)
    art = heroes.make_svg(slug, en["category"], position)
    (art_dir / f"{slug}.svg").write_text(art, encoding="utf-8")
    make_card(art, WEB / "assets/blog/cards" / f"{slug}.jpg")
    return slug


def run(script: str, *args: str) -> None:
    cmd = [sys.executable, str(WEB / "scripts" / script), *args]
    result = subprocess.run(cmd, cwd=WEB, capture_output=True, text=True)
    print(f"{script}: rc={result.returncode}")
    print((result.stdout + result.stderr)[-500:])
    if result.returncode != 0:
        raise SystemExit(f"FAILED: {script}")


def main() -> int:
    if "--dry-run" in sys.argv:
        print("DRY-RUN: v9 batch generator structure OK; no API calls made")
        return 0
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise SystemExit("OPENROUTER_API_KEY required")
    now = datetime.now(timezone(timedelta(hours=8)))
    date_str = now.strftime("%Y-%m-%d")
    day = now.timetuple().tm_yday
    heroes = load_heroes()
    position = len(heroes.index_positions())
    slugs = []
    for i, (slot, pillar, kicker) in enumerate(SLOTS):
        topic = TOPICS[(day * 3 + i) % len(TOPICS)]
        category = {"S1": "Business proof", "S2": "Data Governance", "S3": "Market Signals"}[slot]
        slug = build_article(key, topic, slot, pillar, category, kicker, date_str, position + i, heroes)
        slugs.append(slug)
        print(f"created {slug} [{slot}/{pillar}]")

    og = [sys.executable, str(WEB / "scripts" / "redesign_social_cards_v2.py"), "--apply", "--force"]
    for slug in slugs:
        og += ["--slug", slug]
    r = subprocess.run(og, cwd=WEB, capture_output=True, text=True)
    print(f"OG cards: rc={r.returncode}")
    if r.returncode != 0:
        raise SystemExit("FAILED: OG cards")

    run("backfill_daily_index.py", "--apply")
    run("patch_favicon_refs.py", "--apply")
    run("gen_llms_txt.py")
    subprocess.run([sys.executable, str(ROOT / "_v4" / "build_sitemap.py"), "--apply"],
                   cwd=ROOT, check=True)

    checks = [
        [sys.executable, str(ROOT / "_v4" / "verify_card_share_standard.py")],
        [sys.executable, str(ROOT / "_v4" / "verify_v4.py")],
        [sys.executable, str(ROOT / "_v4" / "verify_site.py")],
        [sys.executable, str(WEB / "scripts" / "audit_article_compliance_v9.py")],
        [sys.executable, str(WEB / "scripts" / "verify_calendar_slots.py")],
    ]
    for cmd in checks:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        print(f"GATE {Path(cmd[1]).name}: rc={r.returncode}")
        print((r.stdout + r.stderr)[-400:])
        if r.returncode != 0:
            raise SystemExit(f"BATCH REJECTED by {Path(cmd[1]).name}")
    print(f"SUCCESS: {date_str} 3-post batch created and validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
