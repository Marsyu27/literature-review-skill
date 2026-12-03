#!/usr/bin/env python3
"""deck_edit.py -- deterministic, fail-closed slide-ledger editing and diffing.

Part of the academic-deck-studio skill. Pure Python 3 stdlib.

Supported apply ops are move / drop / merge / rewrite. Unknown operations and
unknown per-operation fields are rejected with unsupported_operation and exit 2;
they are never skipped. Rewrite and merge records name the edited stable slide
IDs explicitly. Every surviving, undeclared slide is checked with a canonical
SHA-256 over *all* slide fields except ``seq`` (array order is represented by
seq). Thus figures, geometry, source.file/page/quote, data_claims, role, notes,
and future fields are all covered. Seq/order changes are checked separately and
are accepted only for declared structural operations. A second hash includes
seq as well, so reports expose both forms.

Strict numeric and glossary checks are retained. If base and edited PPTX files
are supplied, undeclared slides also get an exact slide-XML comparison and a
stable comparison of relationship targets, including media content hashes. If
either PPTX is absent, the report explicitly marks this deeper check unavailable.

Usage:
  python3 deck_edit.py apply --edits edit_ops.json --assets assets/ \
      --skill-dir /skills/weekly-skill [--report edit_report.json] \
      [--base-pptx base.pptx --edited-pptx edited.pptx]
  python3 deck_edit.py diff --a ppt_ledger.v1.json --b ppt_ledger.v2.json \
      [--edited-slides id:s2 ...] [--report diff.json]
"""
import argparse
from collections import Counter
import copy
import hashlib
import json
import os
import posixpath
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

from numeric_validation import (claim_registry, extract_numbers,
                                visible_text_items)

OPS = {"move", "drop", "merge", "rewrite"}
REWRITE_FIELDS = ("title", "bullets", "takeaway", "notes", "figures", "data_claims")


class EditError(Exception):
    """An operation/configuration error that must terminate with exit status 2."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False, indent=2, allow_nan=False)


def _canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def canonical_slide_hash(slide):
    """Hash every slide field except seq, whose changes are checked as order."""
    return hashlib.sha256(_canonical_bytes(
        {key: value for key, value in slide.items() if key != "seq"})).hexdigest()


def full_slide_hash(slide):
    """Hash the complete slide JSON, including seq."""
    return hashlib.sha256(_canonical_bytes(slide)).hexdigest()


def slide_identity(slide, index, fallback="index"):
    value = slide.get("id", slide.get("slide_id"))
    if value not in (None, ""):
        return f"id:{value}"
    if fallback == "seq" and slide.get("seq") not in (None, ""):
        return f"seq:{slide['seq']}"
    return f"index:{index}"


def identity_order(ledger, fallback="index"):
    """Stable IDs in slide order; duplicate IDs remain visible, never merged."""
    result = []
    seen = set()
    for index, slide in enumerate(ledger.get("slides", [])):
        base = slide_identity(slide, index, fallback)
        key = base
        if key in seen:
            key = f"{base}@index:{index}"
        seen.add(key)
        result.append(key)
    return result


def _slide_map(ledger, identities):
    return {key: (index, slide) for index, (key, slide) in enumerate(
        zip(identities, ledger.get("slides", [])))}


def _declared(values, known):
    if values is None:
        return None
    if isinstance(values, (str, int)):
        values = [values]
    result = set()
    for value in values:
        for item in str(value).split(","):
            item = item.strip()
            if not item:
                continue
            if item in known:
                result.add(item)
            elif f"id:{item}" in known:
                result.add(f"id:{item}")
            elif f"seq:{item}" in known:
                result.add(f"seq:{item}")
            else:
                result.add(item)
    return result


def _changed_fields(before, after, include_seq=True):
    keys = set(before) | set(after)
    if not include_seq:
        keys.discard("seq")
    return sorted(key for key in keys if before.get(key) != after.get(key))


def verify_edit_invariants(base, edited, edited_slide_ids, dropped_slide_ids=(),
                           base_identities=None, edited_identities=None,
                           allow_order_changes=False):
    """Fail on every mutation not covered by an explicit edited/dropped ID.

    Canonical hashes cover complete slide content (all fields except seq). Full
    hashes and seq comparisons make undeclared reordering an error as well.
    Optional identity lists let apply retain original seq-based identities after
    contiguous renumbering.
    """
    base_ids = list(base_identities) if base_identities is not None else identity_order(base, "seq")
    edited_ids = list(edited_identities) if edited_identities is not None else identity_order(edited, "seq")
    errors = []
    if len(base_ids) != len(base.get("slides", [])) or len(edited_ids) != len(edited.get("slides", [])):
        errors.append({"code": "unsupported_operation",
                       "message": "identity count does not match slide count"})
    for label, ids in (("base", base_ids), ("edited", edited_ids)):
        duplicates = sorted(key for key, count in Counter(ids).items() if count > 1)
        if duplicates:
            errors.append({"code": "unsupported_operation",
                           "message": f"{label} has duplicate stable slide IDs: {duplicates}"})
    a = _slide_map(base, base_ids)
    b = _slide_map(edited, edited_ids)
    known = set(a) | set(b)
    declared_edited = _declared(edited_slide_ids, known) or set()
    declared_dropped = _declared(dropped_slide_ids, known) or set()
    unknown = sorted((declared_edited | declared_dropped) - known)
    for key in unknown:
        errors.append({"code": "unsupported_operation", "slide_id": key,
                       "message": f"declaration references unknown slide {key}"})

    added = sorted(set(b) - set(a))
    missing = sorted(set(a) - set(b))
    for key in added:
        errors.append({"code": "unlisted_slide_addition", "slide_id": key,
                       "message": f"slide {key} was added by an unsupported operation"})
    for key in missing:
        if key not in declared_dropped:
            errors.append({"code": "unlisted_slide_modification", "slide_id": key,
                           "message": f"slide {key} was dropped without a declaration"})
    for key in sorted(declared_dropped & set(b)):
        errors.append({"code": "unlisted_slide_modification", "slide_id": key,
                       "message": f"declared dropped slide {key} remains in output"})

    unchanged = []
    for key in sorted(set(a) & set(b)):
        ia, before = a[key]
        ib, after = b[key]
        before_hash = canonical_slide_hash(before)
        after_hash = canonical_slide_hash(after)
        full_before = full_slide_hash(before)
        full_after = full_slide_hash(after)
        content_match = before_hash == after_hash
        full_match = full_before == full_after
        record = {"slide_id": key, "index_before": ia, "index_after": ib,
                  "canonical_sha256_before": before_hash,
                  "canonical_sha256_after": after_hash,
                  "canonical_sha256_match": content_match,
                  "full_sha256_before": full_before,
                  "full_sha256_after": full_after,
                  "full_sha256_match": full_match,
                  "seq_before": before.get("seq"), "seq_after": after.get("seq"),
                  "declared_edited": key in declared_edited}
        if key not in declared_edited:
            unchanged.append(record)
            if not content_match:
                errors.append({"code": "unlisted_slide_modification", "slide_id": key,
                               "changed_fields": _changed_fields(before, after, False),
                               "message": f"undeclared slide {key} content hash differs"})
            if before.get("seq") != after.get("seq") and not allow_order_changes:
                errors.append({"code": "unlisted_slide_order_mutation", "slide_id": key,
                               "message": f"undeclared slide {key} seq/order changed"})
    return {
        "valid": not errors,
        "hash_scope": "canonical_sha256: every slide field except seq; full_sha256: every field including seq",
        "order_policy": "declared structural operations may renumber seq; all other seq changes are errors",
        "edited_slide_ids": sorted(declared_edited),
        "dropped_slide_ids": sorted(declared_dropped),
        "unchanged_slides": unchanged,
        "slide_hashes_before": {key: canonical_slide_hash(slide) for key, (_i, slide) in a.items()},
        "slide_hashes_after": {key: canonical_slide_hash(slide) for key, (_i, slide) in b.items()},
        "errors": errors,
    }


def slide_numbers(s, include_claims=True):
    # Counters catch a lost occurrence even when the same value remains elsewhere.
    numbers = Counter()
    for _field, text, _source in visible_text_items(s):
        numbers.update(token["key"] for token in extract_numbers(str(text or "")))
    if include_claims:
        for claim in s.get("data_claims", []):
            numbers.update(token["key"] for token in extract_numbers(str(claim.get("text", ""))))
    return numbers


def slide_text(s):
    return " ".join(str(text or "") for _field, text, _source in visible_text_items(s))


def check_invariants(before_nums, before_text, after_slide, glossary, entry, errors, label):
    """Enforce numeric and glossary preservation for rewrite and merge."""
    after_nums = slide_numbers(after_slide)
    visible_after = slide_numbers(after_slide, include_claims=False)
    lost = sorted((before_nums - after_nums).elements())
    new = sorted((after_nums - before_nums).elements())
    entry.update({"numbers_lost": lost, "numbers_new": new,
                  "numbers_new_note": "new visible numbers require matching sourced data_claims"})
    if lost:
        errors.append(f"{label}: original numbers lost {lost}; restore them or use an explicit whole-slide drop")
    registry, registry_errors = claim_registry(after_slide, label)
    errors.extend(registry_errors)
    unregistered_new = sorted(n for n in new if n in visible_after and n not in registry)
    entry["numbers_new_unregistered"] = unregistered_new
    if unregistered_new:
        errors.append(f"{label}: newly unregistered numbers {unregistered_new}; add matching source-backed data_claims")
    for term in glossary:
        if term in before_text and term not in slide_text(after_slide):
            errors.append(f"{label}: glossary term '{term}' vanished; terminology must stay consistent")
            entry.setdefault("terms_lost", []).append(term)


def _reject_unknown_fields(op, allowed, kind):
    unknown = sorted(set(op) - set(allowed) - {"op", "reason", "editor"})
    if unknown:
        raise EditError("unsupported_operation",
                        f"{kind} has unsupported fields {unknown}; no fields were skipped")


def apply_ops_tracked(base, edits, errors):
    """Apply operations and retain original stable identities for verification."""
    if not isinstance(edits.get("ops", []), list):
        raise EditError("unsupported_operation", "edits.ops must be an array")
    original_slides = base.get("slides", [])
    try:
        slides = {s["seq"]: copy.deepcopy(s) for s in original_slides}
        order = [s["seq"] for s in sorted(original_slides, key=lambda x: x.get("seq", 0))]
    except (KeyError, TypeError) as exc:
        raise EditError("unsupported_operation", f"base slides need unique numeric seq values: {exc}")
    if len(slides) != len(original_slides):
        raise EditError("unsupported_operation", "base slide seq values must be unique")
    original_ids = {s["seq"]: slide_identity(s, index, "seq")
                    for index, s in enumerate(original_slides)}
    changes = []
    edited_ids, dropped_ids, moved_ids = set(), set(), set()
    glossary = [t for t in edits.get("glossary", []) if t]

    for op in edits.get("ops", []):
        if not isinstance(op, dict):
            raise EditError("unsupported_operation", "every edit op must be a JSON object")
        kind = op.get("op")
        if kind not in OPS:
            raise EditError("unsupported_operation",
                            f"unknown op {kind!r}; allowed operations are {sorted(OPS)}")
        entry = {"op": kind, "reason": op.get("reason", ""),
                 "editor": op.get("editor", "agent")}
        if kind == "move":
            _reject_unknown_fields(op, {"slide", "after"}, kind)
            tgt, after = op.get("slide"), op.get("after")
            if tgt not in slides or after not in slides or tgt == after:
                raise EditError("unsupported_operation",
                                f"move references unknown/same slide(s) {tgt}/{after}")
            order.remove(tgt)
            order.insert(order.index(after) + 1, tgt)
            moved_ids.add(original_ids[tgt])
            entry.update({"slide": tgt, "after": after,
                          "edited_slide_ids": [original_ids[tgt]]})
        elif kind == "drop":
            _reject_unknown_fields(op, {"slides"}, kind)
            targets = op.get("slides", [])
            if not targets or len(set(targets)) != len(targets):
                raise EditError("unsupported_operation", "drop needs a nonempty, duplicate-free slides array")
            entry_dropped = []
            for tgt in targets:
                if tgt not in slides:
                    raise EditError("unsupported_operation", f"drop references unknown slide {tgt}")
                entry_dropped.append({"seq": tgt, "slide_id": original_ids[tgt],
                                      "title": slides[tgt].get("title", "")})
                dropped_ids.add(original_ids[tgt])
                del slides[tgt]
                order.remove(tgt)
            entry["dropped"] = entry_dropped
            entry["dropped_slide_ids"] = [item["slide_id"] for item in entry_dropped]
        elif kind == "merge":
            _reject_unknown_fields(op, {"slides", "into_title"}, kind)
            group = op.get("slides", [])
            if len(group) < 2 or len(set(group)) != len(group) or any(g not in slides for g in group):
                raise EditError("unsupported_operation",
                                f"merge needs >=2 distinct existing slides, got {group}")
            keep = group[0]
            before_nums = sum((slide_numbers(slides[g]) for g in group), Counter())
            before_text = " ".join(slide_text(slides[g]) for g in group)
            merged = slides[keep]
            before = [slides[g].get("title", "") for g in group]
            for g in group[1:]:
                merged.setdefault("bullets", []).extend(copy.deepcopy(slides[g].get("bullets", [])))
                merged.setdefault("figures", []).extend(copy.deepcopy(slides[g].get("figures", [])))
                merged.setdefault("data_claims", []).extend(copy.deepcopy(slides[g].get("data_claims", [])))
                notes_a, notes_b = merged.get("notes", ""), slides[g].get("notes", "")
                merged["notes"] = (notes_a + "\n" + notes_b).strip()
                dropped_ids.add(original_ids[g])
                del slides[g]
                order.remove(g)
            if op.get("into_title"):
                merged["title"] = op["into_title"]
            edited_ids.add(original_ids[keep])
            entry.update({"merged": group, "before_titles": before,
                          "edited_slide_ids": [original_ids[keep]],
                          "dropped_slide_ids": [original_ids[g] for g in group[1:]]})
            check_invariants(before_nums, before_text, merged, glossary, entry,
                             errors, f"merge slides {group}")
        elif kind == "rewrite":
            _reject_unknown_fields(op, set(REWRITE_FIELDS) | {"slide"}, kind)
            tgt = op.get("slide")
            if tgt not in slides:
                raise EditError("unsupported_operation", f"rewrite references unknown slide {tgt}")
            before_nums = slide_numbers(slides[tgt])
            before_text = slide_text(slides[tgt])
            for field in REWRITE_FIELDS:
                if field in op:
                    slides[tgt][field] = copy.deepcopy(op[field])
            edited_ids.add(original_ids[tgt])
            entry.update({"slide": tgt, "edited_slide_ids": [original_ids[tgt]]})
            check_invariants(before_nums, before_text, slides[tgt], glossary, entry,
                             errors, f"rewrite slide {tgt}")
        changes.append(entry)

    new_slides = []
    edited_identities = []
    for i, seq in enumerate(order, start=1):
        slide = slides[seq]
        slide["seq"] = i
        new_slides.append(slide)
        edited_identities.append(original_ids[seq])
    out = copy.deepcopy(base)
    out["slides"] = new_slides
    if edits.get("version_note"):
        out.setdefault("version_history", []).append(edits["version_note"])
    tracking = {
        "base_identities": [original_ids[s["seq"]] for s in original_slides],
        "edited_identities": edited_identities,
        "edited_slide_ids": sorted(edited_ids),
        "dropped_slide_ids": sorted(dropped_ids),
        "moved_slide_ids": sorted(moved_ids),
        "allow_order_changes": any(op.get("op") in {"move", "drop", "merge"}
                                    for op in edits.get("ops", [])),
    }
    return out, changes, tracking


def apply_ops(base, edits, errors):
    """Compatibility wrapper returning just the edited ledger and op records."""
    out, changes, _tracking = apply_ops_tracked(base, edits, errors)
    return out, changes


def _sources(value):
    """Return every nested source object without losing array ordering."""
    found = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "source":
                found.append(child)
            else:
                found.extend(_sources(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_sources(child))
    return found


def diff_ledgers(a, b, edited_slide_ids=None, dropped_slide_ids=None, added_slide_ids=None):
    """Diff every field by stable id/slide_id, falling back to array index.

    Every change must be covered by edited/dropped/added declarations. Omitting
    declarations makes all observed changes unlisted and therefore fails closed.
    """
    ids_a, ids_b = identity_order(a), identity_order(b)
    ta, tb = _slide_map(a, ids_a), _slide_map(b, ids_b)
    added = [key for key in ids_b if key not in ta]
    dropped = [key for key in ids_a if key not in tb]
    changed = []
    unchanged = []
    for key in ids_a:
        if key not in tb:
            continue
        ia, x = ta[key]
        ib, y = tb[key]
        fields = _changed_fields(x, y)
        source_changed = _sources(x) != _sources(y)
        if source_changed and "sources" not in fields:
            fields.append("sources")
        moved = ia != ib
        if moved and "index" not in fields:
            fields.append("index")
        before_hash, after_hash = canonical_slide_hash(x), canonical_slide_hash(y)
        hash_record = {"slide_id": key,
                       "canonical_sha256_before": before_hash,
                       "canonical_sha256_after": after_hash,
                       "canonical_sha256_match": before_hash == after_hash,
                       "full_sha256_before": full_slide_hash(x),
                       "full_sha256_after": full_slide_hash(y)}
        if not fields:
            unchanged.append(hash_record)
            continue
        changed.append({
            "slide_id": key, "index_before": ia, "index_after": ib,
            "seq_before": x.get("seq"), "seq_after": y.get("seq"),
            "title_before": x.get("title", ""), "title_after": y.get("title", ""),
            "changed_fields": fields, "text_changed": slide_text(x) != slide_text(y),
            "notes_changed": x.get("notes") != y.get("notes"),
            "figures_changed": x.get("figures", []) != y.get("figures", []),
            "data_claims_changed": x.get("data_claims", []) != y.get("data_claims", []),
            "sources_changed": source_changed, "role_changed": x.get("role") != y.get("role"),
            "moved": moved, "bullets_before": len(x.get("bullets", [])),
            "bullets_after": len(y.get("bullets", [])), **hash_record,
        })

    known = set(ta) | set(tb)
    declared_edited = _declared(edited_slide_ids, known) or set()
    declared_dropped = _declared(dropped_slide_ids, known) or set()
    declared_added = _declared(added_slide_ids, known) or set()
    invariant_errors = []
    for label, ids in (("base", ids_a), ("edited", ids_b)):
        raw = [slide_identity(s, i) for i, s in enumerate(
            (a if label == "base" else b).get("slides", []))]
        duplicates = sorted(key for key, count in Counter(raw).items() if count > 1)
        for key in duplicates:
            invariant_errors.append({"code": "unsupported_operation",
                                     "message": f"{label} has duplicate stable slide ID {key}"})
    for key in sorted((declared_edited | declared_dropped | declared_added) - known):
        invariant_errors.append({"code": "unsupported_operation", "slide_id": key,
                                 "message": f"declaration references unknown slide {key}"})
    changed_ids = {item["slide_id"] for item in changed}
    for key in sorted(changed_ids - declared_edited):
        invariant_errors.append({"code": "unlisted_slide_modification", "slide_id": key,
                                 "message": f"slide {key} changed but was not declared edited"})
    for key in sorted(set(dropped) - declared_dropped):
        invariant_errors.append({"code": "unlisted_slide_modification", "slide_id": key,
                                 "message": f"slide {key} dropped but was not declared"})
    for key in sorted(set(added) - declared_added):
        invariant_errors.append({"code": "unlisted_slide_addition", "slide_id": key,
                                 "message": f"slide {key} added but was not declared"})
    invariants = {"status": "pass" if not invariant_errors else "fail",
                  "valid": not invariant_errors,
                  "edited_slide_ids": sorted(declared_edited),
                  "dropped_slide_ids": sorted(declared_dropped),
                  "added_slide_ids": sorted(declared_added),
                  "errors": invariant_errors}
    return {"slides_added": added, "slides_dropped": dropped, "slides_changed": changed,
            "count_before": len(ids_a), "count_after": len(ids_b),
            "hash_scope": "canonical_sha256 includes every slide field except seq; full hash includes seq",
            "unchanged_slide_hashes": unchanged,
            "slide_hashes_before": {key: canonical_slide_hash(slide) for key, (_i, slide) in ta.items()},
            "slide_hashes_after": {key: canonical_slide_hash(slide) for key, (_i, slide) in tb.items()},
            "edit_invariants": invariants}


# ---- Optional deeper PPTX invariance checks ---------------------------------

def _pptx_slide_parts(archive):
    ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
    rels = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
    targets = {rel.get("Id"): rel.get("Target") for rel in rels}
    result = []
    for node in presentation.findall(".//p:sldIdLst/p:sldId", ns):
        rid = node.get(f"{{{ns['r']}}}id")
        if rid not in targets:
            raise ValueError(f"presentation slide relationship {rid} is missing")
        result.append(posixpath.normpath(posixpath.join("ppt", targets[rid])))
    return result


def _rels_part(slide_part):
    return posixpath.join(posixpath.dirname(slide_part), "_rels",
                          posixpath.basename(slide_part) + ".rels")


def _relationship_signature(archive, slide_part, part_to_identity):
    """Stable relation targets; media/notes are bound by content, not part number."""
    name = _rels_part(slide_part)
    if name not in archive.namelist():
        return []
    root = ET.fromstring(archive.read(name))
    result = []
    for rel in root:
        kind = (rel.get("Type") or "").rsplit("/", 1)[-1]
        target = rel.get("Target") or ""
        mode = rel.get("TargetMode", "Internal")
        if mode == "External":
            stable_target = target
        else:
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(slide_part), target))
            if resolved in part_to_identity:
                stable_target = f"slide:{part_to_identity[resolved]}"
            elif kind == "image" or resolved.startswith("ppt/media/"):
                stable_target = {"resolved_target": resolved,
                                 "media_sha256": hashlib.sha256(archive.read(resolved)).hexdigest(),
                                 "extension": posixpath.splitext(resolved)[1].lower()}
            elif kind == "notesSlide":
                stable_target = {"resolved_target": resolved,
                                 "notes_sha256": hashlib.sha256(archive.read(resolved)).hexdigest()}
            else:
                stable_target = resolved
        result.append({"type": kind, "target_mode": mode, "stable_target": stable_target})
    return sorted(result, key=_canonical_bytes)


def compare_unchanged_pptx(base_pptx, edited_pptx, base, edited, unchanged_ids,
                           base_identities=None, edited_identities=None):
    """Compare undeclared slide XML and stable relationship/media targets."""
    unavailable = {"status": "unavailable", "available": False, "checked_slide_ids": [],
                   "errors": [], "unavailable_reason": "both base and edited PPTX are required"}
    if not base_pptx or not edited_pptx:
        return unavailable
    result = {"status": "pass", "available": True, "checked_slide_ids": [],
              "slides": [], "errors": [],
              "relationship_scope": "exact slide XML; relationship types and targets; media/notes resolved target paths and content hashes; slide targets use stable IDs"}
    base_ids = list(base_identities) if base_identities is not None else identity_order(base)
    edited_ids = list(edited_identities) if edited_identities is not None else identity_order(edited)
    try:
        with zipfile.ZipFile(base_pptx) as za, zipfile.ZipFile(edited_pptx) as zb:
            parts_a, parts_b = _pptx_slide_parts(za), _pptx_slide_parts(zb)
            if len(parts_a) != len(base_ids) or len(parts_b) != len(edited_ids):
                raise ValueError("PPTX slide counts do not match their ledger identity lists")
            map_a = dict(zip(base_ids, parts_a))
            map_b = dict(zip(edited_ids, parts_b))
            identity_a = {part: key for key, part in map_a.items()}
            identity_b = {part: key for key, part in map_b.items()}
            for key in sorted(unchanged_ids):
                if key not in map_a or key not in map_b:
                    result["errors"].append({"code": "pptx_identity_missing", "slide_id": key,
                                             "message": f"cannot match undeclared slide {key} in both PPTX files"})
                    continue
                part_a, part_b = map_a[key], map_b[key]
                xml_a = hashlib.sha256(za.read(part_a)).hexdigest()
                xml_b = hashlib.sha256(zb.read(part_b)).hexdigest()
                rel_a = _relationship_signature(za, part_a, identity_a)
                rel_b = _relationship_signature(zb, part_b, identity_b)
                record = {"slide_id": key, "base_part": part_a, "edited_part": part_b,
                          "slide_xml_sha256_before": xml_a, "slide_xml_sha256_after": xml_b,
                          "slide_xml_match": xml_a == xml_b,
                          "relationships_before": rel_a, "relationships_after": rel_b,
                          "relationships_match": rel_a == rel_b}
                result["slides"].append(record)
                result["checked_slide_ids"].append(key)
                if xml_a != xml_b:
                    result["errors"].append({"code": "unedited_slide_xml_changed", "slide_id": key,
                                             "message": f"unedited slide {key} XML differs"})
                if rel_a != rel_b:
                    result["errors"].append({"code": "unedited_slide_relationship_changed", "slide_id": key,
                                             "message": f"unedited slide {key} relationship/media targets differ"})
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        result["errors"].append({"code": "pptx_check_failed", "message": str(exc)})
    result["status"] = "fail" if result["errors"] else "pass"
    return result


def _error_payload(code, message):
    return {"status": "error", "valid": False, "partial": True,
            "error_code": code, "errors": [{"code": code, "message": message}]}


def main():
    ap = argparse.ArgumentParser(description="Apply edit ops to a slide ledger / diff two versions.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("apply")
    a1.add_argument("--edits", required=True, help="edit ops JSON")
    a1.add_argument("--assets", default=".")
    a1.add_argument("--skill-dir", default=os.path.dirname(os.path.abspath(__file__)) + "/..")
    a1.add_argument("--report", default=None)
    a1.add_argument("--base-pptx", default=None)
    a1.add_argument("--edited-pptx", default=None)
    a2 = sub.add_parser("diff")
    a2.add_argument("--a", required=True)
    a2.add_argument("--b", required=True)
    a2.add_argument("--report", default=None)
    a2.add_argument("--edited-slides", nargs="*", default=None,
                    help="stable IDs (id:... or index:...) declared as edited")
    a2.add_argument("--dropped-slides", nargs="*", default=None)
    a2.add_argument("--added-slides", nargs="*", default=None)
    a2.add_argument("--base-pptx", default=None)
    a2.add_argument("--edited-pptx", default=None)
    args = ap.parse_args()

    if bool(args.base_pptx) != bool(args.edited_pptx):
        payload = _error_payload("unsupported_operation",
                                 "--base-pptx and --edited-pptx must be supplied together")
        if args.report:
            write_json(args.report, payload)
        print("ERROR [unsupported_operation]: both PPTX paths are required together", file=sys.stderr)
        raise SystemExit(2)

    if args.cmd == "diff":
        base, edited = load(args.a), load(args.b)
        result = diff_ledgers(base, edited, args.edited_slides,
                              args.dropped_slides, args.added_slides)
        ids_a, ids_b = identity_order(base), identity_order(edited)
        declared = _declared(args.edited_slides, set(ids_a) | set(ids_b))
        if declared is None:
            declared = {item["slide_id"] for item in result["slides_changed"]}
        unchanged = (set(ids_a) & set(ids_b)) - declared
        deep = compare_unchanged_pptx(args.base_pptx, args.edited_pptx,
                                      base, edited, unchanged, ids_a, ids_b)
        result["pptx_deep_check"] = deep
        failed = result["edit_invariants"]["valid"] is False or deep["status"] == "fail"
        if args.report:
            write_json(args.report, result)
        print(json.dumps(result, ensure_ascii=False))
        raise SystemExit(2 if failed else 0)

    edits = load(args.edits)
    base_dir = os.path.dirname(os.path.abspath(args.edits))

    def resolve(path):
        return path if os.path.isabs(path) else os.path.normpath(os.path.join(base_dir, path))

    out_path = resolve(edits["out_ledger"])
    changes_path = (resolve(edits["changes_out"]) if edits.get("changes_out") else
                    (out_path[:-5] + ".changes.json" if out_path.endswith(".json")
                     else out_path + ".changes.json"))
    try:
        base = load(resolve(edits["base_ledger"]))
        edit_errors = []
        out, changes, tracking = apply_ops_tracked(base, edits, edit_errors)
        invariants = verify_edit_invariants(
            base, out, tracking["edited_slide_ids"], tracking["dropped_slide_ids"],
            tracking["base_identities"], tracking["edited_identities"],
            tracking["allow_order_changes"])
        unchanged_ids = {item["slide_id"] for item in invariants["unchanged_slides"]}
        deep = compare_unchanged_pptx(
            args.base_pptx, args.edited_pptx, base, out, unchanged_ids,
            tracking["base_identities"], tracking["edited_identities"])
        for error in invariants["errors"]:
            edit_errors.append(f"{error['code']}: {error['message']}")
        for error in deep["errors"]:
            edit_errors.append(f"{error['code']}: {error['message']}")
    except EditError as exc:
        payload = _error_payload(exc.code, exc.message)
        payload["out_ledger"] = out_path
        write_json(changes_path, payload)
        if args.report and os.path.abspath(args.report) != os.path.abspath(changes_path):
            write_json(args.report, payload)
        print(f"ERROR [{exc.code}]: {exc.message}", file=sys.stderr)
        print(json.dumps({"status": "error", "error_code": exc.code,
                          "out_ledger": out_path, "revalid": False}, ensure_ascii=False))
        raise SystemExit(2)

    if edit_errors:
        payload = {"status": "error", "valid": False, "partial": True,
                   "error_code": "edit_invariance", "base": edits["base_ledger"],
                   "out": out_path, "ops": changes, "edit_errors": edit_errors,
                   "edit_warnings": [], "edit_invariants": invariants,
                   "pptx_deep_check": deep,
                   "revalidation": {"valid": False, "skipped": True}}
        write_json(changes_path, payload)
        if args.report and os.path.abspath(args.report) != os.path.abspath(changes_path):
            write_json(args.report, payload)
        for error in edit_errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(json.dumps({"status": "error", "out_ledger": out_path,
                          "edit_errors": len(edit_errors), "revalid": False,
                          "changes": changes_path}, ensure_ascii=False))
        raise SystemExit(2)

    write_json(out_path, out)
    validator = os.path.normpath(os.path.join(args.skill_dir, "scripts", "ppt_ledger.py"))
    report_path = args.report or out_path + ".validation.json"
    returncode = subprocess.call([sys.executable, validator, "validate", "--ledger", out_path,
                                  "--assets", args.assets, "--report", report_path])
    if returncode != 0 and not os.path.exists(report_path):
        payload = _error_payload("unsupported_operation", "ledger validator did not produce a report")
        write_json(changes_path, payload)
        raise SystemExit(2)
    validation = load(report_path)
    apply_valid = returncode == 0 and validation["valid"]
    changes_report = {
        "status": "success" if apply_valid else "error", "valid": apply_valid,
        "base": edits["base_ledger"], "out": out_path, "ops": changes,
        "edited_slide_ids": tracking["edited_slide_ids"],
        "dropped_slide_ids": tracking["dropped_slide_ids"],
        "moved_slide_ids": tracking["moved_slide_ids"],
        "edit_errors": edit_errors, "edit_warnings": [],
        "edit_invariants": invariants, "pptx_deep_check": deep,
        "revalidation": {"valid": validation["valid"],
                         "n_errors": len(validation["errors"]),
                         "n_warnings": len(validation["warnings"])}}
    write_json(changes_path, changes_report)
    print(json.dumps({"status": changes_report["status"], "out_ledger": out_path,
                      "slides": len(out.get("slides", [])), "ops_applied": len(changes),
                      "edit_errors": len(edit_errors), "edit_warnings": 0,
                      "revalid": apply_valid, "changes": changes_path,
                      "pptx_deep_check": deep["status"]}, ensure_ascii=False))
    raise SystemExit(0 if apply_valid else 2)


if __name__ == "__main__":
    main()
