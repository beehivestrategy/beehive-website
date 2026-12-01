#!/usr/bin/env python3
"""Close the residual component gaps left after the bulk component repair.

Deterministic only — no model calls.

  - Three editions of `conversational-analytics-energy-sector` carry their
    publication meta in reversed attribute order, so every date-gated audit
    and gate misses them. Normalise the tag, then run the standard patcher.
  - Eight Chinese pages reference a content diagram that was never rendered.
    Generate it from the article's own structure using the canonical diagram
    engine, with the English edition deciding the diagram type.
  - Remove an internal editorial comment and convert the only `§` shorthand
    into plain business language.

Usage: python3 scripts/fix_component_outliers.py [--apply]
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BACKUP = REPO / "_vault_backups/website-2026-11-26-component-fix"
sys.path.insert(0, str(ROOT / "scripts"))

import gen_article_diagrams as G  # noqa: E402
import fix_article_components as C  # noqa: E402

UNDATED = "conversational-analytics-energy-sector"
DIAGRAM_SLUGS = (
    "ai-strategy-roadmap-pilot-to-production-20261123",
    "data-quality-automation-observability-enterprise-20261122",
    "semantic-layer-design-self-service-analytics-20261121",
    "vector-databases-embeddings-enterprise-search",
)
NOTE_SLUG = "global-ai-recap-2026-09-10"
DATE_RE = re.compile(
    r'<meta\s+content="(\d{4}-\d{2}-\d{2})[^"]*"\s+property="article:published_time"\s*/>?',
    re.I,
)


def backup(path: Path) -> None:
    dst = BACKUP / path.relative_to(REPO)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        shutil.copy2(path, dst)


def write(path: Path, text: str, apply_: bool) -> bool:
    if path.read_text(encoding="utf-8", errors="ignore") == text:
        return False
    if apply_:
        backup(path)
        path.write_text(text, encoding="utf-8")
    return True


def fix_dates(apply_: bool) -> int:
    changed = 0
    for lang, prefix in C.PREFIX.items():
        path = ROOT / prefix / "blog" / "articles" / (UNDATED + ".html")
        text = path.read_text(encoding="utf-8", errors="ignore")
        m = DATE_RE.search(text)
        if not m:
            print("  date meta already normalised or absent:", path.relative_to(ROOT))
            continue
        date = m.group(1)
        text = (text[:m.start()]
                + '<meta property="article:published_time" content="' + date + 'T09:00:00+08:00">'
                + text[m.end():])
        rec = {"date": date, "slot": "S2", "pillar": "P05"}
        text = C.patch_page(text, lang, UNDATED, rec, True)
        changed += write(path, text, apply_)
    return changed


def fix_diagrams(apply_: bool) -> int:
    changed = 0
    en_dir = ROOT / "blog" / "articles"
    for slug in DIAGRAM_SLUGS:
        en_body = G.body_of(en_dir / (slug + ".html"))
        ref = G.candidates(en_body) if en_body else []
        want_type, want_index = (ref[0][0], ref[0][1]) if ref else (None, None)
        for i, (loc, prefix) in enumerate(G.LOCALES.items()):
            out = G.SVG_ROOT / loc / (slug + ".svg")
            if out.exists():
                continue
            body = G.body_of(ROOT / prefix / "blog" / "articles" / (slug + ".html"))
            picked = G.choose(G.candidates(body), want_type, want_index) if body else None
            if not picked:
                print("  no diagram candidate:", loc, slug)
                continue
            spec = dict(picked[2])
            t = G.TITLES.get(loc, G.TITLES["en"])
            if spec.get("title") is None:
                spec["title"] = t.get(spec["type"], "")
            spec["topic_label"] = t.get("topic", "TOPIC")
            svg = G.RENDERERS[spec["type"]](spec, i % 4)
            if apply_:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(svg, encoding="utf-8")
            changed += 1
            print("  diagram:", loc, slug, spec["type"])
    return changed


def fix_notes(apply_: bool) -> int:
    changed = 0
    for lang, prefix in C.PREFIX.items():
        path = ROOT / prefix / "blog" / "articles" / (NOTE_SLUG + ".html")
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        new = text.replace("§", "Section ")
        new = re.sub(r"<!--\s*Additional rows omitted[^>]*?-->", "", new, flags=re.I)
        changed += write(path, new, apply_)
    return changed


def main() -> int:
    apply_ = "--apply" in sys.argv[1:]
    print("date metadata:", fix_dates(apply_))
    print("diagrams generated:", fix_diagrams(apply_))
    print("editorial notes fixed:", fix_notes(apply_))
    if not apply_:
        print("(dry run — nothing written)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
