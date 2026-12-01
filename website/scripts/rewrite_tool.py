#!/usr/bin/env python3
"""Safe paragraph-rewrite helper for the v9 length repair.

Separates the AI step (rewrite prose) from the safety step (measure, verify
numeric/H2/link/component fidelity, back up, write back). An agent rewrites only
the prose of selected paragraphs and returns a JSON map {paragraph_index: new_text};
this tool applies it with hard guards.

Subcommands:
  plan   <file> <TRIM|EXPAND> <target_delta>   -> JSON of selected paragraphs
  commit <file> <replacements.json>            -> verify + backup + write
  verify <file>                                -> audit_one status
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_article_content import article_block, clean_block, CJK_RE, WORD_RE  # noqa: E402

NUM_RE = re.compile(r"\b\d[\d.,]*%?")
BACKUP = ROOT.parent / ".workbuddy/article_length_backups/2026-11-27-agent"
COMPONENTS = ("ar-answer", "ar-takeaways", "ar-lead-inline", "ar-lead-end", "ar-body", "ar-path", "ar-rail-cta", "ar-related")


def lang_of(path: Path) -> str:
    s = str(path.relative_to(ROOT))
    return "zh-hk" if s.startswith("zh-hk/") else "zh-cn" if s.startswith("zh-cn/") else "en"


def band(lang: str) -> tuple[int, int]:
    return (2000, 3000) if lang == "en" else (3500, 5000)


def measure(src: str, lang: str) -> int:
    t = clean_block(article_block(src))
    return len(WORD_RE.findall(t)) if lang == "en" else len(CJK_RE.findall(t))


def units(text: str, lang: str) -> int:
    return len(WORD_RE.findall(text)) if lang == "en" else len(CJK_RE.findall(text))


def facts(source: str) -> dict:
    """Fidelity fingerprint: numeric tokens, links, h2 count, component blocks.

    Character entities carry digits (e.g. &#x27;) that are formatting rather
    than facts, so they are stripped before extracting numbers.
    """
    clean = re.sub(r"&#\w+;", "", source)
    nums = set(re.findall(r"\d[\d.,]*%?", clean))
    links = set(re.findall(r'href="([^"]+)"', source))
    h2 = len(re.findall(r"<h2\b", source, re.I))
    comps = Counter()
    for token in COMPONENTS:
        comps[token] = len(re.findall(r"\b" + re.escape(token) + r"\b", source))
    return {"nums": nums, "links": links, "h2": h2, "components": comps}


def article_span(src: str):
    m = re.search(r"<article\b[^>]*>.*?</article>", src, re.S | re.I)
    return (m.start(), m.end()) if m else (0, len(src))


BLOCK_TAGS = ("p", "li")


def all_blocks(src: str):
    """Yield (index, start, end, full, inner) for EVERY <p>/<li> inside <article>.

    The index counts every block unconditionally, so plan and commit share one
    unambiguous index space. Filtering happens later via eligible().
    """
    a, b = article_span(src)
    i = 0
    for tag in BLOCK_TAGS:
        for m in re.finditer(r"<" + tag + r"\b[^>]*>(.*?)</" + tag + r">", src[a:b], re.S | re.I):
            yield i, a + m.start(), a + m.end(), m.group(0), m.group(1)
            i += 1


def eligible(inner: str) -> bool:
    """A block is safe to rewrite only when it is pure text with no link."""
    if "<" in inner or ">" in inner:
        return False
    if "href=" in inner:
        return False
    return True


LEAD_MARK = re.compile(r"^\s*(<(?:strong|em|b|i)\b[^>]*>.*?</(?:strong|em|b|i)>)(.*)$", re.S)


def eligible_tail(inner: str):
    """Return (prefix_html, tail_text) when a block is '<strong>lead</strong> prose'.

    Only the tail is rewritten; the leading inline tag is preserved verbatim.
    """
    m = LEAD_MARK.match(inner)
    if not m:
        return None
    prefix, tail = m.group(1), m.group(2)
    if "<" in tail or ">" in tail or "href=" in tail:
        return None
    tail_text = html.unescape(tail).strip()
    tail_text = re.sub(r"^[:：\-—–]\s*", "", tail_text)   # drop separator after the label
    if len(tail_text) < 20:
        return None
    return prefix, tail_text


def paras(src: str, allow_digits: bool = False):
    """Yield (index, start, end, text, has_digits, tag) for eligible blocks."""
    out = []
    for i, st, en, full, inner in all_blocks(src):
        tag = "li" if full.lstrip().lower().startswith("<li") else "p"
        if eligible(inner):
            text = html.unescape(inner).strip()
            has_digits = bool(NUM_RE.search(inner))
            if has_digits and not allow_digits:
                continue
            out.append((i, st, en, text, has_digits, tag, None))
            continue
        # tail mode: keep leading <strong>/<em> label, rewrite the prose after it
        tm = eligible_tail(inner)
        if not tm:
            continue
        prefix, tail_text = tm
        has_digits = bool(NUM_RE.search(tail_text))
        if has_digits and not allow_digits:
            continue
        out.append((i, st, en, tail_text, has_digits, tag, prefix))
    return out


def plan(path: Path, direction: str, target_delta: int) -> dict:
    src = path.read_text(encoding="utf-8", errors="ignore")
    lang = lang_of(path)
    ps = paras(src, allow_digits=True)
    # prefer digit-free paragraphs (safer), then digit-bearing ones
    chosen = sorted(ps, key=lambda x: (x[4], -units(x[3], lang)))
    need = target_delta * 1.6
    picked = []
    acc = 0
    for idx, s, e, text, has_digits, tag, prefix in chosen:
        if len(text) < (30 if lang == "en" else 22):
            continue
        item = {"idx": idx, "text": text, "units": units(text, lang), "tag": tag}
        if prefix:
            item["keep_prefix"] = True
        if has_digits:
            item["keep_numbers"] = sorted(set(NUM_RE.findall(text)))
        picked.append(item)
        acc += units(text, lang)
        if acc >= need:
            break
    return {
        "path": str(path.relative_to(ROOT)),
        "lang": lang,
        "direction": direction,
        "before": measure(src, lang),
        "band": band(lang),
        "target_delta": target_delta,
        "paragraphs": picked,
        "instruction": (
            "Return a JSON object mapping each 'idx' to the rewritten paragraph text. "
            + ("Shorten each paragraph by ~35% while keeping its exact meaning, tone and facts. "
               if direction == "TRIM" else
               "Expand each paragraph by adding substantive, in-scope elaboration grounded only in the section topic (no new numbers, no invented facts). ")
            + "No digits, no dates, no percentages, no currency, no links, no markdown. Keep professional consulting tone."
        ),
    }


def commit(path: Path, repl_path: Path) -> dict:
    src = path.read_text(encoding="utf-8", errors="ignore")
    lang = lang_of(path)
    before = measure(src, lang)
    f0 = facts(src)
    repl = json.loads(repl_path.read_text(encoding="utf-8"))
    a, b = article_span(src)
    # map global block index (p then li, same order as paras()) to (start,end,full)
    idx_map = {}
    for i, st, en, full, inner in all_blocks(src):
        idx_map[i] = (st, en, full)
    out = src
    applied = 0
    # replace from the end so offsets stay valid
    edits = []
    for k, v in repl.items():
        idx = int(k)
        if idx not in idx_map:
            continue
        text = str(v).strip()
        if not text:
            continue
        text = re.sub(r"\*\*|__|`", "", text)
        text = re.sub(r"\s{2,}", " ", text)
        s, e, full = idx_map[idx]
        tag_open_m = re.match(r"\s*(<[a-zA-Z]+\b[^>]*>)", full)
        if not tag_open_m:
            continue
        open_tag = tag_open_m.group(1)
        close = "</li>" if open_tag.lower().startswith("<li") else "</p>"
        # Detect a preserved leading label like <strong>Question?</strong>
        inner_full = full[tag_open_m.end(): full.rfind(close)] if close in full else ""
        lm = LEAD_MARK.match(inner_full)
        prefix_html = lm.group(1) if lm else ""
        orig_tail = lm.group(2) if lm else inner_full
        orig_nums = sorted(set(NUM_RE.findall(html.unescape(re.sub(r"<[^>]+>", "", orig_tail)))))
        new_nums = sorted(set(NUM_RE.findall(text)))
        if new_nums != orig_nums:
            return {"ok": False, "path": str(path),
                    "reason": f"idx {idx} numeric tokens changed: kept={orig_nums} got={new_nums}"}
        rebuilt = open_tag + prefix_html + " " + html.escape(text) + close
        prefix = full[: full.index(">") + 1]
        edits.append((s, e, rebuilt))
    for s, e, new in sorted(edits, key=lambda x: -x[0]):
        out = out[:s] + new + out[e:]
        applied += 1
    after = measure(out, lang)
    lo, hi = band(lang)
    f1 = facts(out)
    problems = []
    if f0["nums"] != f1["nums"]:
        problems.append("numbers changed")
    if f0["h2"] != f1["h2"]:
        problems.append("h2 count changed")
    if f0["links"] != f1["links"]:
        problems.append("links changed")
    for c in COMPONENTS:
        if f0["components"][c] != f1["components"][c]:
            problems.append(f"component {c} changed")
    if not (lo <= after <= hi):
        problems.append(f"word count {after} outside {lo}-{hi}")
    if problems:
        return {"ok": False, "reason": "; ".join(problems), "path": str(path),
                "before": before, "after": after, "applied": applied}
    dst = BACKUP / path.relative_to(ROOT)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        shutil.copy2(path, dst)
    path.write_text(out, encoding="utf-8")
    return {"ok": True, "path": str(path), "before": before, "after": after, "applied": applied}


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("file"); p.add_argument("direction", choices=["TRIM", "EXPAND"])
    p.add_argument("target_delta", type=int)
    c = sub.add_parser("commit")
    c.add_argument("file"); c.add_argument("replacements")
    v = sub.add_parser("verify"); v.add_argument("file")
    args = ap.parse_args()
    path = ROOT / args.file if not Path(args.file).is_absolute() else Path(args.file)
    if args.cmd == "plan":
        print(json.dumps(plan(path, args.direction, args.target_delta), ensure_ascii=False, indent=1))
    elif args.cmd == "commit":
        print(json.dumps(commit(path, Path(args.replacements)), ensure_ascii=False))
    else:
        lang = lang_of(path)
        sys.path.insert(0, str(ROOT / "scripts"))
        from audit_article_compliance_v9 import audit_one
        a = audit_one(lang, path)
        print(json.dumps({"status": a["status"], "size": a["size"], "failed": a["failed"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
