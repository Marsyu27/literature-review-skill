#!/usr/bin/env python3
"""ledger.py -- validate the entity-relation-data ledger against a figure spec.

Part of the sci-schematic-studio skill. Pure Python 3 stdlib.

The ledger (ledger.json) is written by the agent while reading the source materials;
it is the factual gate: nothing enters the figure unless it is registered here with a
source locator. This validator enforces structure and cross-references; scientific
judgement (is the relation really inhibition?) stays with the agent/judge.

Beyond resolving source_ids, --spec cross-checks enforce (v1.2):
  * edge kind must equal the referenced ledger relation's kind;
  * edge endpoints must map back to the same entities (via node source_id);
    activate/inhibit/translocate/indirect/flow are directional, bind/parallel not;
  * node source_id must reference an entity whose name/aliases match the node label
    (aliases: per-entity "aliases": [...] or top-level "aliases": {"E1": [...]});
  * every number in node label/sublabel must appear in ledger data[] values or
    conditions, unless the node sets "numeric_exempt": true (justify in changes.json).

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
import os
import re
import sys

# Single source of truth: references/relation-kinds.json (shared with svg_schematic.py).
# The built-in set below is only an emergency fallback and mirrors that file; if the
# resource file is present it always wins.
DEFAULT_VOCAB = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "references", "relation-kinds.json")
FALLBACK_KINDS = {"activate", "inhibit", "bind", "translocate", "indirect",
                  "contains", "flow", "parallel"}


def load_rel_kinds(vocab_path, warnings):
    path = vocab_path or DEFAULT_VOCAB
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            vocab = json.load(fh)
        kinds = set(vocab.get("kinds", {}))
        if not kinds:
            raise SystemExit(f"ERROR: vocabulary file {path} has no kinds")
        return kinds
    warnings.append(f"vocabulary file not found at {path}; using built-in fallback "
                    f"(kept identical to references/relation-kinds.json)")
    return set(FALLBACK_KINDS)


SRC_KEYS = ("file", "page", "section", "quote")
# Numeric tokens not glued to letters/digits (EGFR/pY1068 etc. are not data values).
NUM_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?(?![A-Za-z0-9])")


def norm_name(s):
    """Normalize a name for matching: ignore whitespace and case."""
    return re.sub(r"\s+", "", str(s or "")).casefold()


def registered_numbers(data):
    nums = set()
    for d in data:
        for v in (str(d.get("value", "")), str(d.get("condition", ""))):
            nums.update(NUM_RE.findall(v))
    return nums


def check_source(src, where, errors, warnings):
    if not isinstance(src, dict) or not src.get("file"):
        errors.append(f"{where}: source must name at least the material 'file'")
        return
    if not any(src.get(k) not in (None, "") for k in ("page", "section", "quote")):
        warnings.append(f"{where}: source has only a file name; add page/section/quote "
                        f"so the element can be independently re-checked")


def validate(ledger, spec, report, rel_kinds=None):
    errors = []
    warnings = report.get("warnings", [])
    if rel_kinds is None:
        rel_kinds = load_rel_kinds(None, warnings)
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
        if r.get("kind") not in rel_kinds:
            errors.append(f"{where}: kind must be one of {sorted(rel_kinds)}, "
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

    # cross-check: figure spec must agree with the ledger, not merely reference it
    if spec:
        known = seen | rel_ids | {d.get("id") for d in data}
        ent_by_id = {e.get("id"): e for e in entities}
        rel_by_id = {r.get("id"): r for r in relations}
        node_by_id = {n.get("id"): n for n in spec.get("nodes", [])}
        data_nums = registered_numbers(data)
        # name aliases: per-entity "aliases": [...] and/or top-level "aliases": {"E1": [...]}
        global_aliases = ledger.get("aliases", {}) or {}
        aliases = {}
        for eid, ent in ent_by_id.items():
            names = {norm_name(ent.get("name"))}
            for a in ent.get("aliases", []) or []:
                names.add(norm_name(a))
            for a in global_aliases.get(eid, []) or []:
                names.add(norm_name(a))
            aliases[eid] = names

        for n in spec.get("nodes", []):
            nid = n.get("id")
            sid = n.get("source_id")
            if not sid:
                warnings.append(f"figure node '{nid}': no source_id; "
                                f"register its basis in the ledger")
                continue
            if sid not in known:
                errors.append(f"figure node '{nid}': source_id '{sid}' not in ledger")
                continue
            if sid not in ent_by_id:
                errors.append(f"figure node '{nid}': source_id '{sid}' must reference an "
                              f"entity, not a relation or data entry")
                continue
            # node label must match the entity name or a registered alias
            label = n.get("label", "")
            if label and norm_name(label) not in aliases[sid]:
                expected = sorted({ent_by_id[sid].get("name", "")} |
                                  set(ent_by_id[sid].get("aliases", []) or []) |
                                  set(global_aliases.get(sid, []) or []))
                errors.append(f"figure node '{nid}': label '{label}' does not match the "
                              f"name/aliases of entity '{sid}' (allowed: {expected})")
            # every numeric token in labels/sublabels must be registered in data[]
            if not n.get("numeric_exempt"):
                for field in ("label", "sublabel"):
                    for num in NUM_RE.findall(str(n.get(field, ""))):
                        if len(num) < 2 and "." not in num:
                            continue  # skip single digits (step numbers etc.)
                        if num not in data_nums:
                            errors.append(f"figure node '{nid}': number '{num}' in "
                                          f"{field} '{n.get(field)}' is not registered in "
                                          f"ledger data[]; add a data entry or set "
                                          f"numeric_exempt with justification")

        for ed in spec.get("edges", []):
            efrom, eto = ed.get("from"), ed.get("to")
            sid = ed.get("source_id")
            if efrom not in node_by_id or eto not in node_by_id:
                errors.append(f"figure edge {efrom}->{eto}: endpoint node missing in spec")
            if sid and sid not in known:
                errors.append(f"figure edge {efrom}->{eto}: source_id '{sid}' not in ledger")
            if not sid:
                warnings.append(f"figure edge {efrom}->{eto}: no source_id; "
                                f"register its basis in the ledger")
                continue
            if sid not in rel_by_id:
                errors.append(f"figure edge {efrom}->{eto}: source_id '{sid}' must reference "
                              f"a relation, not an entity or data entry")
                continue
            rel = rel_by_id[sid]
            # 1) kind must be identical to the ledger relation's kind
            if ed.get("kind") != rel.get("kind"):
                errors.append(f"figure edge {efrom}->{eto}: kind '{ed.get('kind')}' "
                              f"contradicts ledger relation '{sid}' kind '{rel.get('kind')}'")
            # 2) endpoints must map back to the same entities via node source_id
            nf, nt = node_by_id.get(efrom, {}), node_by_id.get(eto, {})
            ef_ent, et_ent = nf.get("source_id"), nt.get("source_id")
            if ef_ent and et_ent:
                actual = (ef_ent, et_ent)
                expected = (rel.get("from"), rel.get("to"))
                undirected = rel.get("kind") in {"parallel", "bind"}
                if actual != expected and not (undirected and actual == expected[::-1]):
                    errors.append(f"figure edge {efrom}->{eto}: entities {actual} do not "
                                  f"match ledger relation '{sid}' endpoints {expected}")
            else:
                warnings.append(f"figure edge {efrom}->{eto}: endpoint entities cannot be "
                                f"verified (node source_id missing)")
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
    ap.add_argument("--vocab", default=None,
                    help="controlled-vocabulary JSON (default: references/relation-kinds.json)")
    args = ap.parse_args()

    with open(args.ledger, encoding="utf-8") as fh:
        ledger = json.load(fh)
    spec = None
    if args.spec:
        with open(args.spec, encoding="utf-8") as fh:
            spec = json.load(fh)
    report = {}
    rel_kinds = load_rel_kinds(args.vocab, report.setdefault("warnings", []))
    validate(ledger, spec, report, rel_kinds=rel_kinds)
    report["vocabulary"] = args.vocab or DEFAULT_VOCAB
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
