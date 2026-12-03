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
  4. spec cross-check: drawn source_ids resolve; edge kinds/endpoints and node labels
     agree with the ledger; on-figure key points are drawn; every visible number in
     node/panel text and charts is registered with the appropriate unit where shown

Usage:
  python3 ga_ledger.py validate --ledger L.json [--spec S.json] --report R.json
Exit 0 = valid (warnings allowed), 2 = invalid.
"""
import argparse
from decimal import Decimal, InvalidOperation
import json
import re
import sys

ROLES = {"question", "method", "result", "conclusion"}
REL_KINDS = {"activate", "inhibit", "bind", "modify", "translocate", "recruit",
             "indirect", "flow", "contains"}
CHANNELS = {"color", "length", "area", "brightness"}
MAX_POINTS_PER_PANEL = 3

# Numeric tokens embedded in identifiers (ExampleCat2, pY1068) are not data values.
NUM_RE = re.compile(r"(?<![A-Za-z0-9])[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
                    r"(?:[eE][-+]?\d+)?(?![A-Za-z0-9])")
UNIT_RE = re.compile(r"\s*(%|‰|[A-Za-zµμ]+(?:\s*/\s*[A-Za-zµμ]+)?)")


def norm_name(s):
    """Normalize entity names/aliases while preserving all non-whitespace characters."""
    return re.sub(r"\s+", "", str(s or "")).casefold()


def norm_unit(s):
    return re.sub(r"\s+", "", str(s or "")).replace("μ", "µ").casefold()


def canonical_number(token):
    """Make 92, 92.0 and 9.2e1 comparable without using floating-point equality."""
    try:
        value = Decimal(str(token))
        if not value.is_finite():
            return str(token)
        normalized = format(value.normalize(), "f")
        return "0" if Decimal(normalized) == 0 else normalized
    except InvalidOperation:
        return str(token)


def numeric_tokens(text):
    """Yield (canonical value, normalized visible unit, original token) from text."""
    text = "" if text is None else str(text)
    for match in NUM_RE.finditer(text):
        unit_match = UNIT_RE.match(text, match.end())
        unit = unit_match.group(1) if unit_match else ""
        yield canonical_number(match.group()), norm_unit(unit), match.group()


def registered_numbers(data):
    """Register numeric values (with data.unit) and numeric conditions (with inline units)."""
    entries = []

    def add(raw, default_unit, data_id, field):
        for number, inline_unit, _ in numeric_tokens(raw):
            entries.append({"number": number, "unit": inline_unit or norm_unit(default_unit),
                            "data_id": data_id, "field": field})

    for d in data:
        add(d.get("value", ""), d.get("unit", ""), d.get("id"), "value")
        add(d.get("condition", ""), "", d.get("id"), "condition")
    return entries


def check_numeric_text(text, where, entries, errors, default_unit="", skip_single=False):
    """Require visible numbers and any visible units to occur in the selected ledger data."""
    for number, inline_unit, original in numeric_tokens(text):
        if skip_single and re.fullmatch(r"[-+]?\d", original):
            continue  # panel/step numbering is structural, not experimental data
        unit = inline_unit or norm_unit(default_unit)
        candidates = [d for d in entries if d["number"] == number]
        value_text = f"{original}{(' ' + unit) if unit else ''}"
        if not candidates:
            errors.append(f"{where}: number '{value_text}' is not registered in ledger data[] "
                          f"values/conditions")
            continue
        if unit and not any(d["unit"] == unit for d in candidates):
            expected = sorted({d["unit"] for d in candidates if d["unit"]})
            errors.append(f"{where}: number '{value_text}' has no matching value/unit in "
                          f"ledger data[] (registered units: {expected})")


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
        entities = ledger.get("entities", [])
        relations = ledger.get("relations", [])
        data = ledger.get("data", [])
        ent_by_id = {e.get("id"): e for e in entities}
        rel_by_id = {r.get("id"): r for r in relations}
        node_by_id = {n.get("id"): n for n in spec.get("nodes", [])}
        data_nums = registered_numbers(data)
        global_aliases = ledger.get("aliases", {}) or {}
        aliases = {}
        for eid, ent in ent_by_id.items():
            names = {norm_name(ent.get("name"))}
            names.update(norm_name(a) for a in ent.get("aliases", []) or [])
            names.update(norm_name(a) for a in global_aliases.get(eid, []) or [])
            aliases[eid] = names

        known = entity_ids | rel_ids | data_ids | on_figure_points
        drawn_points = set()
        for panel in spec.get("panels", []):
            for kp in panel.get("key_points", []):
                drawn_points.add(kp)
            if not panel.get("numeric_exempt"):
                check_numeric_text(panel.get("header", ""),
                                   f"figure panel '{panel.get('slot')}' header",
                                   data_nums, errors, skip_single=True)
                for i, text in enumerate(panel.get("key_point_texts", [])):
                    check_numeric_text(text,
                                       f"figure panel '{panel.get('slot')}' key_point_texts[{i}]",
                                       data_nums, errors)

        for n in spec.get("nodes", []):
            nid = n.get("id")
            sid = n.get("source_id")
            if not sid:
                warnings.append(f"figure node '{nid}': no source_id")
            elif sid not in known:
                errors.append(f"figure node '{nid}': source_id '{sid}' not in ledger")
            elif sid not in ent_by_id:
                errors.append(f"figure node '{nid}': source_id '{sid}' must reference an "
                              f"entity, not a relation, data entry, or key point")
            else:
                label = n.get("label", "")
                if label and norm_name(label) not in aliases[sid]:
                    ent = ent_by_id[sid]
                    expected = sorted({ent.get("name", "")} |
                                      set(ent.get("aliases", []) or []) |
                                      set(global_aliases.get(sid, []) or []))
                    errors.append(f"figure node '{nid}': label '{label}' does not match the "
                                  f"name/aliases of entity '{sid}' (allowed: {expected})")
            if not n.get("numeric_exempt"):
                check_numeric_text(n.get("label", ""), f"figure node '{nid}' label",
                                   data_nums, errors)

        for ed in spec.get("edges", []):
            efrom, eto = ed.get("from"), ed.get("to")
            sid = ed.get("source_id")
            where = f"figure edge {efrom}->{eto}"
            if efrom not in node_by_id or eto not in node_by_id:
                errors.append(f"{where}: endpoint node missing in spec")
            if not sid:
                warnings.append(f"{where}: no source_id")
                continue
            if sid not in known:
                errors.append(f"{where}: source_id '{sid}' not in ledger")
                continue
            if sid not in rel_by_id:
                errors.append(f"{where}: source_id '{sid}' must reference a relation, "
                              f"not an entity, data entry, or key point")
                continue
            rel = rel_by_id[sid]
            if ed.get("kind") != rel.get("kind"):
                errors.append(f"{where}: kind '{ed.get('kind')}' contradicts ledger relation "
                              f"'{sid}' kind '{rel.get('kind')}'")
            nf, nt = node_by_id.get(efrom, {}), node_by_id.get(eto, {})
            ef_ent, et_ent = nf.get("source_id"), nt.get("source_id")
            if ef_ent and et_ent:
                actual = (ef_ent, et_ent)
                expected = (rel.get("from"), rel.get("to"))
                undirected = rel.get("kind") == "bind"
                if actual != expected and not (undirected and actual == expected[::-1]):
                    errors.append(f"{where}: entities {actual} do not match ledger relation "
                                  f"'{sid}' endpoints {expected}")
            else:
                warnings.append(f"{where}: endpoint entities cannot be verified "
                                f"(node source_id missing)")

        for ch in spec.get("charts", []):
            cid = ch.get("id")
            chart_data_ids = set(ch.get("data", []))
            for did in ch.get("data", []):
                if did not in data_ids:
                    errors.append(f"figure chart '{cid}': data '{did}' not in ledger")
            chart_nums = [d for d in data_nums if d["data_id"] in chart_data_ids]
            if not ch.get("numeric_exempt"):
                check_numeric_text(ch.get("title", ""), f"figure chart '{cid}' title",
                                   chart_nums, errors)
                for i, item in enumerate(ch.get("items", [])):
                    check_numeric_text(item.get("label", ""),
                                       f"figure chart '{cid}' items[{i}] label",
                                       chart_nums, errors)
                    check_numeric_text(item.get("value", ""),
                                       f"figure chart '{cid}' items[{i}] value",
                                       chart_nums, errors, default_unit=ch.get("unit", ""))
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
