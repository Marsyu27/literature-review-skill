#!/usr/bin/env python3
"""ppt_ledger.py -- validate the slide ledger for a paper-to-deck conversion.

Part of the paper-to-deck-studio skill. Pure Python 3 stdlib.

Validation (references/deck-structure.md, evidence-mapping.md):
  1. structure: slide seq unique/contiguous from 1; roles from the controlled set;
     exactly one title slide; slide count vs stated duration (~1 slide/minute)
  2. per-slide claim discipline: 1..6 bullets per content slide, bullet length,
     one takeaway allowed; no paragraph dumping
  3. page-level evidence: every bullet/figure/data_claim has file + page (+ figure
     number for figures); figure files exist under --assets
  4. speaker notes: present on every slide and NOT a copy of the slide text
     (token-overlap check)
  5. numeric consistency: numbers appearing in bullets should be covered by
     registered data_claims (heuristic warning)

Usage:
  python3 ppt_ledger.py validate --ledger L.json --assets DIR --report R.json
Exit 0 = valid (warnings allowed), 2 = invalid.
"""
import argparse
import json
import os
import re
import sys

ROLES = {"title", "background", "methods", "results", "discussion",
         "conclusion", "limitations", "backup"}
MAX_BULLETS = 6
MAX_BULLET_CHARS = 110
NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def tokenize(s):
    return set(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", s.lower()))


def validate(ledger, assets_dir, report):
    errors, warnings = [], []
    if not isinstance(ledger, dict):
        report.update({"valid": False, "errors": ["ledger root must be a JSON object"],
                       "warnings": []})
        return
    meta = ledger.get("meta", {})
    slides = ledger.get("slides", [])
    if not meta.get("title"):
        errors.append("meta.title is required (used on the title slide)")
    if not slides:
        errors.append("no slides defined")

    seqs = [s.get("seq") for s in slides]
    if slides and sorted(seqs) != list(range(1, len(slides) + 1)):
        errors.append(f"slide seq must be unique and contiguous from 1, got {sorted(seqs)}")
    roles = [s.get("role") for s in slides]
    for r in roles:
        if r not in ROLES:
            errors.append(f"role must be one of {sorted(ROLES)}, got {r!r}")
    if roles.count("title") != 1:
        errors.append(f"exactly one title slide expected, got {roles.count('title')}")
    minutes = meta.get("minutes")
    if minutes and len(slides) > int(minutes) + 3:
        warnings.append(f"{len(slides)} slides for a {minutes}-minute talk (> ~1 slide/min); "
                        f"compress or move detail to backup")

    for s in slides:
        where = f"slide {s.get('seq')} ({s.get('role')})"
        bullets = s.get("bullets", [])
        if s.get("role") != "title":
            if not bullets and not s.get("figures"):
                errors.append(f"{where}: content slide needs bullets and/or figures")
            if len(bullets) > MAX_BULLETS:
                errors.append(f"{where}: {len(bullets)} bullets (> {MAX_BULLETS}); "
                              f"one claim per slide, split it")
        for b in bullets:
            txt = b.get("text", "")
            if not txt.strip():
                errors.append(f"{where}: empty bullet")
            if len(txt) > MAX_BULLET_CHARS:
                warnings.append(f"{where}: bullet of {len(txt)} chars (> {MAX_BULLET_CHARS}); "
                                f"turn the paragraph into a phrase")
            src = b.get("source", {})
            if not src.get("file") or not src.get("page"):
                errors.append(f"{where}: bullet '{txt[:24]}…' lacks page-level source "
                              f"(file + page required)")
        for f in s.get("figures", []):
            fpath = f.get("file", "")
            full = fpath if os.path.isabs(fpath) else os.path.join(assets_dir or ".", fpath)
            if not os.path.exists(full):
                errors.append(f"{where}: figure file missing: {full}")
            src = f.get("source", {})
            if not src.get("page"):
                errors.append(f"{where}: figure '{fpath}' lacks the paper page it comes from")
            if not src.get("figure"):
                warnings.append(f"{where}: figure '{fpath}' has no figure number "
                                f"(e.g. 'Figure 2'); declare it to keep references aligned")
            if not f.get("caption"):
                warnings.append(f"{where}: figure '{fpath}' has no caption")
        for d in s.get("data_claims", []):
            src = d.get("source", {})
            if not src.get("page"):
                errors.append(f"{where}: data claim '{str(d.get('text'))[:24]}…' lacks page source")

        # numeric coverage: numbers in bullets should be registered as data_claims
        claimed = set()
        for d in s.get("data_claims", []):
            claimed.update(NUM_RE.findall(str(d.get("text", ""))))
        for b in bullets:
            for num in NUM_RE.findall(b.get("text", "")):
                if num not in claimed and len(num) >= 2:
                    warnings.append(f"{where}: number '{num}' in bullet "
                                    f"'{b['text'][:24]}…' not covered by any data_claim; "
                                    f"register it or confirm it is a non-quantitative mention")

        # speaker notes: present and not a copy of the slide
        notes = (s.get("notes") or "").strip()
        if not notes:
            errors.append(f"{where}: speaker notes missing")
        else:
            slide_text = " ".join([s.get("title", "")] + [b.get("text", "") for b in bullets])
            a, b_ = tokenize(notes), tokenize(slide_text)
            if a and b_:
                overlap = len(a & b_) / max(len(a | b_), 1)
                if overlap > 0.75:
                    warnings.append(f"{where}: notes largely repeat the slide text "
                                    f"(overlap {overlap:.0%}); notes should add transitions, "
                                    f"emphasis and backup answers")

    report.update({
        "valid": not errors, "errors": errors, "warnings": warnings,
        "counts": {"slides": len(slides),
                   "figures": sum(len(s.get("figures", [])) for s in slides),
                   "data_claims": sum(len(s.get("data_claims", [])) for s in slides),
                   "uncertainties": len(ledger.get("uncertainties", []))},
    })


def main():
    ap = argparse.ArgumentParser(description="Validate a paper-to-deck slide ledger.")
    ap.add_argument("cmd", choices=["validate"])
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--assets", default=".")
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    with open(args.ledger, encoding="utf-8") as fh:
        ledger = json.load(fh)
    report = {}
    validate(ledger, args.assets, report)
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    for e in report["errors"]:
        print(f"ERROR: {e}", file=sys.stderr)
    for w in report["warnings"]:
        print(f"WARN: {w}", file=sys.stderr)
    print(json.dumps({"valid": report["valid"], "counts": report["counts"],
                      "n_errors": len(report["errors"]),
                      "n_warnings": len(report["warnings"])}, ensure_ascii=False))
    sys.exit(0 if report["valid"] else 2)


if __name__ == "__main__":
    main()
