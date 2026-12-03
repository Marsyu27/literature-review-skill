#!/usr/bin/env python3
"""Fail-closed integrity check for a figure edit (standard library only).

This is an edit checker, not a generation requirement.  It never applies an
operation; it compares two complete specifications and an operation manifest.

EDIT_OPS is a JSON object with ``operations`` (or ``ops``), a list of objects:
  {"op": "replace", "target_id": "node-1"}
  {"op": "replace", "path": "/nodes/0/label"}
  {"op": "add", "target_id": "node-2", "path": "/nodes/1"}
  {"op": "remove", "target_id": "node-1"}
``replace`` also accepts the aliases ``update`` and ``set``; ``remove`` accepts
``delete``.  Other operation names are rejected.  Paths are exact RFC 6901 JSON
Pointers.  A target ID and path may be combined, but must identify the same
item or a location inside it.  A target/path declaration permits changes only
in that subtree.  An ID declaration also identifies the same ID in supplied
SVG files.  Optional ``value`` fields are retained as manifest metadata but are
not applied.  The manifest may optionally contain ``version: 1``.

Every JSON object with an ``id``, ``node_id``, ``edge_id``, ``connection_id``,
``panel_id``, ``chart_id``, ``entity_id``, ``item_id`` or ``uuid`` is hashed as
an item.  ID-less objects (including panels/edges) are also hashed by exact path.
Unknown fields are included.  All other values and all top-level sections are
recursively compared too.  Scoped/local IDs may repeat, but a bare
target matching multiple items is ambiguous and fails; an exact path can
disambiguate it.  Unresolvable declarations are errors.

If SVG is checked, every XML element (not only rendered primitives) must have a
unique, non-empty ``id``.  Canonical XML subtree hashes include expanded tag
names, all attributes, text, children and tails.  SVG changes are authorized
only by an explicit ``target_id`` declaration for that element or an ancestor.

The JSON report contains ok, items, top_level, changed_ids, declared_changes,
undeclared_changes, source_changes, graphic_changes, errors and an optional svg
section.  Each item/change includes before/after SHA-256 hashes when available.
Exit 0 means that comparison completed with no errors or undeclared changes;
all integrity, schema, parsing and I/O failures exit 2.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

VERSION = "1.0"
ID_KEYS = (
    "id", "node_id", "edge_id", "connection_id", "panel_id", "chart_id",
    "entity_id", "item_id", "uuid",
)
REPLACE_OPS = {"replace", "update", "set"}
ADD_OPS = {"add"}
REMOVE_OPS = {"remove", "delete"}
SUPPORTED_OPS = sorted(REPLACE_OPS | ADD_OPS | REMOVE_OPS)
MISSING = object()

SOURCE_FIELDS = {
    "source", "sources", "source_id", "source_ids", "source_ref", "source_refs",
    "provenance", "data", "data_id", "data_ref", "data_refs", "data_reference",
    "data_references", "dataset", "dataset_id", "data_url", "href", "xlink:href",
}
GRAPHIC_FIELDS = {
    "x", "y", "z", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry",
    "w", "h", "width", "height", "d", "points", "path", "transform", "viewbox",
    "geometry", "bbox", "position", "size", "rotation", "scale", "translate",
    "style", "class", "fill", "stroke", "color", "colour", "opacity", "filter",
    "font", "font_size", "font_family", "font_weight", "dash", "align", "anchor",
    "shape", "label", "labels", "sublabel", "text", "title", "content", "caption",
}


def canonical_bytes(value: Any) -> bytes:
    """Deterministic JSON encoding; non-finite numbers are not legal input."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()


def value_digest(value: Any) -> Optional[str]:
    return None if value is MISSING else digest(value)


def pointer_escape(part: Any) -> str:
    return str(part).replace("~", "~0").replace("/", "~1")


def pointer_join(base: str, part: Any) -> str:
    return base + "/" + pointer_escape(part)


def pointer_parts(path: str) -> List[str]:
    if path == "":
        return []
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("JSON path must be an RFC 6901 pointer starting with '/'")
    result = []
    for raw in path[1:].split("/"):
        if re.search(r"~(?:[^01]|$)", raw):
            raise ValueError("invalid '~' escape in JSON path: " + path)
        result.append(raw.replace("~1", "/").replace("~0", "~"))
    return result


def resolve_pointer(document: Any, path: str) -> Any:
    current = document
    for part in pointer_parts(path):
        if isinstance(current, dict):
            if part not in current:
                return MISSING
            current = current[part]
        elif isinstance(current, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", part):
                return MISSING
            index = int(part)
            if index >= len(current):
                return MISSING
            current = current[index]
        else:
            return MISSING
    return current


def path_contains(parent: str, child: str) -> bool:
    return parent == "" or parent == child or child.startswith(parent + "/")


def id_token(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("stable IDs must be strings or integers (not booleans)")
    if isinstance(value, str) and not value.strip():
        raise ValueError("stable IDs must not be empty")
    return canonical_bytes(value).decode("utf-8")


def object_id_keys(obj: Dict[str, Any]) -> List[Tuple[str, str]]:
    result = []
    for key in ID_KEYS:
        if key in obj:
            result.append((key, id_token(obj[key])))
    return result


def primary_id_token(obj: Dict[str, Any]) -> Optional[str]:
    keys = object_id_keys(obj)
    return keys[0][1] if keys else None


def item_id_value(item: Optional[Dict[str, Any]]) -> Any:
    if not item:
        return None
    return item.get("id_value")


class JSONIndex:
    def __init__(self, document: Any, label: str, errors: List[str]) -> None:
        self.document = document
        self.label = label
        self.errors = errors
        self.items: Dict[str, List[Dict[str, Any]]] = {}
        self.anonymous: List[Dict[str, Any]] = []
        self.paths: List[Tuple[str, Dict[str, Any]]] = []
        self._walk(document, "")

    def _walk(self, value: Any, path: str) -> None:
        if isinstance(value, dict):
            try:
                aliases = object_id_keys(value)
            except ValueError as exc:
                self.errors.append(f"{self.label} {path or '/'}: {exc}")
                aliases = []
            if aliases:
                item = {
                    "path": path, "value": value, "aliases": aliases,
                    "id_value": value.get(aliases[0][0]), "id_key": aliases[0][0],
                }
                self.paths.append((path, item))
                for _key, token in aliases:
                    bucket = self.items.setdefault(token, [])
                    if all(old["path"] != path for old in bucket):
                        bucket.append(item)
            else:
                # ID-less panels/edges/etc. still receive a complete canonical
                # hash, keyed by their exact path rather than being text-only
                # or disappearing from the per-item report.
                self.anonymous.append({"path": path, "value": value})
            for key, child in value.items():
                self._walk(child, pointer_join(path, key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                self._walk(child, pointer_join(path, index))

    def nearest_id(self, path: Optional[str]) -> Any:
        if path is None:
            return None
        candidates = [item for p, item in self.paths if path_contains(p, path)]
        if not candidates:
            return None
        return item_id_value(max(candidates, key=lambda item: len(item["path"])))


def load_json(path: str, label: str, errors: List[str]) -> Any:
    def reject_constant(value: str) -> None:
        raise ValueError("non-finite number is not valid JSON: " + value)

    def unique_pairs(pairs: Sequence[Tuple[str, Any]]) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key: " + key)
            result[key] = value
        return result

    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(
                handle, parse_constant=reject_constant, object_pairs_hook=unique_pairs
            )
    except Exception as exc:
        errors.append(f"{label}: cannot load JSON {path}: {exc}")
        return MISSING


def normalize_manifest(raw: Any, errors: List[str]) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        raw = {"operations": raw}
    if not isinstance(raw, dict):
        errors.append("EDIT_OPS must be an object containing 'operations' (or 'ops')")
        return []
    if "operations" in raw and "ops" in raw:
        errors.append("EDIT_OPS must not contain both 'operations' and 'ops'")
        return []
    operations = raw.get("operations", raw.get("ops"))
    if "version" in raw and raw["version"] != 1:
        errors.append("EDIT_OPS version must be 1")
    if set(raw) - {"operations", "ops", "version"}:
        errors.append("EDIT_OPS has unknown top-level fields")
    if not isinstance(operations, list):
        errors.append("EDIT_OPS operations must be a list")
        return []
    normalized = []
    for index, operation in enumerate(operations):
        prefix = f"EDIT_OPS operation {index}"
        if not isinstance(operation, dict):
            errors.append(prefix + ": must be an object")
            continue
        op = operation.get("op")
        if op not in SUPPORTED_OPS:
            errors.append(f"{prefix}: unsupported op {op!r}; supported: {SUPPORTED_OPS}")
            continue
        unknown = set(operation) - {"op", "target_id", "path", "value"}
        if unknown:
            errors.append(f"{prefix}: unsupported fields {sorted(unknown)}")
            continue
        has_id = "target_id" in operation
        has_path = "path" in operation
        if not has_id and not has_path:
            errors.append(prefix + ": requires target_id and/or exact path")
            continue
        token = None
        if has_id:
            try:
                token = id_token(operation["target_id"])
            except ValueError as exc:
                errors.append(prefix + ": " + str(exc))
                continue
        path = operation.get("path")
        if has_path:
            try:
                pointer_parts(path)
            except (ValueError, TypeError) as exc:
                errors.append(prefix + ": " + str(exc))
                continue
        normalized.append({
            "op": op, "target_id": operation.get("target_id"), "token": token,
            "path": path, "index": index,
            "base_paths": set(), "edited_paths": set(), "explicit_svg_token": token,
        })
    return normalized


def validate_declarations(
    declarations: List[Dict[str, Any]],
    base_json: Optional[JSONIndex], edited_json: Optional[JSONIndex],
    base_svg: Optional["SVGIndex"], edited_svg: Optional["SVGIndex"],
    errors: List[str],
) -> None:
    for decl in declarations:
        op, token, path = decl["op"], decl["token"], decl["path"]
        prefix = f"EDIT_OPS operation {decl['index']}"
        if token is not None:
            base_found = any(token in index.items for index in [base_json, base_svg] if index)
            edited_found = any(token in index.items for index in [edited_json, edited_svg] if index)
            if op in ADD_OPS:
                if base_found or not edited_found:
                    errors.append(prefix + ": add target_id must exist only in edited inputs")
            elif op in REMOVE_OPS:
                if not base_found or edited_found:
                    errors.append(prefix + ": remove target_id must exist only in base inputs")
            else:
                if not base_found or not edited_found:
                    errors.append(prefix + ": replace target_id must exist in base and edited inputs")
                for before, after, medium in (
                    (base_json, edited_json, "JSON"), (base_svg, edited_svg, "SVG")
                ):
                    if before is not None and token in before.items:
                        if after is None or token not in after.items:
                            errors.append(prefix + f": target_id disappears from edited {medium}")
                    if after is not None and token in after.items:
                        if before is None or token not in before.items:
                            errors.append(prefix + f": target_id is newly added in {medium}, not replaced")
            # JSON permits scoped/repeated IDs (for example port "in" under
            # different nodes), but a bare target that matches several items is
            # ambiguous.  An accompanying exact path may disambiguate it.
            for index, paths in ((base_json, decl["base_paths"]), (edited_json, decl["edited_paths"])):
                if index is None:
                    continue
                candidates = list(index.items.get(token, []))
                if not candidates:
                    continue
                selected = [item for item in candidates
                            if path is not None and path_contains(item["path"], path)]
                if path is None:
                    if len(candidates) != 1:
                        errors.append(prefix + ": ambiguous target_id matches " +
                                      ", ".join(item["path"] or "/" for item in candidates))
                        continue
                    selected = candidates
                elif not selected:
                    errors.append(prefix + ": target_id and path identify unrelated locations")
                    continue
                elif len(selected) != 1:
                    errors.append(prefix + ": target_id/path remain ambiguous")
                    continue
                paths.add(selected[0]["path"])
        if path is not None:
            # A path is an exact declaration in whichever representation has it.
            if op not in ADD_OPS:
                decl["base_paths"].add(path)
            if op not in REMOVE_OPS:
                decl["edited_paths"].add(path)
            if base_json is not None:
                before_value = resolve_pointer(base_json.document, path)
                after_value = resolve_pointer(edited_json.document, path) if edited_json else MISSING
                if op in ADD_OPS and after_value is MISSING:
                    errors.append(prefix + ": add path does not resolve in edited JSON")
                elif op in REMOVE_OPS and before_value is MISSING:
                    errors.append(prefix + ": remove path does not resolve in base JSON")
                elif op in REPLACE_OPS and (before_value is MISSING or after_value is MISSING):
                    errors.append(prefix + ": replace path must resolve in base and edited JSON")


def declaration_covers(decl: Dict[str, Any], change: Dict[str, Any]) -> bool:
    # An add/remove declaration is not a license for an in-place replacement.
    if decl["op"] in ADD_OPS and change.get("before_hash") is not None:
        return False
    if decl["op"] in REMOVE_OPS and change.get("after_hash") is not None:
        return False
    for side, paths in (("base_path", decl["base_paths"]), ("edited_path", decl["edited_paths"])):
        path = change.get(side)
        if path is not None and any(path_contains(parent, path) for parent in paths):
            return True
    return False


def all_field_names(value: Any) -> Set[str]:
    fields: Set[str] = set()
    if value is MISSING:
        return fields
    if isinstance(value, dict):
        for key, child in value.items():
            fields.add(str(key).lower())
            fields.update(all_field_names(child))
    elif isinstance(value, list):
        for child in value:
            fields.update(all_field_names(child))
    return fields


def change_record(
    kind: str, base_path: Optional[str], edited_path: Optional[str],
    before: Any, after: Any, base_index: JSONIndex, edited_index: JSONIndex,
) -> Dict[str, Any]:
    path = edited_path if edited_path is not None else base_path
    identifier = edited_index.nearest_id(edited_path) if edited_path is not None else None
    if identifier is None and base_path is not None:
        identifier = base_index.nearest_id(base_path)
    fields = all_field_names(before) | all_field_names(after)
    if path:
        fields.update(part.lower() for part in pointer_parts(path))
    return {
        "kind": kind, "path": path, "base_path": base_path, "edited_path": edited_path,
        "id": identifier, "before_hash": value_digest(before), "after_hash": value_digest(after),
        "fields": sorted(fields), "declared": False,
    }


def diff_json(base: Any, edited: Any, base_index: JSONIndex, edited_index: JSONIndex) -> List[Dict[str, Any]]:
    changes: List[Dict[str, Any]] = []

    def add(kind: str, bp: Optional[str], ep: Optional[str], before: Any, after: Any) -> None:
        changes.append(change_record(kind, bp, ep, before, after, base_index, edited_index))

    def walk(before: Any, after: Any, bp: Optional[str], ep: Optional[str]) -> None:
        if before is not MISSING and after is not MISSING and canonical_bytes(before) == canonical_bytes(after):
            return
        if isinstance(before, dict) and isinstance(after, dict):
            for key in sorted(set(before) | set(after)):
                walk(
                    before.get(key, MISSING), after.get(key, MISSING),
                    pointer_join(bp or "", key) if bp is not None else None,
                    pointer_join(ep or "", key) if ep is not None else None,
                )
            return
        if isinstance(before, list) and isinstance(after, list):
            before_ids = [primary_id_token(v) if isinstance(v, dict) else None for v in before]
            after_ids = [primary_id_token(v) if isinstance(v, dict) else None for v in after]
            identifiable = (bool(before or after) and all(before_ids) and all(after_ids)
                            and len(set(before_ids)) == len(before_ids)
                            and len(set(after_ids)) == len(after_ids))
            if identifiable:
                bmap = {token: i for i, token in enumerate(before_ids)}
                amap = {token: i for i, token in enumerate(after_ids)}
                for token in before_ids:
                    if token not in amap:
                        i = bmap[token]
                        add("removed", pointer_join(bp or "", i), None, before[i], MISSING)
                for token in after_ids:
                    if token not in bmap:
                        i = amap[token]
                        add("added", None, pointer_join(ep or "", i), MISSING, after[i])
                for token in before_ids:
                    if token in amap:
                        bi, ai = bmap[token], amap[token]
                        walk(
                            before[bi], after[ai], pointer_join(bp or "", bi),
                            pointer_join(ep or "", ai),
                        )
                common_b = [t for t in before_ids if t in amap]
                common_a = [t for t in after_ids if t in bmap]
                if common_b != common_a:
                    add("reordered", bp, ep, common_b, common_a)
                return
            # Anonymous arrays are aligned by canonical values so an insertion
            # does not falsely change every following item.
            bkeys = [canonical_bytes(value) for value in before]
            akeys = [canonical_bytes(value) for value in after]
            matcher = difflib.SequenceMatcher(a=bkeys, b=akeys, autojunk=False)
            for tag, b0, b1, a0, a1 in matcher.get_opcodes():
                if tag == "equal":
                    continue
                paired = min(b1 - b0, a1 - a0)
                for offset in range(paired):
                    bi, ai = b0 + offset, a0 + offset
                    walk(
                        before[bi], after[ai], pointer_join(bp or "", bi),
                        pointer_join(ep or "", ai),
                    )
                for bi in range(b0 + paired, b1):
                    add("removed", pointer_join(bp or "", bi), None, before[bi], MISSING)
                for ai in range(a0 + paired, a1):
                    add("added", None, pointer_join(ep or "", ai), MISSING, after[ai])
            return
        kind = "added" if before is MISSING else "removed" if after is MISSING else "modified"
        add(kind, bp, ep, before, after)

    walk(base, edited, "", "")
    return changes


def classify_changes(changes: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    source, graphic = [], []
    for change in changes:
        fields = set(change.get("fields", []))
        if change.get("svg"):
            graphic.append(change)
        if fields & SOURCE_FIELDS or any(
            field.startswith("data-") or field.startswith("source_") for field in fields
        ):
            source.append(change)
        if fields & GRAPHIC_FIELDS or change.get("kind") in {"svg_text", "svg_tail"}:
            graphic.append(change)
    return source, graphic


def json_item_report(
    base: JSONIndex, edited: JSONIndex, declarations: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[Any]]:
    rows = []
    changed_ids = []
    for token in sorted(set(base.items) | set(edited.items)):
        before_items = list(base.items.get(token, []))
        remaining = list(edited.items.get(token, []))
        pairs: List[Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]] = []
        if len(before_items) == len(remaining) == 1:
            pairs.append((before_items[0], remaining[0]))
            remaining = []
        else:
            # Repeated local IDs are matched by exact path for reporting.  The
            # recursive diff still detects additions/deletions independently.
            for before in before_items:
                same_path = [item for item in remaining if item["path"] == before["path"]]
                if len(same_path) == 1:
                    after = same_path[0]
                    remaining.remove(after)
                    pairs.append((before, after))
                elif len(remaining) == 1:
                    pairs.append((before, remaining.pop(0)))
                else:
                    pairs.append((before, None))
            pairs.extend((None, after) for after in remaining)
        for before, after in pairs:
            before_hash = digest(before["value"]) if before else None
            after_hash = digest(after["value"]) if after else None
            status = "unchanged"
            if before is None:
                status = "added"
            elif after is None:
                status = "removed"
            elif before_hash != after_hash:
                status = "changed"
            declared = False
            for decl in declarations:
                if before and any(path_contains(p, before["path"]) for p in decl["base_paths"]):
                    declared = True
                if after and any(path_contains(p, after["path"]) for p in decl["edited_paths"]):
                    declared = True
            if status != "unchanged":
                changed_ids.append(item_id_value(after or before))
            rows.append({
                "id": item_id_value(after or before), "id_key": (after or before)["id_key"],
                "base_path": before["path"] if before else None,
                "edited_path": after["path"] if after else None,
                "before_hash": before_hash, "after_hash": after_hash,
                "status": status, "declared": declared,
            })
    before_anonymous = {item["path"]: item for item in base.anonymous}
    after_anonymous = {item["path"]: item for item in edited.anonymous}
    for path in sorted(set(before_anonymous) | set(after_anonymous)):
        before, after = before_anonymous.get(path), after_anonymous.get(path)
        before_hash = digest(before["value"]) if before else None
        after_hash = digest(after["value"]) if after else None
        status = ("unchanged" if before_hash == after_hash else
                  "added" if before is None else "removed" if after is None else "changed")
        declared = any(
            (before and any(path_contains(p, path) for p in decl["base_paths"])) or
            (after and any(path_contains(p, path) for p in decl["edited_paths"]))
            for decl in declarations
        )
        rows.append({
            "id": None, "id_key": None, "anonymous": True,
            "base_path": path if before else None, "edited_path": path if after else None,
            "before_hash": before_hash, "after_hash": after_hash,
            "status": status, "declared": declared,
        })
    return rows, changed_ids


def top_level_report(base: Any, edited: Any) -> List[Dict[str, Any]]:
    if isinstance(base, dict) or isinstance(edited, dict):
        keys = sorted(set(base if isinstance(base, dict) else {}) |
                      set(edited if isinstance(edited, dict) else {}))
        rows = []
        for key in keys:
            before = base.get(key, MISSING) if isinstance(base, dict) else MISSING
            after = edited.get(key, MISSING) if isinstance(edited, dict) else MISSING
            rows.append({
                "section": key, "path": pointer_join("", key),
                "before_hash": value_digest(before), "after_hash": value_digest(after),
                "status": "unchanged" if before is not MISSING and after is not MISSING and
                          canonical_bytes(before) == canonical_bytes(after) else "changed",
            })
        return rows
    return [{
        "section": "<root>", "path": "", "before_hash": value_digest(base),
        "after_hash": value_digest(edited),
        "status": "unchanged" if canonical_bytes(base) == canonical_bytes(edited) else "changed",
    }]


# XML comments/PIs are retained in canonical hashes but are not graphical elements.
def xml_tuple(element: ET.Element, include_tail: bool = False) -> Any:
    if not isinstance(element.tag, str):
        kind = "comment" if element.tag is ET.Comment else "processing_instruction"
        return [kind, element.text, element.tail if include_tail else None]
    result = [
        element.tag, sorted(element.attrib.items()), element.text,
        [xml_tuple(child, True) for child in list(element)],
    ]
    if include_tail:
        result.append(element.tail)
    return result


def xml_hash(element: ET.Element) -> str:
    return digest(xml_tuple(element))


class SVGIndex:
    def __init__(self, root: ET.Element, label: str, errors: List[str]) -> None:
        self.root = root
        self.label = label
        self.errors = errors
        self.items: Dict[str, Dict[str, Any]] = {}
        self.parent: Dict[str, Optional[str]] = {}
        self._walk(root, None, "")

    def _walk(self, element: ET.Element, parent: Optional[str], location: str) -> None:
        if not isinstance(element.tag, str):
            return
        identifier = element.attrib.get("id")
        here = location + "/" + element.tag.split("}")[-1]
        if identifier is None or not identifier.strip():
            self.errors.append(f"{self.label}: missing stable XML id at {here}")
            return
        token = id_token(identifier)
        if token in self.items:
            self.errors.append(
                f"{self.label}: duplicate/ambiguous XML id {identifier!r}; matching is fail-closed"
            )
            return
        self.items[token] = {
            "id": identifier, "element": element, "parent": parent, "location": here,
        }
        self.parent[token] = parent
        counts: Dict[str, int] = {}
        for child in list(element):
            if isinstance(child.tag, str):
                name = child.tag.split("}")[-1]
                counts[name] = counts.get(name, 0) + 1
                self._walk(child, token, here + f"/{name}[{counts[name]}]")


def load_svg(path: str, label: str, errors: List[str]) -> Optional[SVGIndex]:
    try:
        raw = Path(path).read_bytes()
        if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.IGNORECASE):
            raise ValueError("DTD/ENTITY declarations are not accepted")
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
        root = ET.fromstring(raw, parser=parser)
        return SVGIndex(root, label, errors)
    except Exception as exc:
        errors.append(f"{label}: cannot parse SVG {path}: {exc}")
        return None


def svg_ancestors(index: SVGIndex, token: str) -> Iterable[str]:
    current: Optional[str] = token
    while current is not None:
        yield current
        current = index.parent.get(current)


def svg_change(
    kind: str, token: str, before: Any, after: Any,
    attribute: Optional[str] = None,
) -> Dict[str, Any]:
    fields = {kind.lower()}
    if attribute:
        fields.add(attribute.split("}")[-1].lower())
        fields.add(attribute.lower())
    if isinstance(before, dict):
        fields.update(key.lower() for key in before)
    if isinstance(after, dict):
        fields.update(key.lower() for key in after)
    return {
        "kind": kind, "path": f"svg:{token}" + (f"/@{attribute}" if attribute else ""),
        "base_path": None, "edited_path": None, "svg": True, "svg_token": token,
        "id": None, "before_hash": value_digest(before), "after_hash": value_digest(after),
        "fields": sorted(fields), "declared": False,
    }


def diff_svg(
    base: SVGIndex, edited: SVGIndex, declarations: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Any]]:
    changes: List[Dict[str, Any]] = []

    def declared_for(token: str, index: SVGIndex) -> bool:
        ancestors = set(svg_ancestors(index, token))
        return any(decl["explicit_svg_token"] in ancestors for decl in declarations)

    for token in sorted(set(base.items) | set(edited.items)):
        before, after = base.items.get(token), edited.items.get(token)
        if before is None:
            change = svg_change("svg_added", token, MISSING, xml_tuple(after["element"]))
            change["declared"] = declared_for(token, edited)
            changes.append(change)
            continue
        if after is None:
            change = svg_change("svg_removed", token, xml_tuple(before["element"]), MISSING)
            change["declared"] = declared_for(token, base)
            changes.append(change)
            continue
        b, a = before["element"], after["element"]
        is_declared = declared_for(token, base) or declared_for(token, edited)
        if b.tag != a.tag:
            change = svg_change("svg_tag", token, b.tag, a.tag, "tag")
            change["declared"] = is_declared
            changes.append(change)
        for attribute in sorted(set(b.attrib) | set(a.attrib)):
            bv, av = b.attrib.get(attribute, MISSING), a.attrib.get(attribute, MISSING)
            if bv is MISSING or av is MISSING or bv != av:
                change = svg_change("svg_attribute", token, bv, av, attribute)
                change["declared"] = is_declared
                changes.append(change)
        if b.text != a.text:
            change = svg_change("svg_text", token, b.text, a.text, "text")
            change["declared"] = is_declared
            changes.append(change)
        if b.tail != a.tail:
            change = svg_change("svg_tail", token, b.tail, a.tail, "tail")
            change["declared"] = is_declared
            changes.append(change)
        bchildren = [id_token(c.attrib["id"]) for c in list(b)
                     if isinstance(c.tag, str) and c.attrib.get("id")]
        achildren = [id_token(c.attrib["id"]) for c in list(a)
                     if isinstance(c.tag, str) and c.attrib.get("id")]
        common_b = [t for t in bchildren if t in edited.items]
        common_a = [t for t in achildren if t in base.items]
        if common_b != common_a:
            change = svg_change("svg_order", token, common_b, common_a, "order")
            change["declared"] = is_declared
            changes.append(change)
        # Comments, PIs, and malformed/id-less children cannot be silently ignored.
        bmisc = [xml_tuple(c, True) for c in list(b) if not isinstance(c.tag, str) or not c.attrib.get("id")]
        amisc = [xml_tuple(c, True) for c in list(a) if not isinstance(c.tag, str) or not c.attrib.get("id")]
        if canonical_bytes(bmisc) != canonical_bytes(amisc):
            change = svg_change("xml_unidentified_content", token, bmisc, amisc)
            change["declared"] = is_declared
            changes.append(change)

    rows = []
    changed_ids = []
    for token in sorted(set(base.items) | set(edited.items)):
        before, after = base.items.get(token), edited.items.get(token)
        bh = xml_hash(before["element"]) if before else None
        ah = xml_hash(after["element"]) if after else None
        status = "unchanged" if bh == ah else "added" if before is None else "removed" if after is None else "changed"
        if status != "unchanged":
            changed_ids.append((after or before)["id"])
        rows.append({
            "id": (after or before)["id"], "before_hash": bh, "after_hash": ah,
            "status": status,
            "declared": (declared_for(token, edited) if after else False) or
                        (declared_for(token, base) if before else False),
        })
    return changes, rows, changed_ids


def initial_report() -> Dict[str, Any]:
    return {
        "schema_version": 1, "checker_version": VERSION, "ok": False,
        "items": [], "top_level": [], "changed_ids": [],
        "declared_changes": [], "undeclared_changes": [],
        "source_changes": [], "graphic_changes": [], "errors": [],
    }


def run(args: argparse.Namespace) -> Dict[str, Any]:
    report = initial_report()
    errors = report["errors"]
    base = load_json(args.base, "base", errors)
    edited = load_json(args.edited, "edited", errors)
    manifest = load_json(args.ops, "ops", errors)
    if base is MISSING or edited is MISSING or manifest is MISSING:
        return report
    if bool(args.base_svg) != bool(args.edited_svg):
        errors.append("--base-svg and --edited-svg must be supplied together")
        return report
    base_index = JSONIndex(base, "base", errors)
    edited_index = JSONIndex(edited, "edited", errors)
    base_svg = load_svg(args.base_svg, "base_svg", errors) if args.base_svg else None
    edited_svg = load_svg(args.edited_svg, "edited_svg", errors) if args.edited_svg else None
    declarations = normalize_manifest(manifest, errors)
    validate_declarations(declarations, base_index, edited_index, base_svg, edited_svg, errors)

    report["items"], report["changed_ids"] = json_item_report(base_index, edited_index, declarations)
    report["top_level"] = top_level_report(base, edited)
    changes = diff_json(base, edited, base_index, edited_index)
    for change in changes:
        change["declared"] = any(declaration_covers(decl, change) for decl in declarations)

    if base_svg is not None and edited_svg is not None:
        svg_changes, svg_items, svg_changed_ids = diff_svg(base_svg, edited_svg, declarations)
        changes.extend(svg_changes)
        report["svg"] = {
            "base_hash": xml_hash(base_svg.root), "edited_hash": xml_hash(edited_svg.root),
            "items": svg_items, "changed_ids": svg_changed_ids,
        }
        report["changed_ids"].extend(svg_changed_ids)

    # Stable unique IDs, retaining their original JSON types where possible.
    report["changed_ids"] = list({canonical_bytes(v).decode("utf-8"): v for v in report["changed_ids"]}.values())
    report["declared_changes"] = [change for change in changes if change["declared"]]
    report["undeclared_changes"] = [change for change in changes if not change["declared"]]
    source, graphic = classify_changes(changes)
    report["source_changes"] = source
    report["graphic_changes"] = graphic
    report["summary"] = {
        "json_items": len(report["items"]),
        "changed_ids": len(report["changed_ids"]),
        "declared_changes": len(report["declared_changes"]),
        "undeclared_changes": len(report["undeclared_changes"]),
        "errors": len(errors),
    }
    report["ok"] = not errors and not report["undeclared_changes"]
    return report


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="base JSON specification")
    parser.add_argument("--edited", required=True, help="edited JSON specification")
    parser.add_argument("--ops", required=True, help="edit operation manifest JSON")
    parser.add_argument("--report", required=True, help="output integrity report JSON")
    parser.add_argument("--base-svg", help="optional base SVG; requires --edited-svg")
    parser.add_argument("--edited-svg", help="optional edited SVG; requires --base-svg")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        report = run(args)
    except Exception as exc:  # last-resort fail-closed boundary
        report = initial_report()
        report["errors"].append(f"internal checker failure: {type(exc).__name__}: {exc}")
    # Generic result-gate compatibility; ok/valid describe the same verdict.
    report["valid"] = bool(report["ok"])
    report["n_errors"] = len(report["errors"]) + len(report["undeclared_changes"])
    report["n_warnings"] = 0
    try:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = report_path.with_name(report_path.name + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(report_path)
    except Exception as exc:
        print(f"edit_check: cannot write report: {exc}", file=sys.stderr)
        return 2
    if not report["ok"]:
        for error in report["errors"]:
            print("edit_check: " + error, file=sys.stderr)
        if report["undeclared_changes"]:
            print(f"edit_check: {len(report['undeclared_changes'])} undeclared change(s)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
