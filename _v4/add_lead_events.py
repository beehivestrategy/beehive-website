#!/usr/bin/env python3
"""Add conversion events to the two real lead-capture paths.

Before this patch the only thing that happened on a successful enquiry or a
successful readiness-email send was a status string change -- nothing ever
reached the dataLayer, so GA4 could not record a key event even in principle.

Idempotent (marker guarded), dry-run by default, backs up to
.workbuddy/lead_event_backups/<date>/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "website"
MARKER = "bh-lead-events"

LANGS = {"en": "", "zh-cn": "zh-cn/", "zh-hk": "zh-hk/"}

# --- contact form -----------------------------------------------------------
CONTACT_ANCHOR = "        if (status) status.textContent = MSG.ok;"
CONTACT_PATCH = """        if (status) status.textContent = MSG.ok;
        /* bh-lead-events */
        try {
          window.dataLayer = window.dataLayer || [];
          window.dataLayer.push({
            event: 'generate_lead',
            lead_source: 'contact_form',
            lead_lang: '{lang}',
            lead_topic: val('topic') || 'General enquiry'
          });
        } catch (err) {}"""

# --- readiness assessment ---------------------------------------------------
RD_COMPLETE_ANCHOR = "   var res=document.getElementById('rd-result');res.hidden=false;"
RD_COMPLETE_PATCH = """   /* bh-lead-events */
   try {
     window.dataLayer = window.dataLayer || [];
     window.dataLayer.push({
       event: 'assessment_complete',
       assessment: 'ai_readiness',
       assessment_lang: '{lang}',
       assessment_score: c.overall,
       assessment_tier: tier.t,
       assessment_weakest: AX[min].name
     });
   } catch (err) {}
   var res=document.getElementById('rd-result');res.hidden=false;"""

RD_LEAD_ANCHOR = ".then(function(d){if(d&&d.ok){msg.hidden=false;"
RD_LEAD_PATCH = """.then(function(d){if(d&&d.ok){
     /* bh-lead-events */
     try {
       window.dataLayer = window.dataLayer || [];
       window.dataLayer.push({
         event: 'generate_lead',
         lead_source: 'readiness_email',
         lead_lang: '{lang}',
         assessment_score: c.overall,
         assessment_tier: tier.t,
         assessment_weakest: AX[weakest].name
       });
     } catch (err) {}
     msg.hidden=false;"""


def patch_file(path: pathlib.Path, lang: str, apply: bool) -> str:
    src = path.read_text(encoding="utf-8")
    if MARKER in src:
        return "already"

    out = src
    hits = []
    for anchor, patch in (
        (CONTACT_ANCHOR, CONTACT_PATCH),
        (RD_COMPLETE_ANCHOR, RD_COMPLETE_PATCH),
        (RD_LEAD_ANCHOR, RD_LEAD_PATCH),
    ):
        if anchor in out:
            out = out.replace(anchor, patch.replace("{lang}", lang), 1)
            hits.append(anchor[:40].strip())

    if not hits:
        return "no-anchor"
    if apply:
        shutil.copy2(path, BACKUP / lang / path.name)
        path.write_text(out, encoding="utf-8")
    return "patched(" + str(len(hits)) + ")"


BACKUP = ROOT / ".workbuddy" / "lead_event_backups" / dt.date.today().isoformat()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    for lang, prefix in LANGS.items():
        for name in ("contact.html", "readiness.html"):
            path = SITE / prefix / name
            if not path.exists():
                print(f"  ! missing {prefix}{name}")
                continue
            if args.apply:
                (BACKUP / lang).mkdir(parents=True, exist_ok=True)
            print(f"  {prefix + name:34s} {patch_file(path, lang, args.apply)}")

    print(f"\n{'APPLIED' if args.apply else 'DRY-RUN'}")
    if args.apply:
        print(f"backups: {BACKUP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
