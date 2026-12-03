#!/usr/bin/env python3
"""talk_ledger.py -- validate a presentation-content ledger (talk organization).

Part of the talk-content-studio skill. Pure Python 3 stdlib.

Beyond the page-level checks of a deck ledger (page-sourced bullets, figure files,
non-repeating notes, numeric coverage), this validator enforces the organization
layer that this challenge is about:

  1. report goal -- a checkable goal statement with success criteria; slide count
     and conclusion strength must be consistent with it
  2. audience -- controlled audience type; background-slide proportion must fit
     the audience (experts need little background); terminology notes expected
     for mixed audiences
  3. narrative spine -- roles follow the problem->method->evidence->conclusion
     order (results grouped, discussion after results); not paper-ToC order
  4. claim strength -- every content slide declares an evidence strength
     (strong/moderate/preliminary); "strong" requires sourced data claims and a
     measurement figure or replicated data; "preliminary" requires the
     limitation to be stated (uncertainties or notes)
  5. Q&A preparation -- qa[] covers mechanism/data/control/limitation; every
     answer point is page-sourced; referenced backup slides exist (role=backup);
     numbers in answer points are registered

Usage:
  python3 talk_ledger.py validate --ledger L.json --assets DIR --report R.json
  python3 talk_ledger.py repair --ledger L.json --assets DIR \
      --repaired-ledger OUT.json --report R.json
Exit 0 = valid (warnings allowed), 2 = invalid. The repair subcommand only
fills unambiguous missing numeric source evidence (numeric_repair.py); it
never weakens validation and preserves the tailored talk fields (goal,
audience, strength, qa) verbatim. Repair exits 0 with unresolved items,
2 on input/IO/schema errors.
"""
import argparse
import json
import os
import re
import sys

ROLES = {"title", "background", "methods", "results", "discussion",
         "conclusion", "limitations", "backup"}
AUDIENCES = {"reviewers", "defense", "group", "collaborators", "mixed", "public"}
STRENGTHS = {"strong", "moderate", "preliminary"}
QA_CATEGORIES = {"mechanism", "data", "control", "limitation", "other"}
QA_CORE = {"mechanism", "data", "control", "limitation"}
# background proportion ceiling by audience (background slides / content slides)
BG_CEILING = {"reviewers": 0.25, "defense": 0.30, "group": 0.40,
              "collaborators": 0.35, "mixed": 0.40, "public": 0.50}
SPINE = ["title", "background", "methods", "results", "discussion", "conclusion"]
MAX_BULLETS = 6
MAX_BULLET_CHARS = 110

from numeric_validation import (extract_numbers, nonempty, number_keys,
                                same_file_page, source_complete,
                                validate_numeric_coverage)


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
    qa = ledger.get("qa", [])
    if not meta.get("title"):
        errors.append("meta.title is required")
    if not slides:
        errors.append("no slides defined")

    # ---------- report goal ----------
    goal = meta.get("goal", {})
    if not goal.get("statement"):
        errors.append("meta.goal.statement is required: what this talk must achieve, "
                      "stated as a checkable objective")
    if not goal.get("success_criteria"):
        warnings.append("meta.goal.success_criteria missing: list 1-3 checkable criteria "
                        "(e.g. 'reviewers accept the novelty claim')")

    # ---------- audience ----------
    aud = meta.get("audience", {})
    atype = aud.get("type")
    if atype not in AUDIENCES:
        errors.append(f"meta.audience.type must be one of {sorted(AUDIENCES)}, got {atype!r}")
    if not aud.get("concerns"):
        warnings.append("meta.audience.concerns missing: list what this audience cares "
                        "about / will challenge")

    # ---------- slides: structure ----------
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
    main_slides = [s for s in slides if s.get("role") != "backup"]
    if minutes and len(main_slides) > int(minutes) + 3:
        warnings.append(f"{len(main_slides)} main slides for {minutes} minutes "
                        f"(> ~1 slide/min); compress or move detail to backup")

    # A declared slide/page budget is a hard contract limit, not an advisory.
    # max_main_slides caps the main narrative only; max_slides/max_pages/slide_limit/
    # page_limit caps the whole deck (backup pages included).
    for cap_key, counted, label in (
            ("max_slides", slides, "deck"),
            ("max_pages", slides, "deck"),
            ("slide_limit", slides, "deck"),
            ("page_limit", slides, "deck"),
            ("max_main_slides", main_slides, "main narrative")):
        cap = meta.get(cap_key)
        if isinstance(cap, str) and cap.strip().isdigit():
            cap = int(cap)
        if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
            if len(counted) > cap:
                errors.append(f"{len(counted)} {label} slides exceed the declared "
                              f"{cap_key}={cap}; cut slides or move detail out "
                              f"(layout_repair.py --max-slides {cap} inserts only "
                              "while room remains)")
            break

    # ---------- narrative spine order ----------
    main_roles = [s.get("role") for s in main_slides]
    seen = []
    for r in main_roles:
        if r in SPINE and (not seen or r != seen[-1]):
            seen.append(r)
    idx = [SPINE.index(r) for r in seen]
    if idx != sorted(idx):
        errors.append(f"narrative spine out of order: {seen}; expected the "
                      f"problem->method->evidence->conclusion order (backup slides exempt)")
    if "results" not in roles:
        warnings.append("no results slide: the evidence spine is missing")

    # ---------- audience fit: background proportion ----------
    if atype in BG_CEILING:
        n_bg = sum(1 for r in main_roles if r == "background")
        n_content = max(len(main_roles) - 1, 1)  # exclude title
        ratio = n_bg / n_content
        if ratio > BG_CEILING[atype]:
            warnings.append(f"background ratio {ratio:.0%} exceeds the {atype} ceiling "
                            f"{BG_CEILING[atype]:.0%}; this audience needs less铺垫, "
                            f"move detail to backup or compress")
    if atype in {"mixed", "public"} and not meta.get("glossary_notes"):
        warnings.append(f"audience={atype}: register meta.glossary_notes listing the "
                        f"terms that must be explained on-slide")

    # ---------- per-slide checks ----------
    for s in slides:
        where = f"slide {s.get('seq')} ({s.get('role')})"
        bullets = s.get("bullets", [])
        role = s.get("role")
        if role not in {"title", "backup"}:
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
                errors.append(f"{where}: bullet '{txt[:24]}…' lacks page-level source")
        for f in s.get("figures", []):
            fpath = f.get("file", "")
            full = fpath if os.path.isabs(fpath) else os.path.join(assets_dir or ".", fpath)
            if not os.path.exists(full):
                errors.append(f"{where}: figure file missing: {full}")
            src = f.get("source", {})
            if not src.get("page"):
                errors.append(f"{where}: figure '{fpath}' lacks the paper page it comes from")
            if not src.get("figure"):
                warnings.append(f"{where}: figure '{fpath}' has no figure number")
        for i, d in enumerate(s.get("data_claims", [])):
            src = d.get("source", {})
            if not isinstance(src, dict):
                src = {}
            for field in ("file", "page", "quote"):
                if not nonempty(src.get(field)):
                    errors.append(f"{where}: data_claims[{i}] "
                                  f"'{str(d.get('text'))[:24]}…' requires nonempty source.{field}")

        # claim strength annotation and calibration
        if role in {"results", "discussion", "conclusion", "limitations"}:
            st = s.get("strength")
            if st not in STRENGTHS:
                errors.append(f"{where}: declare evidence strength "
                              f"{sorted(STRENGTHS)} for this claim slide")
            elif st == "strong":
                has_data = bool(s.get("data_claims"))
                has_measure = any(f.get("source", {}).get("kind") == "measurement"
                                  for f in s.get("figures", []))
                if not has_data and not has_measure:
                    errors.append(f"{where}: strength=strong requires sourced data_claims "
                                  f"or a measurement figure; otherwise downgrade to "
                                  f"moderate/preliminary")
            elif st == "preliminary":
                noted = bool(ledger.get("uncertainties")) or "局限" in s.get("notes", "") \
                        or "limitation" in s.get("notes", "").lower()
                if not noted:
                    warnings.append(f"{where}: strength=preliminary but no limitation is "
                                    f"recorded (uncertainties[] or notes); state the limit")

        # Strict value+unit+source coverage for every builder-visible field.
        # Speaker notes are not visible and are not numerically scanned.
        errors.extend(validate_numeric_coverage(s, where, meta))

        # notes present and not a copy
        notes = (s.get("notes") or "").strip()
        if not notes:
            errors.append(f"{where}: speaker notes missing")
        else:
            slide_text = " ".join([s.get("title", "")] + [b.get("text", "") for b in bullets])
            a, b_ = tokenize(notes), tokenize(slide_text)
            if a and b_ and len(a & b_) / max(len(a | b_), 1) > 0.75:
                warnings.append(f"{where}: notes largely repeat the slide text; notes should "
                                f"add transitions, emphasis and backup answers")

    # ---------- Q&A preparation ----------
    if not qa:
        errors.append("qa[] is required: anticipate questions on mechanism, data, "
                      "control and limitation with sourced answer points")
    covered = set()
    backup_seqs = {s["seq"] for s in slides if s.get("role") == "backup"}
    for q in qa:
        qid = q.get("id", "?")
        cat = q.get("category")
        if cat not in QA_CATEGORIES:
            errors.append(f"qa {qid}: category must be one of {sorted(QA_CATEGORIES)}")
        else:
            covered.add(cat)
        if not q.get("question"):
            errors.append(f"qa {qid}: question text missing")
        pts = q.get("answer_points", [])
        if not pts:
            errors.append(f"qa {qid}: answer_points missing (口径一致的可引用回答要点)")
        for p in pts:
            src = p.get("source", {})
            if not src.get("page"):
                errors.append(f"qa {qid}: answer point '{str(p.get('text'))[:24]}…' "
                              f"lacks page source")
            for token in extract_numbers(str(p.get("text", ""))):
                key = token["key"]
                registered = []
                for s in slides:
                    for d in s.get("data_claims", []):
                        dsrc = d.get("source", {})
                        if not isinstance(dsrc, dict) or not source_complete(dsrc):
                            continue
                        if key in number_keys(str(d.get("text", ""))) \
                                and key in number_keys(dsrc.get("quote", "")):
                            registered.append(dsrc)
                if not registered:
                    errors.append(f"qa {qid}: number '{token['raw']}' in an answer point "
                                  f"is not registered by a source-backed data_claim")
                elif not any(same_file_page(src, dsrc) for dsrc in registered):
                    errors.append(f"qa {qid}: number '{token['raw']}' source.file/page "
                                  f"does not match its data_claim source")
                if nonempty(src.get("quote")) and key not in number_keys(src.get("quote", "")):
                    errors.append(f"qa {qid}: number '{token['raw']}' is absent with the "
                                  f"same value/unit from the answer point source.quote")
        bs = q.get("backup_slide")
        if bs is not None and bs not in backup_seqs:
            errors.append(f"qa {qid}: backup_slide {bs} does not reference a backup slide "
                          f"(existing backup slides: {sorted(backup_seqs) or 'none'})")
    missing = QA_CORE - covered
    if qa and missing:
        warnings.append(f"qa[] does not cover: {sorted(missing)}; anticipate challenges on "
                        f"mechanism, data, control and limitation")

    report.update({
        "valid": not errors, "errors": errors, "warnings": warnings,
        "counts": {"slides": len(slides),
                   "backup_slides": len(backup_seqs),
                   "qa_items": len(qa),
                   "data_claims": sum(len(s.get("data_claims", [])) for s in slides),
                   "uncertainties": len(ledger.get("uncertainties", []))},
    })


def main():
    ap = argparse.ArgumentParser(description="Validate a talk-content ledger.")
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
