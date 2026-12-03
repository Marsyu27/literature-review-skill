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
import re
import sys

MEDIA = {"material", "energy", "information"}
ROLES = {"main", "split", "merge", "recycle", "waste", "utility"}
STEP_KINDS = {"action", "parallel", "loop-back", "terminal"}
PORT_DIRS = {"in", "out", "both"}

# Numeric tokens not glued to letters/digits (equipment names such as P101 are not
# values, while the visible tag "P-101" is). Every such token in a visible label or
# sublabel must be registered in data[], unless that element sets numeric_exempt.
NUM_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?(?![A-Za-z0-9])")


def norm_name(s):
    """Normalize a display name for matching: ignore whitespace and case."""
    return re.sub(r"\s+", "", str(s or "")).casefold()


def registered_numbers(data):
    nums = set()
    for d in data:
        for v in (str(d.get("value", "")), str(d.get("condition", ""))):
            nums.update(NUM_RE.findall(v))
    return nums


def check_visible_numbers(item, where, data_nums, errors):
    """Check node/edge text; numeric_exempt may be true or a justification string."""
    if item.get("numeric_exempt"):
        return
    for field in ("label", "sublabel"):
        text = item.get(field, "")
        for num in NUM_RE.findall(str(text)):
            if num not in data_nums:
                errors.append(f"{where}: number '{num}' in {field} '{text}' is not "
                              f"registered in ledger data[]; add a data entry or set "
                              f"numeric_exempt with justification")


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
    data = ledger.get("data", [])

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

    # ---- quantitative labels ----
    data_ids = set()
    for d in data:
        did = d.get("id")
        where = f"data {did!r}"
        if did in data_ids:
            errors.append(f"{where}: duplicate id")
        data_ids.add(did)
        if d.get("value") is None or not d.get("unit"):
            warnings.append(f"{where}: value/unit incomplete; numeric labels need both")
        if d.get("subject") and d["subject"] not in part_ids:
            warnings.append(f"{where}: subject '{d['subject']}' not in parts")
        check_source(d.get("source"), where, errors, warnings)

    if not parts and not stages:
        errors.append("ledger has neither parts nor stages; extract them from the materials first")

    # ---- semantic spec cross-check ----
    if spec:
        part_by_id = {p.get("id"): p for p in parts}
        port_by_id = {p.get("id"): p for p in ports}
        conn_by_id = {c.get("id"): c for c in conns}
        stage_by_id = {st.get("id"): st for st in stages}
        step_by_id = {}
        for s in steps:
            # "step-N" is the stable public reference; the optional ledger id is
            # accepted too, but neither form is resolved by prefix matching.
            keys = [f"step-{s.get('seq')}"]
            if s.get("id"):
                keys.append(s["id"])
            for key in keys:
                if key in step_by_id and step_by_id[key] is not s:
                    errors.append(f"step source_id '{key}' is ambiguous")
                step_by_id[key] = s
        step_ids = set(step_by_id)
        known = part_ids | conn_ids | step_ids | stage_ids | data_ids
        data_nums = registered_numbers(data)
        global_aliases = ledger.get("aliases", {}) or {}

        def resolve_entity(sid):
            if sid in part_by_id:
                return part_by_id[sid], "part"
            if sid in step_by_id:
                return step_by_id[sid], "step"
            if sid in stage_by_id:
                return stage_by_id[sid], "stage"
            return None, None

        def entity_name(entity, entity_kind):
            if entity_kind == "part":
                return entity.get("name", "")
            if entity_kind == "step":
                return entity.get("name") or entity.get("action", "")
            return entity.get("name") or entity.get("goal", "")

        def entity_alias_keys(sid, entity, entity_kind):
            keys = [sid]
            if entity.get("id"):
                keys.append(entity["id"])
            if entity_kind == "step":
                keys.append(f"step-{entity.get('seq')}")
            return list(dict.fromkeys(keys))

        node_by_id = {}
        for n in spec.get("nodes", []):
            nid = n.get("id")
            if nid in node_by_id:
                errors.append(f"figure node '{nid}': duplicate id")
            node_by_id[nid] = n

        for n in spec.get("nodes", []):
            nid = n.get("id")
            where = f"figure node '{nid}'"
            sid = n.get("source_id")
            entity, entity_kind = (None, None)
            if not sid:
                warnings.append(f"{where}: no source_id; register its basis in the ledger")
            elif sid not in known:
                errors.append(f"{where}: source_id '{sid}' not in ledger")
            else:
                entity, entity_kind = resolve_entity(sid)
                if entity is None:
                    errors.append(f"{where}: source_id '{sid}' must reference a part, step "
                                  f"or stage, not a connection or data entry")
                else:
                    # Labels may use the registered name or either alias mechanism.
                    keys = entity_alias_keys(sid, entity, entity_kind)
                    allowed = {entity_name(entity, entity_kind)}
                    allowed.update(entity.get("aliases", []) or [])
                    for key in keys:
                        allowed.update(global_aliases.get(key, []) or [])
                    allowed.discard("")
                    label = n.get("label", "")
                    if label and norm_name(label) not in {norm_name(a) for a in allowed}:
                        errors.append(f"{where}: label '{label}' does not match the "
                                      f"name/aliases of {entity_kind} '{sid}' "
                                      f"(allowed: {sorted(allowed)})")
                    if entity_kind == "step" and n.get("kind") is not None:
                        expected_kind = entity.get("kind", "action")
                        if n["kind"] != expected_kind:
                            errors.append(f"{where}: kind '{n['kind']}' contradicts ledger "
                                          f"step '{sid}' kind '{expected_kind}'")

            badge = n.get("step")
            if badge is not None:
                badge_step = step_by_id.get(f"step-{badge}")
                if badge_step is None:
                    errors.append(f"{where}: step badge {badge} has no matching ledger step")
                else:
                    expected_kind = badge_step.get("kind", "action")
                    if n.get("kind") is not None and n["kind"] != expected_kind:
                        errors.append(f"{where}: kind '{n['kind']}' contradicts step {badge} "
                                      f"kind '{expected_kind}'")
                    if entity_kind == "step" and entity is not badge_step:
                        errors.append(f"{where}: source_id '{sid}' and step badge {badge} "
                                      f"reference different ledger steps")
                    if (entity_kind == "part" and badge_step.get("parts")
                            and sid not in badge_step["parts"]):
                        errors.append(f"{where}: part '{sid}' is not registered for step "
                                      f"{badge} (parts: {badge_step['parts']})")
            check_visible_numbers(n, where, data_nums, errors)

        def expected_part_for_port(port_id):
            p = port_by_id.get(port_id)
            if p:
                return p.get("part") or str(port_id).split(".", 1)[0]
            return None

        def spec_declares_port(node, port_id):
            local = str(port_id).split(".", 1)[-1]
            return any(p.get("id") in (port_id, local) for p in node.get("ports", []))

        def node_stage(node):
            if not node:
                return None
            if node.get("source_id") in stage_ids:
                return node["source_id"]
            if node.get("group") in stage_ids:
                return node["group"]
            return None

        drawn_edges = set()
        for e in spec.get("edges", []):
            efrom, eto = e.get("from"), e.get("to")
            where = f"figure edge {efrom}->{eto}"
            nf, nt = node_by_id.get(efrom), node_by_id.get(eto)
            if nf is None:
                errors.append(f"{where}: from endpoint node missing in spec")
            if nt is None:
                errors.append(f"{where}: to endpoint node missing in spec")
            check_visible_numbers(e, where, data_nums, errors)

            sid = e.get("source_id")
            if not sid:
                warnings.append(f"{where}: no source_id; register its basis in the ledger")
                continue
            if sid in conn_ids:
                drawn_edges.add(sid)
            if sid not in known:
                errors.append(f"{where}: source_id '{sid}' not in ledger")
                continue

            if sid in conn_by_id:
                c = conn_by_id[sid]
                for field in ("from_port", "to_port"):
                    if field in e and e[field] != c.get(field):
                        errors.append(f"{where}: {field} '{e[field]}' contradicts ledger "
                                      f"connection '{sid}' value '{c.get(field)}'")
                    if field in e:
                        node = nf if field == "from_port" else nt
                        if node is not None and not spec_declares_port(node, e[field]):
                            errors.append(f"{where}: {field} '{e[field]}' is not declared on "
                                          f"spec node '{node.get('id')}'")
                for field in ("medium", "role"):
                    if field in e:
                        expected = c.get(field, "main") if field == "role" else c.get(field)
                        if e[field] != expected:
                            errors.append(f"{where}: {field} '{e[field]}' contradicts ledger "
                                          f"connection '{sid}' {field} '{expected}'")
                if "kind" in e and "kind" in c and e["kind"] != c["kind"]:
                    errors.append(f"{where}: kind '{e['kind']}' contradicts ledger connection "
                                  f"'{sid}' kind '{c['kind']}'")

                # Node ids are drawing-local; compare the actual ledger parts through
                # each node's source_id, not merely the strings in edge from/to.
                expected_endpoints = (expected_part_for_port(c.get("from_port")),
                                      expected_part_for_port(c.get("to_port")))
                for node, expected, endpoint in ((nf, expected_endpoints[0], "from"),
                                                 (nt, expected_endpoints[1], "to")):
                    if node is None or expected is None:
                        continue
                    actual = node.get("source_id")
                    if actual and actual != expected:
                        errors.append(f"{where}: {endpoint} entity '{actual}' does not match "
                                      f"ledger connection '{sid}' {endpoint} part '{expected}'")
                    elif not actual:
                        warnings.append(f"{where}: {endpoint} entity cannot be verified "
                                        f"(node source_id missing)")

            elif sid in step_by_id:
                s = step_by_id[sid]
                expected_kind = s.get("kind", "action")
                if "kind" in e and e["kind"] != expected_kind:
                    errors.append(f"{where}: kind '{e['kind']}' contradicts ledger step "
                                  f"'{sid}' kind '{expected_kind}'")
                if "step" in e and e["step"] != s.get("seq"):
                    errors.append(f"{where}: step '{e['step']}' contradicts ledger step "
                                  f"'{sid}' seq '{s.get('seq')}'")
                for field in ("medium", "role", "from_port", "to_port"):
                    if field in e and field in s and e[field] != s[field]:
                        errors.append(f"{where}: {field} '{e[field]}' contradicts ledger step "
                                      f"'{sid}' value '{s[field]}'")
                for node, field in ((nf, "from"), (nt, "to")):
                    if node is not None and field in s:
                        actual = node.get("source_id")
                        if actual and actual != s[field]:
                            errors.append(f"{where}: {field} entity '{actual}' does not match "
                                          f"ledger step '{sid}' value '{s[field]}'")

            elif sid in stage_by_id:
                st = stage_by_id[sid]
                if "kind" in e and "kind" in st and e["kind"] != st["kind"]:
                    errors.append(f"{where}: kind '{e['kind']}' contradicts ledger stage "
                                  f"'{sid}' kind '{st['kind']}'")
                # A stage-sourced arrow is a declared dependency into that stage.
                # Verify it when nodes identify their stages by source_id or group.
                from_stage, to_stage = node_stage(nf), node_stage(nt)
                if to_stage and to_stage != sid:
                    errors.append(f"{where}: target stage '{to_stage}' does not match "
                                  f"source_id stage '{sid}'")
                if from_stage and to_stage:
                    if from_stage not in (st.get("depends_on", []) or []):
                        errors.append(f"{where}: stage dependency '{from_stage}' -> '{sid}' "
                                      f"is not declared in stage depends_on")
                elif from_stage or to_stage:
                    warnings.append(f"{where}: stage dependency endpoints cannot be fully "
                                    f"verified; add stage source_id/group provenance")
            else:
                errors.append(f"{where}: source_id '{sid}' must reference a connection, step "
                              f"or stage, not a part or data entry")

        undrawn = conn_ids - drawn_edges
        for cid in sorted(undrawn):
            warnings.append(f"ledger connection '{cid}' not drawn; confirm it is out of scope")

    report.update({
        "valid": not errors, "errors": errors, "warnings": warnings,
        "counts": {"parts": len(parts), "ports": len(ports), "connections": len(conns),
                   "steps": len(steps), "stages": len(stages), "data": len(data),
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
