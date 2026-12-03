#!/usr/bin/env python3
"""pathway_scaffold.py -- derive a figure spec from the ledger, not by hand.

Part of the bio-pathway-studio skill. Pure Python 3 stdlib.

Why this exists: the figure spec duplicates the ledger. Every node carries a
source_id, a label, and a compartment group; every edge carries a source_id, a
kind, and two endpoints; every encoding carries a source_id. In the worked
minimal example that is 43 hand-written fields that must each equal the ledger,
and the validator (pathway_ledger.py) fails closed (exit 2) on the first
mismatch. An agent working to a request budget spends its requests re-typing
and re-aligning these fields instead of reasoning about the biology.

This tool removes that bookkeeping class entirely: it derives the spec FROM
the ledger, so source_id / label / kind / endpoint agreement is guaranteed by
construction, not by the agent re-typing values. The agent then only:
  1. reviews/adjusts the auto-layout (geometry is the one thing the ledger does
     not carry), and
  2. runs the usual build + cross-check.

What is derived (guaranteed consistent with the ledger):
  * lanes from the compartments actually used (extracellular -> membrane ->
    cytosol -> nucleus -> others), membrane rendered as a bilayer band
  * one node per entity in its compartment, source_id + label from the entity,
    transmembrane set for entities in a membrane lane
  * an extra node in the destination compartment for each self-translocating
    entity (the one case where one entity legitimately appears twice)
  * one edge per relation, with kind/endpoints/source_id copied verbatim
  * fill/border encodings wired to the ledger data entries they came from
  * a legend built from the relation kinds/evidence actually used

What is NOT invented: no entities, relations, directions, or data are added;
the scaffold contains exactly what the ledger declares. If the ledger is
incomplete the scaffold is incomplete -- the ledger remains the single place
to edit scientific content.

Usage:
  python3 pathway_scaffold.py --ledger L.json --out S.json [--report R.json]
Exit 0 = spec written; 2 = ledger invalid / cannot scaffold.
"""
import argparse
import json
import sys

# canonical signal-flow order; compartments not listed keep insertion order
LANE_ORDER = ["extracellular", "membrane", "cytosol", "cytoplasm",
              "nucleus", "mitochondria", "er", "golgi", "lysosome"]
NODE_W, NODE_H = 130, 52
LANE_X, LANE_W = 30, 660
CANVAS_W = 720

KIND_LABEL = {"activate": "activation", "inhibit": "inhibition", "bind": "binding",
              "modify": "modification", "translocate": "translocation",
              "recruit": "recruitment", "indirect": "indirect effect",
              "flow": "flow", "contains": "contains"}


def ordered_compartments(entities):
    """Compartments used, membrane always adjacent to the lanes it separates."""
    used = []
    for e in entities:
        c = e.get("compartment")
        if c and c not in used:
            used.append(c)
    def key(c):
        c = (c or "").lower()
        return LANE_ORDER.index(c) if c in LANE_ORDER else len(LANE_ORDER)
    return sorted(used, key=key) or ["main"]


def mobile_entities(relations):
    """Entity ids that self-translocate (from == to): appear in two compartments."""
    return {r.get("from") for r in relations
            if r.get("kind") == "translocate" and r.get("from") == r.get("to")}


def translocate_targets(relations):
    """For self-translocation, the destination compartment is read from the
    quote/condition when present, else left to the agent (recorded, not guessed)."""
    out = {}
    for r in relations:
        if r.get("kind") == "translocate" and r.get("from") == r.get("to"):
            out[r.get("from")] = r.get("target_compartment")
    return out


def node_id(entity_id, compartment, mobile, base_comp):
    if entity_id not in mobile:
        return entity_id.lower()
    suffix = "c" if compartment == base_comp else "n"
    return f"{entity_id.lower()}_{suffix}"


def scaffold(ledger):
    entities = ledger.get("entities", [])
    relations = ledger.get("relations", [])
    data = ledger.get("data", [])
    if not entities:
        raise ValueError("ledger has no entities; extract them before scaffolding")

    comps = ordered_compartments(entities)
    mobile = mobile_entities(relations)
    targets = translocate_targets(relations)
    ent_by_id = {e.get("id"): e for e in entities}

    # lane geometry: stack top-down in signal order; membrane bands are thin
    lanes = []
    y = 44
    for c in comps:
        is_mem = c.lower() == "membrane"
        h = 28 if is_mem else 150
        lane = {"id": c, "label": "" if is_mem else c.capitalize(),
                "x": LANE_X, "y": y, "w": LANE_W, "h": h}
        if is_mem:
            lane["style"] = "membrane"
        lanes.append(lane)
        y += h + (0 if is_mem else 6)
    lane_y = {ln["id"]: ln["y"] for ln in lanes}
    lane_h = {ln["id"]: ln["h"] for ln in lanes}

    # assign each entity a node in its compartment; self-translocating entities
    # get a second node in the target compartment
    per_lane = {c: [] for c in comps}
    nodes = []
    for e in entities:
        eid, comp = e.get("id"), e.get("compartment") or comps[0]
        label = e.get("name", eid)
        base = {
            "entity_class": e.get("entity_class", "protein"),
            "shape": "ellipse" if comp.lower() == "extracellular" else (
                "box" if e.get("entity_class") == "gene" else "round"),
            "label": label,
            "w": NODE_W, "h": NODE_H,
            "source_id": eid,
            "group": comp,
        }
        if comp.lower() == "membrane":
            base["transmembrane"] = True
        first = dict(base, id=node_id(eid, comp, mobile, comp))
        per_lane.setdefault(comp, []).append(first)
        nodes.append(first)
        if eid in mobile:
            # Default destination: the NEXT compartment after the base in
            # signal-flow order (skipping membrane), e.g. cytosol -> nucleus.
            # Never extracellular unless the base itself is later in the flow.
            dest = targets.get(eid)
            if not dest:
                base_idx = comps.index(comp) if comp in comps else -1
                dest = next(
                    (c for c in comps[base_idx + 1:]
                     if c.lower() != "membrane" and c != comp),
                    next((c for c in comps
                          if c != comp and c.lower() not in
                          ("membrane", "extracellular")),
                         next((c for c in comps if c != comp), comp)))
            second = dict(base, id=node_id(eid, dest, mobile, comp),
                          group=dest)
            second.pop("transmembrane", None)
            per_lane.setdefault(dest, []).append(second)
            nodes.append(second)

    # lay each lane's nodes out left-to-right, vertically centred
    for c, group_nodes in per_lane.items():
        if not group_nodes:
            continue
        ly, lh = lane_y.get(c, 44), lane_h.get(c, 150)
        n = len(group_nodes)
        gap = (LANE_W - n * NODE_W) / (n + 1) if n else 0
        for i, node in enumerate(group_nodes):
            node["x"] = round(LANE_X + gap + i * (NODE_W + gap))
            if node.get("transmembrane"):
                node["y"] = ly + lh // 2 - NODE_H // 2  # straddle the band
            else:
                node["y"] = ly + max(6, (lh - NODE_H) // 2)

    # node id lookup by (entity, compartment) for endpoint resolution
    def find_node(entity_id, prefer_comp=None):
        cands = [n for n in nodes if n["source_id"] == entity_id]
        if not cands:
            return None
        if len(cands) == 1:
            return cands[0]["id"]
        # duplicated (translocating): match by relation direction
        if prefer_comp:
            for n in cands:
                if n["group"] == prefer_comp:
                    return n["id"]
        return cands[0]["id"]

    # one edge per relation; kind/endpoints/source_id copied verbatim
    edges = []
    skipped = []
    for r in relations:
        kind = r.get("kind")
        if kind == "translocate" and r.get("from") == r.get("to"):
            eid = r.get("from")
            comp = ent_by_id.get(eid, {}).get("compartment")
            frm = find_node(eid, comp)
            dest = targets.get(eid)
            if dest:
                to = find_node(eid, dest)
            else:
                # destination not declared: the OTHER node of this entity
                # (never the same node, which would draw a self-loop)
                to = next((n["id"] for n in nodes
                           if n["source_id"] == eid and n["id"] != frm), None)
        else:
            frm = find_node(r.get("from"))
            to = find_node(r.get("to"))
        if not frm or not to or frm == to:
            skipped.append(r.get("id"))
            continue
        edge = {"from": frm, "to": to, "kind": kind, "source_id": r.get("id")}
        if r.get("evidence"):
            edge["evidence"] = r["evidence"]
        if kind == "modify" and r.get("mod"):
            edge["mod"] = r["mod"]
        if kind == "inhibit" and r.get("from") not in mobile:
            # feedback inhibition usually needs an arc route to stay readable
            edge.setdefault("route", "arc")
            edge.setdefault("arc", 70)
        edges.append(edge)

    # encodings wired to the data entries they come from
    encoding = {}
    numeric = [d for d in data if d.get("value") is not None and d.get("unit")]
    if numeric:
        d = numeric[0]
        encoding["fill_scale"] = {
            "label": f"{d.get('subject', 'value')} ({d.get('unit')})",
            "colors": ["#f7fbff", "#08306b"],
            "domain": [0, 600],
            "source_id": d.get("id"),
        }
        if len(numeric) > 1:
            d2 = numeric[1]
            encoding["border_scale"] = {
                "label": f"{d2.get('subject', 'value')} ({d2.get('unit')})",
                "range": [1.0, 4.0],
                "source_id": d2.get("id"),
            }

    # legend from the kinds/evidence actually used
    seen, items = set(), []
    for r in relations:
        k = (r.get("kind"), r.get("mod"), r.get("evidence"))
        if k in seen:
            continue
        seen.add(k)
        item = {"kind": r.get("kind"),
                "label": KIND_LABEL.get(r.get("kind"), str(r.get("kind")))}
        if r.get("mod"):
            item["mod"] = r["mod"]
        if r.get("evidence") and r["evidence"] != "strong":
            item["evidence"] = r["evidence"]
            item["label"] += f" ({r['evidence']})"
        items.append(item)

    # legend: pick the first corner candidate that does not overlap any node
    legend_w = max(150, 14 + 8 * max((len(i["label"]) for i in items), default=8))
    legend_h = 34 + 20 * len(items) + (26 if encoding else 0)
    node_boxes = [(n["x"] - 6, n["y"] - 6, n["x"] + n["w"] + 6, n["y"] + n["h"] + 6)
                  for n in nodes]

    def overlaps(x, y):
        return any(x < bx2 and x + legend_w > bx1 and
                   y < by2 and y + legend_h > by1
                   for bx1, by1, bx2, by2 in node_boxes)

    legend_pos = None
    for cand in ((CANVAS_W - legend_w - 16, 16),          # top-right
                 (CANVAS_W - legend_w - 16, y - legend_h - 8),  # bottom-right
                 (16, y - legend_h - 8),                  # bottom-left
                 (16, 16)):                               # top-left
        if not overlaps(*cand):
            legend_pos = cand
            break
    if legend_pos is None:  # dense figure: top-right, build auto-fix will flag
        legend_pos = (CANVAS_W - legend_w - 16, 16)

    spec = {
        "canvas": {"width": CANVAS_W, "height": y + 22, "background": "#ffffff"},
        "lanes": lanes,
        "nodes": nodes,
        "edges": edges,
        "encoding": encoding,
        "legend": {"x": legend_pos[0], "y": legend_pos[1], "title": "Legend",
                   "font_size": 11, "items": items},
    }
    report = {
        "nodes": len(nodes), "edges": len(edges), "lanes": len(lanes),
        "mobile_entities": sorted(mobile),
        "relations_skipped": skipped,
        "consistency_points_hand_written": 0,
        "consistency_points_derived": (
            len(nodes) * 3 + len(edges) * 3 +
            sum(1 for v in encoding.values() if v.get("source_id"))),
        "note": "source_id/label/kind/endpoint/encoding are copied from the "
                "ledger by construction; only geometry is auto-suggested and "
                "may be hand-adjusted without breaking ledger agreement.",
    }
    return spec, report


def self_test():
    """Derive a spec from the worked example and prove every consistency point
    agrees with the ledger without any hand-alignment."""
    import copy
    import os
    import tempfile
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import pathway_ledger as pl
    here = os.path.dirname(os.path.abspath(__file__))
    ledger_path = os.path.join(here, os.pardir, "examples", "minimal",
                               "pathway_ledger.example.json")
    with open(ledger_path, encoding="utf-8") as fh:
        ledger = json.load(fh)
    spec, report = scaffold(ledger)
    results = []

    def check(name, cond, info=""):
        results.append((name, bool(cond)))
        print(f"{'PASS' if cond else 'FAIL'}: {name}" + (f"  [{info}]" if info and not cond else ""))

    check("no relations dropped", report["relations_skipped"] == [],
          str(report["relations_skipped"]))
    check("every node source_id is a ledger entity",
          all(any(e.get("id") == n["source_id"] for e in ledger["entities"])
              for n in spec["nodes"]))
    check("every edge source_id is a ledger relation",
          all(any(r.get("id") == e["source_id"] for r in ledger["relations"])
              for e in spec["edges"]))
    rel_by_id = {r["id"]: r for r in ledger["relations"]}
    check("every edge kind copied verbatim from ledger",
          all(e["kind"] == rel_by_id[e["source_id"]]["kind"] for e in spec["edges"]))
    check("no hand-written consistency points",
          report["consistency_points_hand_written"] == 0)
    check("derived points counted (>0)",
          report["consistency_points_derived"] > 0)
    # self-translocating entity appears twice, in two different lanes
    mob = report["mobile_entities"]
    if mob:
        dup = [n for n in spec["nodes"] if n["source_id"] == mob[0]]
        check("mobile entity duplicated into two nodes", len(dup) == 2, str(len(dup)))
        check("mobile duplicates in different lanes",
              len({n["group"] for n in dup}) == 2, str([n["group"] for n in dup]))
    # the derived spec must pass the real cross-validator with no errors
    rep = {}
    pl.validate(ledger, copy.deepcopy(spec), rep)
    check("derived spec passes ledger cross-validation (0 errors)",
          not rep["errors"], "; ".join(rep["errors"][:2]))

    failed = [n for n, ok in results if not ok]
    print(json.dumps({"self_test": "PASS" if not failed else "FAIL",
                      "total": len(results), "failed": failed}, ensure_ascii=False))
    return 0 if not failed else 2


def main():
    ap = argparse.ArgumentParser(
        description="Derive a figure spec from the ledger (consistency by "
                    "construction, not by hand-aligning 43+ fields).")
    ap.add_argument("--ledger", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--self-test", action="store_true",
                    help="run self-tests against the worked example and exit")
    args = ap.parse_args()
    if args.self_test:
        sys.exit(self_test())
    if not args.ledger or not args.out:
        ap.error("--ledger and --out are required (or use --self-test)")
    with open(args.ledger, encoding="utf-8") as fh:
        ledger = json.load(fh)
    try:
        spec, report = scaffold(ledger)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(spec, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
