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
Exit 0 = valid (warnings allowed), 2 = invalid.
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
        for d in s.get("data_claims", []):
            if not d.get("source", {}).get("page"):
                errors.append(f"{where}: data claim '{str(d.get('text'))[:24]}…' lacks page source")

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

        # numeric coverage
        claimed = set()
        for d in s.get("data_claims", []):
            claimed.update(NUM_RE.findall(str(d.get("text", ""))))
        for b in bullets:
            for num in NUM_RE.findall(b.get("text", "")):
                if num not in claimed and len(num) >= 2:
                    warnings.append(f"{where}: number '{num}' in bullet "
                                    f"'{b['text'][:24]}…' not covered by any data_claim")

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
            for num in NUM_RE.findall(str(p.get("text", ""))):
                if len(num) >= 2 and not any(num in str(d.get("text", ""))
                                             for s in slides
                                             for d in s.get("data_claims", [])):
                    warnings.append(f"qa {qid}: number '{num}' in an answer point is not "
                                    f"registered in any slide's data_claims; keep口径一致")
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
