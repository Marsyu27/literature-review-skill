#!/usr/bin/env python3
"""deck_edit.py -- instruction-driven editing of a slide ledger with version records.

Part of the academic-deck-studio skill. Pure Python 3 stdlib.

The agent does the thinking (rewriting bullets for compression, a new audience or
another language); this script applies structural operations deterministically,
enforces edit-time invariants, and records exactly what changed:

  ops: move / drop / merge / rewrite
  invariants after every edit:
    * numeric invariance -- numbers that were on a slide must survive the rewrite
      (unless the bullet was explicitly dropped); NEW numbers are flagged because
      every number on a slide must come from the source material
    * term consistency -- glossary terms (gene/method/material names, units) must
      not vanish or be silently reworded
    * ledger is re-validated (delegates to ppt_ledger.py validate)
  version records: writes the new ledger (vN) plus a changes JSON (per-op entries,
  check results); "diff" compares any two ledger versions slide by slide so any
  round can be reviewed or rolled back by rebuilding from an older ledger.

Usage:
  python3 deck_edit.py apply --edits edit_ops.json --assets assets/ \
      --skill-dir /skills/weekly-skill [--report edit_report.json]
  python3 deck_edit.py diff --a ppt_ledger.v1.json --b ppt_ledger.v2.json [--report diff.json]
"""
import argparse
import json
import os
import re
import subprocess
import sys

NUM_RE = re.compile(r"\d+(?:\.\d+)?")
OPS = {"move", "drop", "merge", "rewrite"}


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def slide_numbers(s):
    nums = set()
    for b in s.get("bullets", []):
        nums.update(NUM_RE.findall(b.get("text", "")))
    if s.get("takeaway"):
        nums.update(NUM_RE.findall(s["takeaway"]))
    for d in s.get("data_claims", []):
        nums.update(NUM_RE.findall(str(d.get("text", ""))))
    return nums


def slide_text(s):
    parts = [s.get("title", ""), s.get("takeaway", "")] + [b.get("text", "") for b in s.get("bullets", [])]
    return " ".join(parts)


def apply_ops(base, edits, warnings):
    slides = {s["seq"]: dict(s) for s in base.get("slides", [])}
    order = [s["seq"] for s in sorted(base.get("slides", []), key=lambda x: x.get("seq", 0))]
    changes = []
    glossary = [t for t in edits.get("glossary", []) if t]

    for op in edits.get("ops", []):
        kind = op.get("op")
        if kind not in OPS:
            raise SystemExit(f"ERROR: unknown op '{kind}'. Allowed: {sorted(OPS)}")
        entry = {"op": kind, "reason": op.get("reason", ""), "editor": op.get("editor", "agent")}
        if kind == "move":
            tgt, after = op.get("slide"), op.get("after")
            if tgt not in slides or after not in slides:
                raise SystemExit(f"ERROR: move references unknown slide(s) {tgt}/{after}")
            order.remove(tgt)
            order.insert(order.index(after) + 1, tgt)
            entry.update({"slide": tgt, "after": after})
        elif kind == "drop":
            for tgt in op.get("slides", []):
                if tgt not in slides:
                    raise SystemExit(f"ERROR: drop references unknown slide {tgt}")
                entry.setdefault("dropped", []).append(
                    {"seq": tgt, "title": slides[tgt].get("title", "")})
                del slides[tgt]
                order.remove(tgt)
        elif kind == "merge":
            group = op.get("slides", [])
            if len(group) < 2 or any(g not in slides for g in group):
                raise SystemExit(f"ERROR: merge needs >=2 existing slides, got {group}")
            keep = group[0]
            merged = slides[keep]
            before = [slides[g].get("title", "") for g in group]
            for g in group[1:]:
                merged.setdefault("bullets", []).extend(slides[g].get("bullets", []))
                merged.setdefault("figures", []).extend(slides[g].get("figures", []))
                merged.setdefault("data_claims", []).extend(slides[g].get("data_claims", []))
                notes_a, notes_b = merged.get("notes", ""), slides[g].get("notes", "")
                merged["notes"] = (notes_a + "\n" + notes_b).strip()
                del slides[g]
                order.remove(g)
            if op.get("into_title"):
                merged["title"] = op["into_title"]
            entry.update({"merged": group, "before_titles": before})
        elif kind == "rewrite":
            tgt = op.get("slide")
            if tgt not in slides:
                raise SystemExit(f"ERROR: rewrite references unknown slide {tgt}")
            before_nums = slide_numbers(slides[tgt])
            before_text = slide_text(slides[tgt])
            for field in ("title", "bullets", "takeaway", "notes", "figures", "data_claims"):
                if field in op:
                    slides[tgt][field] = op[field]
            after_nums = slide_numbers(slides[tgt])
            lost = sorted(before_nums - after_nums)
            new = sorted(n for n in after_nums - before_nums if len(n) >= 2)
            entry.update({"slide": tgt,
                          "numbers_lost": lost,
                          "numbers_new": new,
                          "numbers_new_note": "new numbers must trace to the source material"})
            if lost:
                warnings.append(f"rewrite slide {tgt}: numbers dropped {lost}; "
                                f"confirm each was intentionally removed")
            if new:
                warnings.append(f"rewrite slide {tgt}: NEW numbers appeared {new}; "
                                f"register their source in data_claims")
            for term in glossary:
                if term in before_text and term not in slide_text(slides[tgt]):
                    warnings.append(f"rewrite slide {tgt}: glossary term '{term}' vanished; "
                                    f"terminology must stay consistent with the paper")
                    entry.setdefault("terms_lost", []).append(term)
        changes.append(entry)

    # renumber contiguously and rebuild
    new_slides = []
    for i, seq in enumerate(order, start=1):
        s = slides[seq]
        s["seq"] = i
        new_slides.append(s)
    out = dict(base)
    out["slides"] = new_slides
    if edits.get("version_note"):
        out.setdefault("version_history", []).append(edits["version_note"])
    return out, changes


def diff_ledgers(a, b):
    sa = {s["seq"]: s for s in a.get("slides", [])}
    sb = {s["seq"]: s for s in b.get("slides", [])}
    # match by title first, then by position
    def key(s):
        return s.get("title", "")
    ta, tb = {key(s): s for s in sa.values()}, {key(s): s for s in sb.values()}
    added = [k for k in tb if k not in ta]
    dropped = [k for k in ta if k not in tb]
    changed = []
    for k in ta.keys() & tb.keys():
        x, y = ta[k], tb[k]
        if slide_text(x) != slide_text(y) or x.get("notes") != y.get("notes"):
            changed.append({"title": k,
                            "bullets_before": len(x.get("bullets", [])),
                            "bullets_after": len(y.get("bullets", [])),
                            "notes_changed": x.get("notes") != y.get("notes")})
    return {"slides_added": added, "slides_dropped": dropped, "slides_changed": changed,
            "count_before": len(sa), "count_after": len(sb)}


def main():
    ap = argparse.ArgumentParser(description="Apply edit ops to a slide ledger / diff two versions.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("apply")
    a1.add_argument("--edits", required=True, help="edit ops JSON (see references/edit-operations.md)")
    a1.add_argument("--assets", default=".")
    a1.add_argument("--skill-dir", default=os.path.dirname(os.path.abspath(__file__)) + "/..")
    a1.add_argument("--report", default=None)
    a2 = sub.add_parser("diff")
    a2.add_argument("--a", required=True)
    a2.add_argument("--b", required=True)
    a2.add_argument("--report", default=None)
    args = ap.parse_args()

    if args.cmd == "diff":
        result = diff_ledgers(load(args.a), load(args.b))
        if args.report:
            with open(args.report, "w", encoding="utf-8") as fh:
                json.dump(result, fh, ensure_ascii=False, indent=2)
        print(json.dumps(result, ensure_ascii=False))
        return

    edits = load(args.edits)
    base_dir = os.path.dirname(os.path.abspath(args.edits))

    def resolve(p):
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base_dir, p))

    base = load(resolve(edits["base_ledger"]))
    warnings = []
    out, changes = apply_ops(base, edits, warnings)
    out_path = resolve(edits["out_ledger"])
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)

    # re-validate the edited ledger with the standard validator
    validator = os.path.normpath(os.path.join(args.skill_dir, "scripts", "ppt_ledger.py"))
    report_path = (args.report or out_path + ".validation.json")
    rc = subprocess.call([sys.executable, validator, "validate", "--ledger", out_path,
                          "--assets", args.assets, "--report", report_path])
    with open(report_path, encoding="utf-8") as fh:
        validation = json.load(fh)
    changes_path = resolve(edits["changes_out"]) if edits.get("changes_out") \
        else out_path.replace(".json", ".changes.json")
    with open(changes_path, "w", encoding="utf-8") as fh:
        json.dump({"base": edits["base_ledger"], "out": out_path,
                   "ops": changes, "edit_warnings": warnings,
                   "revalidation": {"valid": validation["valid"],
                                    "n_errors": len(validation["errors"]),
                                    "n_warnings": len(validation["warnings"])}},
                  fh, ensure_ascii=False, indent=2)
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    print(json.dumps({"out_ledger": out_path, "slides": len(out.get("slides", [])),
                      "ops_applied": len(changes), "edit_warnings": len(warnings),
                      "revalid": validation["valid"], "changes": changes_path},
                     ensure_ascii=False))
    sys.exit(0 if validation["valid"] else 2)


if __name__ == "__main__":
    main()
