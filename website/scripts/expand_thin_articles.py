#!/usr/bin/env python3
"""Expand 6 thin daily-generator articles into full v9 payloads, then render.

Approach: keep the article's REAL existing sections/paragraphs as the factual
base (no invented numbers), expand each section with substantive prose to hit
the v9 length band, and add the six visual blocks + FAQ + schema driven by the
article's own structure.

Usage:
  python3 scripts/expand_thin_articles.py --dry-run
  python3 scripts/expand_thin_articles.py --apply
  python3 scripts/expand_thin_articles.py --apply --slug <slug>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT / "scripts"))

import rebuild_v9 as R  # noqa: E402  (reuse renderer + helpers)

SEED = Path("/tmp/thin_seed.json")
OUT_PAYLOAD = Path("/tmp/thin_payloads.json")
MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"

SLUGS = [
    "agentic-ai-workflows-enterprise-automation-20261128",
    "data-catalogue-lineage-compliance-guide",
    "data-democratisation-self-service-analytics-adoption",
    "predictive-analytics-supply-chain-optimisation-enterprise",
    "real-time-data-streaming-ai-decisions-20261130",
    "text-to-sql-transformation-modern-bi-platforms-20261125",
]


def load_key() -> str:
    env = REPO / "ai-geo-seo-mcp/.env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("OPENROUTER_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    k = os.environ.get("OPENROUTER_API_KEY")
    if not k:
        raise SystemExit("no OPENROUTER_API_KEY")
    return k


def call(key: str, prompt: str, max_tokens: int = 9000) -> str:
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.6,
    }).encode()
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions", data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read())
    return data["choices"][0]["message"]["content"]


PROMPT = """You are rewriting an existing English enterprise-AI article into a full v9 article.

The article ALREADY EXISTS with real sections and real paragraphs given below. Your job:
1. Keep its factual claims, named sources and numbers EXACTLY as written. Never invent new statistics, dates, company names or dollar figures. If you need emphasis, use qualitative language.
2. Expand each existing section with 2-3 additional substantive paragraphs of practical, specific guidance (implementation steps, trade-offs, failure modes, governance detail). Target the WHOLE article to 2,300-2,750 English words in the section bodies.
3. Produce the extra structured blocks the renderer needs, all DERIVED from this article's own content:
   - answer: 2-3 sentence direct answer to the article's core question (answer-first, GEO target)
   - takeaways: exactly 4 one-sentence takeaways
   - flow: 5 steps of the process the article describes (name + one-sentence text)
   - bar: 4 rows, an illustrative split of where effort/impact concentrates (label + value 0-100). Mark as illustrative elsewhere; keep plausible.
   - matrix: head ["Option","What it changes","Why it matters"] + 3 rows drawn from the article
   - donut: 3 slices, an illustrative allocation (label + value, sum 100)
   - trend: 4 quarter labels + 4 rising values (illustrative maturity curve, 0-100)
   - roadmap: 3 phases (period like "DAYS 1-30", title, one-sentence desc)
   - faq: 6 question/answer pairs; reuse the article's own FAQ where present, otherwise write from its content
   - keywords: 8 lowercase search phrases
   - category: one of Strategy / Technology / Data / Governance / Operations

Return ONLY valid JSON with this exact shape:
{
  "title": "...", "description": "...", "kicker": "...", "category": "...",
  "answer": "...", "takeaways": ["","","",""],
  "sections": [{"h2":"...","paragraphs":["...","..."]}],
  "flow": {"title":"...","steps":[{"name":"...","text":"..."}]},
  "bar": {"title":"...","unit":"%","rows":[{"label":"...","value":42}]},
  "matrix": {"title":"...","head":["Option","What it changes","Why it matters"],"rows":[["","",""]]},
  "donut": {"title":"...","slices":[{"label":"...","value":45}]},
  "trend": {"title":"...","labels":["Q1","Q2","Q3","Q4"],"values":[40,55,70,82]},
  "roadmap": {"title":"...","phases":[{"period":"DAYS 1-30","title":"...","desc":"..."}]},
  "faq": [{"q":"...","a":"..."}],
  "keywords": ["",""]
}

EXISTING ARTICLE:
Title: __TITLE__
Description: __DESC__

Sections and their existing paragraphs:
__SECTIONS__

Existing FAQ:
__FAQ__
"""


def build_prompt(seed: dict) -> str:
    sec_txt = []
    for sec in seed["sections"]:
        sec_txt.append("## " + sec["h2"])
        for p in sec["paras"]:
            sec_txt.append(p)
    faq_txt = "\n".join(f"Q: {q}\nA: {a}" for q, a in seed["faq"]) or "(none)"
    return (PROMPT.replace("__TITLE__", seed["title"])
                  .replace("__DESC__", seed["description"])
                  .replace("__SECTIONS__", "\n\n".join(sec_txt))
                  .replace("__FAQ__", faq_txt))


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\b\d[\d.,]*%?", text))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--slug")
    args = ap.parse_args()

    seeds = json.loads(SEED.read_text())
    key = load_key()
    results = {}
    for slug in (SLUGS if not args.slug else [args.slug]):
        seed = seeds[slug]
        prompt = build_prompt(seed)
        raw = call(key, prompt)
        payload = R.normalise(R.parse_json(raw))
        src_nums = numbers(json.dumps(seed))
        out_nums = numbers(json.dumps(payload))
        lost = src_nums - out_nums
        words = R.count_en_words(R.body_text(payload))
        results[slug] = {"payload": payload, "words": words,
                         "lost_numbers": sorted(lost)[:20]}
        print(f"{slug[:48]:48s} words={words:5d} lost={len(lost)}")

    OUT_PAYLOAD.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print("payloads ->", OUT_PAYLOAD)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
