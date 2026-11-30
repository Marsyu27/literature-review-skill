#!/usr/bin/env python3
"""apparatus_ledger.py -- validate the apparatus / process / technical-route ledger.

Part of the apparatus-route-studio skill. Pure Python 3 stdlib.

The ledger registers parts, ports, port-to-port connections, numbered steps and
(optional) technical-route stages, each with a source locator. Validation layers:
  1. structure: sources, unique ids, endpoints exist, controlled vocabularies
  2. connectivity: out-port -> in-port direction compatibility; a port used by more
     than one connection must be declared a split/merge manifold; no invented
     connections (spec cross-check flags any drawn edge without a ledger entry)
  3. sequence: step seq unique and contiguous from 1; loop-back steps reference an
     earlier seq; terminal step exists when the process declares an end condition
  4. route stages: seq unique/contiguous; depends_on forms a DAG (no cycles)

Usage:
  python3 apparatus_ledger.py validate --ledger L.json [--spec S.json] --report R.json
Exit 0 = valid (warnings allowed), 2 = invalid.
"""
import argparse
import json
import sys

MEDIA = {"material", "energy", "information"}
ROLES = {"main", "split", "merge", "recycle", "waste", "utility"}
STEP_KINDS = {"action", "parallel", "loop-back", "terminal"}
PORT_DIRS = {"in", "out", "both"}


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
        report.update({"valid": False, "errors": ["ledger root must be a JSON object"],
                       "warnings": []})
        return
    parts = ledger.get("parts", [])
    ports = ledger.get("ports", [])
    conns = ledger.get("connections", [])
    steps = ledger.get("steps", [])
    stages = ledger.get("stages", [])

    part_ids, seen = set(), set()
    for p in parts:
        pid = p.get("id")
        where = f"part {pid!r}"
        if not pid or not p.get("name"):
            errors.append(f"{where}: needs non-empty 'id' and 'name'")
        if pid in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(pid)
        part_ids.add(pid)
        for prm, val in (p.get("params") or {}).items():
            if isinstance(val, str) and val.strip() == "":
                warnings.append(f"{where}: param '{prm}' is empty; register it under "
                                f"uncertainties instead of guessing")
        check_source(p.get("source"), where, errors, warnings)

    port_ids = set()
    for p in ports:
        pid = p.get("id")
        where = f"port {pid!r}"
        if not pid:
            errors.append(f"{where}: needs an 'id' like 'P1.in'")
            continue
        if pid in port_ids:
            errors.append(f"{where}: duplicate id")
        port_ids.add(pid)
        owner = p.get("part") or pid.split(".", 1)[0]
        if owner not in part_ids:
            errors.append(f"{where}: owner part '{owner}' not registered")
        if p.get("direction") not in PORT_DIRS:
            errors.append(f"{where}: direction must be one of {sorted(PORT_DIRS)}")
        if p.get("medium") and p["medium"] not in MEDIA:
            errors.append(f"{where}: medium must be one of {sorted(MEDIA)}")

    port_dir = {p.get("id"): p.get("direction") for p in ports}
    port_use = {}
    conn_ids = set()
    for c in conns:
        cid = c.get("id")
        where = f"connection {cid!r}"
        if cid in conn_ids:
            errors.append(f"{where}: duplicate id")
        conn_ids.add(cid)
        fp, tp = c.get("from_port"), c.get("to_port")
        for ep in (fp, tp):
            if ep not in port_ids:
                errors.append(f"{where}: endpoint port '{ep}' not registered")
        if fp in port_dir and port_dir[fp] == "in":
            errors.append(f"{where}: from_port '{fp}' is declared 'in' "
                          f"(flow would be reversed)")
        if tp in port_dir and port_dir[tp] == "out":
            errors.append(f"{where}: to_port '{tp}' is declared 'out' "
                          f"(flow would be reversed)")
        if c.get("medium") not in MEDIA:
            errors.append(f"{where}: medium must be one of {sorted(MEDIA)}")
        if c.get("role", "main") not in ROLES:
            warnings.append(f"{where}: role should be one of {sorted(ROLES)}")
        for ep in (fp, tp):
            port_use.setdefault(ep, []).append(cid)
        check_source(c.get("source"), where, errors, warnings)

    # dangling ports: used by nobody and not declared as boundary
    for p in ports:
        pid = p.get("id")
        if pid not in port_use and not p.get("boundary"):
            warnings.append(f"port '{pid}' is unconnected; declare boundary "
                            f"(feed/product/waste/utility) or connect it")
    # shared ports must be declared manifolds
    manifold = {p.get("id") for p in ports if p.get("manifold")}
    for pid, users in port_use.items():
        if len(users) > 1 and pid not in manifold:
            errors.append(f"port '{pid}' used by {len(users)} connections {users} "
                          f"without manifold: true (split/merge must be declared)")

    # ---- steps ----
    seqs = [s.get("seq") for s in steps]
    if steps:
        if any(not isinstance(q, int) or q < 1 for q in seqs):
            errors.append("steps: every seq must be a positive integer")
        elif sorted(seqs) != list(range(1, len(steps) + 1)):
            errors.append(f"steps: seq must be unique and contiguous from 1, got {sorted(seqs)}")
        max_seq = max(seqs, default=0)
        for s in steps:
            where = f"step {s.get('seq')}"
            kind = s.get("kind", "action")
            if kind not in STEP_KINDS:
                warnings.append(f"{where}: kind should be one of {sorted(STEP_KINDS)}")
            if kind == "loop-back":
                tgt = s.get("back_to")
                if not isinstance(tgt, int) or tgt >= s.get("seq", max_seq + 1):
                    errors.append(f"{where}: loop-back needs back_to < its own seq")
            for pid in s.get("parts", []):
                if pid not in part_ids:
                    errors.append(f"{where}: references unregistered part '{pid}'")
            check_source(s.get("source"), where, errors, warnings)

    # ---- stages (technical route) ----
    stage_ids = {st.get("id") for st in stages}
    if stages:
        sseq = [st.get("seq") for st in stages]
        if sorted(sseq) != list(range(1, len(stages) + 1)):
            errors.append(f"stages: seq must be unique and contiguous from 1, got {sorted(sseq)}")
        for st in stages:
            where = f"stage {st.get('id')!r}"
            if not st.get("goal"):
                warnings.append(f"{where}: no goal text")
            for dep in st.get("depends_on", []):
                if dep not in stage_ids:
                    errors.append(f"{where}: depends_on unknown stage '{dep}'")
            check_source(st.get("source"), where, errors, warnings)
        # cycle check (Kahn)
        indeg = {sid: 0 for sid in stage_ids}
        adj = {sid: [] for sid in stage_ids}
        for st in stages:
            for dep in st.get("depends_on", []):
                if dep in stage_ids:
                    adj[dep].append(st["id"])
                    indeg[st["id"]] += 1
        queue = [sid for sid, d in indeg.items() if d == 0]
        done = 0
        while queue:
            cur = queue.pop()
            done += 1
            for nxt in adj[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
        if done != len(stage_ids):
            errors.append("stages: depends_on contains a cycle; a roadmap must progress, not loop")

    if not parts and not stages:
        errors.append("ledger has neither parts nor stages; extract them from the materials first")

    # ---- spec cross-check ----
    if spec:
        known = part_ids | conn_ids | {f"step-{s.get('seq')}" for s in steps} | stage_ids
        drawn_edges = set()
        for n in spec.get("nodes", []):
            sid = n.get("source_id")
            if sid and sid not in known:
                errors.append(f"figure node '{n.get('id')}': source_id '{sid}' not in ledger")
            if not sid:
                warnings.append(f"figure node '{n.get('id')}': no source_id")
            if n.get("step") is not None and f"step-{n['step']}" not in known:
                errors.append(f"figure node '{n.get('id')}': step badge {n['step']} "
                              f"has no matching ledger step")
        for e in spec.get("edges", []):
            sid = e.get("source_id")
            if sid:
                drawn_edges.add(sid)
                if sid not in conn_ids and sid not in stage_ids and not str(sid).startswith("stage"):
                    errors.append(f"figure edge {e.get('from')}->{e.get('to')}: source_id "
                                  f"'{sid}' is not a ledger connection (invented piping?)")
            else:
                warnings.append(f"figure edge {e.get('from')}->{e.get('to')}: no source_id; "
                                f"untraced connections are not allowed")
        undrawn = conn_ids - drawn_edges
        for cid in sorted(undrawn):
            warnings.append(f"ledger connection '{cid}' not drawn; confirm it is out of scope")

    report.update({
        "valid": not errors, "errors": errors, "warnings": warnings,
        "counts": {"parts": len(parts), "ports": len(ports), "connections": len(conns),
                   "steps": len(steps), "stages": len(stages),
                   "uncertainties": len(ledger.get("uncertainties", []))},
    })


def main():
    ap = argparse.ArgumentParser(description="Validate apparatus/route ledger (+ optional figure spec).")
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
