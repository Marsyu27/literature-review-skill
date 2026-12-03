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
  5. strict numeric/source consistency: every number in every builder-visible
     text field must have a source-backed data_claim with the same value+unit;
     narrow structural exclusions are documented in numeric_validation.py

Usage:
  python3 ppt_ledger.py validate --ledger L.json --assets DIR --report R.json
  python3 ppt_ledger.py repair --ledger L.json --assets DIR \
      --repaired-ledger OUT.json --report R.json
Exit 0 = valid (warnings allowed), 2 = invalid. The repair subcommand only
fills unambiguous missing numeric source evidence (numeric_repair.py); it
never weakens validation and exits 0 with unresolved items, 2 on
input/IO/schema errors.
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

from numeric_validation import nonempty, validate_numeric_coverage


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
    # A declared slide/page budget is a hard contract limit, not an advisory.
    for cap_key in ("max_slides", "max_pages", "slide_limit", "page_limit"):
        cap = meta.get(cap_key)
        if isinstance(cap, str) and cap.strip().isdigit():
            cap = int(cap)
        if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
            if len(slides) > cap:
                errors.append(f"{len(slides)} slides exceeds the declared {cap_key}={cap}; "
                              f"cut slides or move detail out (layout_repair.py "
                              f"--max-slides {cap} inserts only while room remains)")
            break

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
        for i, d in enumerate(s.get("data_claims", [])):
            src = d.get("source", {})
            if not isinstance(src, dict):
                src = {}
            for field in ("file", "page", "quote"):
                if not nonempty(src.get(field)):
                    errors.append(f"{where}: data_claims[{i}] "
                                  f"'{str(d.get('text'))[:24]}…' requires nonempty source.{field}")

        # Errors, never warnings: scan every builder-visible field, including
        # titles/takeaways/captions, with value+unit+source matching.
        errors.extend(validate_numeric_coverage(s, where, meta))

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
    sub = ap.add_subparsers(dest="cmd", required=True)
    pv = sub.add_parser("validate", help="strictly validate the ledger")
    pv.add_argument("--ledger", required=True)
    pv.add_argument("--assets", default=".")
    pv.add_argument("--report", required=True)
    pr = sub.add_parser("repair", help="safely fill missing numeric source "
                                       "evidence (never invents page/quote)")
    pr.add_argument("--ledger", required=True)
    pr.add_argument("--assets", required=True)
    pr.add_argument("--repaired-ledger", required=True)
    pr.add_argument("--report", required=True)
    args = ap.parse_args()
    if args.cmd == "repair":
        from numeric_repair import run_repair
        report, code = run_repair(args.ledger, args.assets,
                                  args.repaired_ledger, args.report)
        for w in report["warnings"]:
            print(f"WARN: {w}", file=sys.stderr)
        for e in report["errors"]:
            print(f"ERROR: {e}", file=sys.stderr)
        print(json.dumps({"exit": code, "counts": report.get("counts", {}),
                          "n_warnings": len(report["warnings"]),
                          "n_errors": len(report["errors"])},
                         ensure_ascii=False))
        sys.exit(code)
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
