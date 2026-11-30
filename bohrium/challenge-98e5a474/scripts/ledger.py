#!/usr/bin/env python3
"""ledger.py -- validate the entity-relation-data ledger against a figure spec.

Part of the sci-schematic-studio skill. Pure Python 3 stdlib.

The ledger (ledger.json) is written by the agent while reading the source materials;
it is the factual gate: nothing enters the figure unless it is registered here with a
source locator. This validator enforces structure and cross-references; scientific
judgement (is the relation really inhibition?) stays with the agent/judge.

ledger.json schema:
{
  "case_id": "...",                       # copied from /input/case.json
  "entities":    [{"id": "E1", "name": "EGFR", "type": "protein",
                   "source": {"file": "paper.pdf", "page": 3, "section": "Results",
                               "quote": "EGFR phosphorylates ..."}}],
  "relations":   [{"id": "R1", "from": "E1", "to": "E2",
                   "kind": "activate|inhibit|bind|translocate|indirect|contains|flow|parallel",
                   "direction": "forward", "source": {...same locator shape...}}],
  "data":        [{"id": "D1", "subject": "E3", "value": 12.5, "unit": "nM",
                   "condition": "24 h", "source": {...}}],
  "constraints": [{"id": "C1", "kind": "export|layout|legend|edit-scope",
                   "detail": "single column 85 mm, PDF+PNG 300 dpi", "source": {...}}],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...",
                     "handling": "excluded | drawn-as-indirect | flagged-in-result"}]
}

Usage:
  python3 ledger.py validate --ledger ledger.json [--spec figure_spec.json] --report report.json
Exit 0 = valid (warnings allowed), 2 = invalid.
"""
import argparse
import json
import sys

REL_KINDS = {"activate", "inhibit", "bind", "translocate", "indirect",
             "contains", "flow", "parallel"}
SRC_KEYS = ("file", "page", "section", "quote")


def check_source(src, where, errors, warnings):
    if not isinstance(src, dict) or not src.get("file"):
        errors.append(f"{where}: source must name at least the material 'file'")
        return
    if not any(src.get(k) not in (None, "") for k in ("page", "section", "quote")):
        warnings.append(f"{where}: source has only a file name; add page/section/quote "
                        f"so the element can be independently re-checked")


def validate(ledger, spec, report):
    errors, warnings = [], []
    if not isinstance(ledger, dict):
        errors.append("ledger root must be a JSON object")
        report.update({"errors": errors, "warnings": warnings, "valid": False})
        return

    entities = ledger.get("entities", [])
    relations = ledger.get("relations", [])
    data = ledger.get("data", [])
    seen = set()
    entity_ids = set()

    for e in entities:
        eid = e.get("id")
        where = f"entity {eid!r}"
        if not eid or not e.get("name"):
            errors.append(f"{where}: needs non-empty 'id' and 'name'")
        if eid in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(eid)
        entity_ids.add(eid)
        check_source(e.get("source"), where, errors, warnings)

    rel_ids = set()
    for r in relations:
        rid = r.get("id")
        where = f"relation {rid!r}"
        if rid in rel_ids:
            errors.append(f"{where}: duplicate id")
        rel_ids.add(rid)
        for ep in ("from", "to"):
            if r.get(ep) not in entity_ids:
                errors.append(f"{where}: endpoint '{r.get(ep)}' is not a registered entity")
        if r.get("kind") not in REL_KINDS:
            errors.append(f"{where}: kind must be one of {sorted(REL_KINDS)}, "
                          f"got {r.get('kind')!r}")
        if r.get("from") == r.get("to") and r.get("kind") != "parallel":
            warnings.append(f"{where}: self-loop; confirm this is intended")
        check_source(r.get("source"), where, errors, warnings)

    for d in data:
        where = f"data {d.get('id')!r}"
        if d.get("value") is None or not d.get("unit"):
            warnings.append(f"{where}: value/unit incomplete; charts need both")
        if d.get("subject") and d["subject"] not in entity_ids:
            warnings.append(f"{where}: subject '{d['subject']}' not in entities")
        check_source(d.get("source"), where, errors, warnings)

    if not entities:
        errors.append("ledger has no entities; extract entities from the materials first")

    # cross-check: figure spec source_ids must resolve into the ledger
    if spec:
        known = seen | rel_ids | {d.get("id") for d in data}
        for n in spec.get("nodes", []):
            sid = n.get("source_id")
            if sid and sid not in known:
                errors.append(f"figure node '{n.get('id')}': source_id '{sid}' not in ledger")
            if not sid:
                warnings.append(f"figure node '{n.get('id')}': no source_id; "
                                f"register its basis in the ledger")
        for ed in spec.get("edges", []):
            sid = ed.get("source_id")
            if sid and sid not in known:
                errors.append(f"figure edge {ed.get('from')}->{ed.get('to')}: "
                              f"source_id '{sid}' not in ledger")
        # ledger coverage: registered relations that never reached the figure
        used = {ed.get("source_id") for ed in spec.get("edges", [])}
        for rid in rel_ids - used:
            warnings.append(f"ledger relation '{rid}' not drawn in this figure spec; "
                            f"confirm it is out of scope for this panel")

    report.update({
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "counts": {"entities": len(entities), "relations": len(relations),
                   "data": len(data),
                   "uncertainties": len(ledger.get("uncertainties", []))},
    })


def main():
    ap = argparse.ArgumentParser(description="Validate entity-relation-data ledger (+ optional figure spec).")
    ap.add_argument("cmd", choices=["validate"])
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--spec", default=None)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    with open(args.ledger, encoding="utf-8") as fh:
        ledger = json.load(fh)
    spec = None
    if args.spec:
        with open(args.spec, encoding="utf-8") as fh:
            spec = json.load(fh)
    report = {}
    validate(ledger, spec, report)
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
