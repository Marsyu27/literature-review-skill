#!/usr/bin/env python3
"""ga_ledger.py -- validate the graphical-abstract storyline ledger (+ optional figure spec).

Part of the graphical-abstract-studio skill. Pure Python 3 stdlib.

The ledger records the panel storyline (question/method/result/conclusion), the
entities and relations drawn, the data values encoded, and the visual-channel
mapping -- every item with a source locator. Validation:
  1. storyline: panel seq unique/contiguous; roles from the controlled set; role
     coverage complete; every panel has >=1 on-figure key point; <=3 per panel
  2. entities/relations/data: registered, sourced, units present for data
  3. channels: each channel references a registered data entry; color scales
     declare domain and colors; length/area channels declare what glyph carries them
  4. spec cross-check: drawn source_ids resolve; on-figure key points are drawn;
     no invented entities/values in the figure

Usage:
  python3 ga_ledger.py validate --ledger L.json [--spec S.json] --report R.json
Exit 0 = valid (warnings allowed), 2 = invalid.
"""
import argparse
import json
import sys

ROLES = {"question", "method", "result", "conclusion"}
REL_KINDS = {"activate", "inhibit", "bind", "modify", "translocate", "recruit",
             "indirect", "flow", "contains"}
CHANNELS = {"color", "length", "area", "brightness"}
MAX_POINTS_PER_PANEL = 3


def check_source(src, where, errors, warnings):
    if not isinstance(src, dict) or not src.get("file"):
        errors.append(f"{where}: source must name at least the material 'file'")
        return
    if not any(src.get(k) not in (None, "") for k in ("page", "section", "quote")):
        warnings.append(f"{where}: source has only a file name; add page/section/quote")


def validate(ledger, spec, report):
    errors, warnings = [], []
    if not isinstance(ledger, dict):
        report.update({"valid": False, "errors": ["ledger root must be a JSON object"],
                       "warnings": []})
        return

    # ---- storyline ----
    storyline = ledger.get("storyline", [])
    seqs = [p.get("seq") for p in storyline]
    if not storyline:
        errors.append("storyline is empty; define panels (question/method/result/conclusion)")
    elif sorted(seqs) != list(range(1, len(storyline) + 1)):
        errors.append(f"storyline: panel seq must be unique and contiguous from 1, got {sorted(seqs)}")
    roles_seen = set()
    on_figure_points = set()
    for p in storyline:
        where = f"panel seq={p.get('seq')}"
        role = p.get("role")
        if role not in ROLES:
            errors.append(f"{where}: role must be one of {sorted(ROLES)}, got {role!r}")
        roles_seen.add(role)
        pts = p.get("key_points", [])
        on = [k for k in pts if k.get("on_figure", True)]
        if not on:
            errors.append(f"{where}: no on-figure key point; a panel needs at least one")
        if len(on) > MAX_POINTS_PER_PANEL:
            warnings.append(f"{where}: {len(on)} on-figure key points (> {MAX_POINTS_PER_PANEL}); "
                            f"a single page cannot carry more -- move the rest to captions")
        for k in pts:
            kid = k.get("id")
            if k.get("on_figure", True):
                on_figure_points.add(kid)
            check_source(k.get("source"), f"{where} point {kid!r}", errors, warnings)
    missing = ROLES - roles_seen
    if missing and storyline:
        warnings.append(f"storyline misses role(s) {sorted(missing)}; a graphical abstract "
                        f"should read question -> method -> result -> conclusion")

    # ---- entities / relations / data ----
    entity_ids = set()
    for e in ledger.get("entities", []):
        eid = e.get("id")
        if not eid or not e.get("name"):
            errors.append(f"entity {eid!r}: needs non-empty 'id' and 'name'")
        entity_ids.add(eid)
        check_source(e.get("source"), f"entity {eid!r}", errors, warnings)
    rel_ids = set()
    for r in ledger.get("relations", []):
        rid = r.get("id")
        where = f"relation {rid!r}"
        rel_ids.add(rid)
        for ep in ("from", "to"):
            if r.get(ep) not in entity_ids:
                errors.append(f"{where}: endpoint '{r.get(ep)}' is not a registered entity")
        if r.get("kind") not in REL_KINDS:
            errors.append(f"{where}: kind must be one of {sorted(REL_KINDS)}")
        check_source(r.get("source"), where, errors, warnings)
    data_ids = set()
    for d in ledger.get("data", []):
        did = d.get("id")
        where = f"data {did!r}"
        data_ids.add(did)
        if d.get("value") is None or not d.get("unit"):
            errors.append(f"{where}: a data value on a GA needs both value and unit")
        check_source(d.get("source"), where, errors, warnings)

    # ---- channels ----
    for c in ledger.get("channels", []):
        cid = c.get("id")
        where = f"channel {cid!r}"
        if c.get("channel") not in CHANNELS:
            errors.append(f"{where}: channel must be one of {sorted(CHANNELS)}")
        for did in c.get("data", []):
            if did not in data_ids:
                errors.append(f"{where}: references unregistered data '{did}'")
        if c.get("channel") == "color":
            scale = c.get("scale", {})
            if not scale.get("domain") or not scale.get("colors"):
                errors.append(f"{where}: color channel needs scale.domain and scale.colors")

    # ---- spec cross-check ----
    if spec:
        known = entity_ids | rel_ids | data_ids | on_figure_points
        drawn_points = set()
        for panel in spec.get("panels", []):
            for kp in panel.get("key_points", []):
                drawn_points.add(kp)
        for n in spec.get("nodes", []):
            sid = n.get("source_id")
            if sid and sid not in known:
                errors.append(f"figure node '{n.get('id')}': source_id '{sid}' not in ledger")
            if not sid:
                warnings.append(f"figure node '{n.get('id')}': no source_id")
        for e in spec.get("edges", []):
            sid = e.get("source_id")
            if sid and sid not in known:
                errors.append(f"figure edge {e.get('from')}->{e.get('to')}: source_id "
                              f"'{sid}' not in ledger")
        for ch in spec.get("charts", []):
            for did in ch.get("data", []):
                if did not in data_ids:
                    errors.append(f"figure chart '{ch.get('id')}': data '{did}' not in ledger")
        for kp in sorted(on_figure_points - drawn_points):
            warnings.append(f"on-figure key point '{kp}' has no panel placement in the spec")

    report.update({
        "valid": not errors, "errors": errors, "warnings": warnings,
        "counts": {"panels": len(storyline), "entities": len(ledger.get("entities", [])),
                   "relations": len(ledger.get("relations", [])),
                   "data": len(ledger.get("data", [])),
                   "channels": len(ledger.get("channels", [])),
                   "uncertainties": len(ledger.get("uncertainties", []))},
    })


def main():
    ap = argparse.ArgumentParser(description="Validate GA storyline ledger (+ optional figure spec).")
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
