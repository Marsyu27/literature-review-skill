#!/usr/bin/env python3
"""pathway_ledger.py -- validate the biological entity/interaction ledger and its figure spec.

Part of the bio-pathway-studio skill. Pure Python 3 stdlib.

Three validation layers (references/bio-entity-naming.md, interaction-grammar.md):
  1. structure: sources registered, endpoints exist, controlled vocabularies respected
  2. nomenclature: gene/protein/complex writing conventions per organism, alias collisions,
     gene-vs-protein same-name disambiguation
  3. topology/consistency: translocation partners in different compartments, binding
     partners co-localised, figure spec source_ids resolve into the ledger, node
     compartments match lanes, encodings trace to ledger data entries

Usage:
  python3 pathway_ledger.py validate --ledger L.json [--spec S.json] --report R.json
Exit 0 = valid (warnings allowed), 2 = invalid.
"""
import argparse
import json
import re
import sys

REL_KINDS = {"activate", "inhibit", "bind", "modify", "translocate",
             "recruit", "indirect", "flow", "contains"}
ENTITY_CLASSES = {"gene", "protein", "complex", "metabolite", "rna", "cell",
                  "compartment", "process"}
EVIDENCE = {"strong", "putative", "uncertain"}
MODS = {"P", "Ub", "Ac", "Me", "G", "?"}


def check_source(src, where, errors, warnings):
    if not isinstance(src, dict) or not src.get("file"):
        errors.append(f"{where}: source must name at least the material 'file'")
        return
    if not any(src.get(k) not in (None, "") for k in ("page", "section", "quote")):
        warnings.append(f"{where}: source has only a file name; add page/section/quote "
                        f"so the element can be independently re-checked")


def naming_checks(e, organism, warnings):
    name, cls = e.get("name", ""), e.get("entity_class")
    where = f"entity {e.get('id')!r} ({cls} '{name}')"
    if cls == "gene":
        if organism == "human" and not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]*", name):
            warnings.append(f"{where}: human gene symbols are expected ALL-CAPS "
                            f"(e.g. EGFR); keep the ledger spelling exactly as the source")
        if organism == "mouse" and not re.fullmatch(r"[A-Z][a-z0-9]*", name):
            warnings.append(f"{where}: mouse gene symbols are expected Capitalized (e.g. Egfr)")
    if cls == "protein" and organism in ("human",) and name.islower():
        warnings.append(f"{where}: human protein names are expected ALL-CAPS roman")
    if cls == "complex" and not re.search(r"[:/·\-]|complex", name, re.I):
        warnings.append(f"{where}: declared complex but the name looks like a single entity; "
                        f"write members (e.g. A:B) or confirm")


def validate(ledger, spec, report):
    errors, warnings = [], []
    if not isinstance(ledger, dict):
        report.update({"valid": False, "errors": ["ledger root must be a JSON object"],
                       "warnings": []})
        return
    organism = ledger.get("organism", "other")
    entities = ledger.get("entities", [])
    relations = ledger.get("relations", [])
    data = ledger.get("data", [])

    entity_ids, seen = set(), set()
    alias_owner = {}
    for e in entities:
        eid = e.get("id")
        where = f"entity {eid!r}"
        if not eid or not e.get("name"):
            errors.append(f"{where}: needs non-empty 'id' and 'name'")
        if eid in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(eid)
        entity_ids.add(eid)
        cls = e.get("entity_class")
        if cls not in ENTITY_CLASSES:
            warnings.append(f"{where}: entity_class should be one of {sorted(ENTITY_CLASSES)}, "
                            f"got {cls!r}")
        naming_checks(e, organism, warnings)
        for al in e.get("aliases", []):
            key = al.strip().lower()
            if key in alias_owner and alias_owner[key] != eid:
                warnings.append(f"alias '{al}' is registered for both '{alias_owner[key]}' and "
                                f"'{eid}'; disambiguate before drawing")
            alias_owner.setdefault(key, eid)
        check_source(e.get("source"), where, errors, warnings)

    # gene/protein same-name pairs must both exist with distinct classes, not merged
    by_name = {}
    for e in entities:
        by_name.setdefault(e.get("name", "").upper(), set()).add(e.get("entity_class"))
    for nm, classes in by_name.items():
        if "gene" in classes and "protein" in classes:
            warnings.append(f"'{nm}' appears as both gene and protein; keep them as separate "
                            f"entities and use italic for the gene label")

    rel_ids = set()
    comp_of = {e.get("id"): e.get("compartment") for e in entities}
    for r in relations:
        rid = r.get("id")
        where = f"relation {rid!r}"
        if rid in rel_ids:
            errors.append(f"{where}: duplicate id")
        rel_ids.add(rid)
        for ep in ("from", "to"):
            if r.get(ep) not in entity_ids:
                errors.append(f"{where}: endpoint '{r.get(ep)}' is not a registered entity")
        kind = r.get("kind")
        if kind not in REL_KINDS:
            errors.append(f"{where}: kind must be one of {sorted(REL_KINDS)}, got {kind!r}")
        ev = r.get("evidence", "strong")
        if ev not in EVIDENCE:
            warnings.append(f"{where}: evidence should be one of {sorted(EVIDENCE)}, got {ev!r}")
        if kind == "modify" and r.get("mod") not in MODS:
            warnings.append(f"{where}: modify relation needs mod in {sorted(MODS)} "
                            f"(P/Ub/Ac/Me/G/?), got {r.get('mod')!r}")
        if kind == "translocate" and r.get("from") != r.get("to"):
            c1, c2 = comp_of.get(r.get("from")), comp_of.get(r.get("to"))
            if c1 and c2 and c1 == c2:
                warnings.append(f"{where}: translocation but both endpoints sit in '{c1}'")
        if kind == "bind":
            c1, c2 = comp_of.get(r.get("from")), comp_of.get(r.get("to"))
            # extracellular ligand binding a membrane receptor is the normal case
            normal_cross = {c1, c2} == {"extracellular", "membrane"}
            if c1 and c2 and c1 != c2 and not normal_cross:
                warnings.append(f"{where}: binding partners in different compartments "
                                f"({c1} vs {c2}); confirm")
        check_source(r.get("source"), where, errors, warnings)

    for d in data:
        where = f"data {d.get('id')!r}"
        if d.get("value") is None or not d.get("unit"):
            warnings.append(f"{where}: value/unit incomplete")
        check_source(d.get("source"), where, errors, warnings)
    if not entities:
        errors.append("ledger has no entities; extract entities from the materials first")

    if spec:
        known = entity_ids | rel_ids | {d.get("id") for d in data}
        lanes = {ln.get("id") for ln in spec.get("lanes", [])}
        # entities that translocate legitimately appear in more than one compartment lane
        mobile = {r.get("from") for r in relations if r.get("kind") == "translocate"} | \
                 {r.get("to") for r in relations if r.get("kind") == "translocate"}
        for n in spec.get("nodes", []):
            sid = n.get("source_id")
            if sid and sid not in known:
                errors.append(f"figure node '{n.get('id')}': source_id '{sid}' not in ledger")
            if not sid:
                warnings.append(f"figure node '{n.get('id')}': no source_id; register its basis")
            grp = n.get("group")
            if grp and grp not in lanes:
                warnings.append(f"figure node '{n.get('id')}': group '{grp}' is not a declared lane")
            ent = next((e for e in entities if e.get("id") == sid), None)
            if ent and ent.get("compartment") and grp and ent["compartment"] != grp \
                    and not n.get("transmembrane") and sid not in mobile:
                warnings.append(f"figure node '{n.get('id')}': ledger compartment "
                                f"'{ent['compartment']}' != lane group '{grp}'")
        for ed in spec.get("edges", []):
            sid = ed.get("source_id")
            if sid and sid not in known:
                errors.append(f"figure edge {ed.get('from')}->{ed.get('to')}: "
                              f"source_id '{sid}' not in ledger")
        enc = spec.get("encoding", {})
        for key in ("fill_scale", "border_scale"):
            sid = enc.get(key, {}).get("source_id")
            if sid and sid not in known:
                errors.append(f"encoding '{key}': source_id '{sid}' not in ledger data")
        used = {ed.get("source_id") for ed in spec.get("edges", [])}
        for rid in rel_ids - used:
            warnings.append(f"ledger relation '{rid}' not drawn; confirm it is out of scope "
                            f"for this figure")

    report.update({
        "valid": not errors, "errors": errors, "warnings": warnings,
        "counts": {"entities": len(entities), "relations": len(relations),
                   "data": len(data),
                   "uncertainties": len(ledger.get("uncertainties", []))},
    })


def main():
    ap = argparse.ArgumentParser(description="Validate biological pathway ledger (+ optional figure spec).")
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
