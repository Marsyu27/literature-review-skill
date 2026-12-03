#!/usr/bin/env python3
"""numeric_repair.py -- safe numeric source auto-repair for slide ledgers.

Shared, identical helper for the ledger CLIs (ppt_ledger.py / talk_ledger.py).
Pure Python 3 stdlib. It NEVER weakens validation: the ledger validators keep
their strict rules, and this module only fills *missing* evidence pointers
(source.file / source.page / source.quote) or adds source-backed data_claims
when the evidence is unambiguous in the scanned source files. It never invents
a page or quote, never rewrites existing source fields, and never alters
scientific text or numeric values.

What it does:
  1. Scan readable UTF-8 text/markdown/csv/json files under --assets (other
     extensions and undecodable files are skipped with a warning).
  2. For every existing data_claim whose source is incomplete, and for every
     builder-visible numeric token (same fields as numeric_validation
     .visible_text_items) that lacks a source-backed data_claim, find candidate
     source *lines* containing the same normalized value+unit (extract_numbers
     / number_keys from numeric_validation.py, so '92 %' never matches
     '92 ppm').
  3. Fill source.file/page/quote (or create the data_claim) ONLY when exactly
     one unambiguous candidate line remains after scoping:
       * a declared source.file restricts candidates to that file;
       * a declared source.page that conflicts with an explicit page marker in
         the source text disqualifies the candidate;
       * the quote is the exact stripped source line (never paraphrased).
     Page is inferred from an explicit page marker governing the line
     (markdown headings like '## Page 4', standalone 'Page 4' / '[Page 4]' /
     '第 4 页' / '--- page 4 ---' lines); when the line carries no marker, the
     page is taken from the owning bullet/figure (or the claim itself) only if
     its declared file matches the candidate file. Otherwise the item is left
     unresolved and reported.
  4. Ambiguous (>=2 candidates) or unmatched numbers are reported, not fixed.

Repair output is written atomically (temp file + os.replace). Exit code:
0 when the repair pass completes -- even with unresolved items; 2 on
input/IO/schema errors (unreadable or malformed ledger, missing assets dir,
unwritable outputs).

Standalone usage (the ledger CLIs expose the same pass as a 'repair'
subcommand):
  python3 numeric_repair.py --ledger L.json --assets DIR \
      --repaired-ledger OUT.json --report R.json
"""
import argparse
import copy
import json
import os
import re
import sys
import tempfile

from numeric_validation import (claim_registry, extract_numbers, nonempty,
                                number_keys, source_complete,
                                visible_text_items)

# Only these extensions are considered readable source text.
SCAN_EXTENSIONS = {".md", ".markdown", ".txt", ".text", ".csv", ".json"}

# Explicit page markers. Conservative on purpose: heading lines and standalone
# marker lines only, never an in-sentence mention such as "see page 4".
_PAGE_MARKER_RES = [
    re.compile(r"^\s{0,3}#{1,6}\s*(?:page|p\.)\s*(\d+)\b", re.IGNORECASE),
    re.compile(r"^\s{0,3}#{1,6}\s*第\s*(\d+)\s*页"),
    re.compile(r"^\s*(?:\[|【)?\s*(?:page|p\.)\s*(\d+)\s*(?:\]|】)?\s*:?\s*$",
               re.IGNORECASE),
    re.compile(r"^\s*第\s*(\d+)\s*页\s*$"),
    re.compile(r"^\s*-{2,}\s*page\s+(\d+)\s*-{2,}\s*$", re.IGNORECASE),
]


def _page_marker(line):
    for pattern in _PAGE_MARKER_RES:
        m = pattern.match(line)
        if m:
            return int(m.group(1))
    return None


def _same_file(declared, rel_path):
    """A declared ledger file matches a scanned relative path loosely."""
    if not nonempty(declared):
        return False
    declared = os.path.normpath(str(declared).strip())
    rel = os.path.normpath(rel_path)
    return declared == rel or os.path.basename(declared) == os.path.basename(rel)


def scan_assets(assets_dir, report, exclude_paths=()):
    """Index readable source lines: [{file, line_no, text, page}]."""
    exclude = {os.path.abspath(p) for p in exclude_paths if p}
    index = []
    for root, dirs, files in os.walk(assets_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.startswith("."):
                continue
            ext = os.path.splitext(name)[1].lower()
            full = os.path.join(root, name)
            if os.path.abspath(full) in exclude:
                continue
            rel = os.path.relpath(full, assets_dir)
            if ext not in SCAN_EXTENSIONS:
                continue
            try:
                with open(full, encoding="utf-8") as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError) as exc:
                report["warnings"].append(f"skipped unreadable file {rel}: {exc}")
                report["skipped_unreadable"].append(rel)
                continue
            report["files_scanned"].append(rel)
            page = None
            for line_no, line in enumerate(text.splitlines(), 1):
                marker = _page_marker(line)
                if marker is not None:
                    page = marker
                    continue  # marker lines are structure, not quotable content
                if line.strip():
                    index.append({"file": rel, "line_no": line_no,
                                  "text": line.strip(), "page": page})
    return index


def find_candidates(index, keys, file_scope=None, declared_page=None, report=None,
                    label=""):
    """Lines containing ALL of the normalized value+unit keys, after scoping."""
    candidates = []
    for entry in index:
        if nonempty(file_scope) and not _same_file(file_scope, entry["file"]):
            continue
        if not keys <= number_keys(entry["text"]):
            continue
        if nonempty(declared_page) and entry["page"] is not None \
                and str(entry["page"]) != str(declared_page):
            if report is not None:
                report["warnings"].append(
                    f"{label}: candidate {entry['file']}:{entry['line_no']} ignored "
                    f"(page marker {entry['page']} conflicts with declared page "
                    f"{declared_page})")
            continue
        candidates.append(entry)
    return candidates


def _resolve_source(candidate, declared, fallback_source):
    """Build the filled source or return None when the page stays unknown."""
    source = {}
    if nonempty(declared.get("file")):
        source["file"] = declared["file"]
    else:
        source["file"] = candidate["file"]
    if candidate["page"] is not None:
        source["page"] = candidate["page"]
    elif nonempty(declared.get("page")):
        source["page"] = declared["page"]
    elif _same_file(fallback_source.get("file"), candidate["file"]) \
            and nonempty(fallback_source.get("page")):
        source["page"] = fallback_source["page"]
    else:
        return None
    source["quote"] = candidate["text"]
    return source


def _attempt_repair(index, keys, declared, fallback_source, report, label):
    """Return (filled_source, candidate) or None; record why it failed."""
    file_scope = declared.get("file") if nonempty(declared.get("file")) else None
    declared_page = declared.get("page") if nonempty(declared.get("page")) else None
    candidates = find_candidates(index, keys, file_scope, declared_page,
                                 report, label)
    if not candidates:
        report["unresolved_numbers"].append({
            "where": label, "keys": sorted(keys),
            "reason": "no source line with the same normalized value+unit"})
        return None
    if len(candidates) > 1:
        report["skipped_ambiguous"].append({
            "where": label, "keys": sorted(keys),
            "candidates": [f"{c['file']}:{c['line_no']}" for c in candidates]})
        report["unresolved_numbers"].append({
            "where": label, "keys": sorted(keys),
            "reason": f"{len(candidates)} ambiguous candidate lines"})
        return None
    source = _resolve_source(candidates[0], declared, fallback_source)
    if source is None:
        report["unresolved_numbers"].append({
            "where": label, "keys": sorted(keys),
            "reason": "unique candidate but page cannot be inferred "
                      "(no page marker and no matching owning source page)"})
        return None
    return source, candidates[0]


def check_ledger_schema(ledger):
    """Minimal schema gate; returns a list of schema errors (empty = usable)."""
    errors = []
    if not isinstance(ledger, dict):
        return ["ledger root must be a JSON object"]
    slides = ledger.get("slides", [])
    if not isinstance(slides, list):
        return ["ledger.slides must be a JSON array"]
    for i, slide in enumerate(slides):
        if not isinstance(slide, dict):
            errors.append(f"slides[{i}] must be a JSON object")
            continue
        claims = slide.get("data_claims", [])
        if not isinstance(claims, list):
            errors.append(f"slides[{i}].data_claims must be a JSON array")
    return errors


def repair_ledger(ledger, assets_dir, report, exclude_paths=()):
    """Repair a deep copy of ledger in place semantics; return the new ledger.

    report is updated with repaired_claims / unresolved_numbers /
    files_scanned / skipped_ambiguous / skipped_unreadable / warnings / errors.
    Raises nothing for unresolved items; schema problems are reported via
    check_ledger_schema by the caller.
    """
    new_ledger = copy.deepcopy(ledger)
    meta = new_ledger.get("meta", {})
    if not isinstance(meta, dict):
        meta = {}
    index = scan_assets(assets_dir, report, exclude_paths)

    for slide in new_ledger.get("slides", []):
        where = f"slide {slide.get('seq')} ({slide.get('role')})"

        # Pass 1: existing data_claims with incomplete source (e.g. missing quote).
        for i, claim in enumerate(slide.get("data_claims", [])):
            if not isinstance(claim, dict):
                continue
            source = claim.get("source")
            if not isinstance(source, dict):
                source = {}
            if source_complete(source):
                continue  # never rewrite an already complete source
            label = f"{where}: data_claims[{i}] '{str(claim.get('text'))[:24]}'"
            keys = number_keys(str(claim.get("text", "")))
            if not keys:
                report["warnings"].append(
                    f"{label}: source incomplete and the claim text has no numeric "
                    f"token; cannot locate a candidate line, left unresolved")
                report["unresolved_numbers"].append({
                    "where": label, "keys": [],
                    "reason": "no numeric token in claim text"})
                continue
            outcome = _attempt_repair(index, keys, source, source, report, label)
            if outcome is None:
                continue
            filled, candidate = outcome
            merged = dict(source)
            for field in ("file", "page", "quote"):
                if not nonempty(merged.get(field)):
                    merged[field] = filled[field]
            claim["source"] = merged
            report["repaired_claims"].append({
                "where": label, "kind": "completed_source",
                "source": {"file": merged["file"], "page": merged["page"],
                           "quote": merged["quote"]},
                "evidence": f"{candidate['file']}:{candidate['line_no']}"})

        # Pass 2: visible numeric tokens lacking a source-backed data_claim.
        registry, _errors = claim_registry(slide, where)
        claims = slide.get("data_claims")
        if not isinstance(claims, list):
            claims = None
        for field, text, item_source in visible_text_items(slide, meta):
            item_source = item_source if isinstance(item_source, dict) else {}
            for token in extract_numbers(str(text or "")):
                key = token["key"]
                if registry.get(key):
                    continue
                label = f"{where}: {field} number '{token['raw']}'"
                declared = {k: item_source.get(k) for k in ("file", "page")}
                outcome = _attempt_repair(index, {key}, declared, item_source,
                                          report, label)
                if outcome is None:
                    continue
                filled, candidate = outcome
                new_claim = {"text": token["raw"], "source": filled}
                if claims is None:
                    claims = slide["data_claims"] = []
                claims.append(new_claim)
                registry.setdefault(key, []).append(
                    {"index": len(claims) - 1, "source": filled})
                report["repaired_claims"].append({
                    "where": label, "kind": "added_data_claim",
                    "claim": new_claim,
                    "evidence": f"{candidate['file']}:{candidate['line_no']}"})

    report["counts"] = {
        "repaired_claims": len(report["repaired_claims"]),
        "unresolved_numbers": len(report["unresolved_numbers"]),
        "files_scanned": len(report["files_scanned"]),
        "skipped_ambiguous": len(report["skipped_ambiguous"]),
    }
    return new_ledger


def new_report():
    return {"repaired_claims": [], "unresolved_numbers": [],
            "files_scanned": [], "skipped_ambiguous": [],
            "skipped_unreadable": [], "warnings": [], "errors": [],
            "counts": {}}


def write_json_atomic(path, obj):
    """Write JSON atomically: temp file in the target dir + os.replace."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".numeric_repair-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run_repair(ledger_path, assets_dir, repaired_path, report_path):
    """Full repair pass with strict input/IO/schema gating.

    Returns (report, exit_code): 0 when the pass completes even with
    unresolved items, 2 on input/IO/schema errors.
    """
    report = new_report()

    def fail(message):
        report["errors"].append(message)
        try:
            write_json_atomic(report_path, report)
        except OSError as exc:
            print(f"ERROR: cannot write report {report_path}: {exc}",
                  file=sys.stderr)
        return report, 2

    try:
        with open(ledger_path, encoding="utf-8") as fh:
            ledger = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return fail(f"cannot read ledger {ledger_path}: {exc}")
    schema_errors = check_ledger_schema(ledger)
    if schema_errors:
        return fail("malformed ledger: " + "; ".join(schema_errors))
    if not assets_dir or not os.path.isdir(assets_dir):
        return fail(f"assets directory not found: {assets_dir}")
    try:
        repaired = repair_ledger(ledger, assets_dir, report,
                                 exclude_paths=[ledger_path, repaired_path,
                                                report_path])
        _finish(report, repaired, repaired_path, report_path)
    except OSError as exc:
        report["errors"].append(f"IO error during repair: {exc}")
        try:
            write_json_atomic(report_path, report)
        except OSError:
            pass
        return report, 2
    return report, 0 if not report["errors"] else 2


def _finish(report, repaired, repaired_path, report_path):
    if repaired is not None:
        write_json_atomic(repaired_path, repaired)
    write_json_atomic(report_path, report)


def main():
    ap = argparse.ArgumentParser(
        description="Safely repair missing numeric source evidence in a slide "
                    "ledger. Never invents page/quote, never alters text or "
                    "numeric values; validation stays strict afterwards.")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--assets", required=True)
    ap.add_argument("--repaired-ledger", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    report, code = run_repair(args.ledger, args.assets,
                              args.repaired_ledger, args.report)
    for w in report["warnings"]:
        print(f"WARN: {w}", file=sys.stderr)
    for e in report["errors"]:
        print(f"ERROR: {e}", file=sys.stderr)
    print(json.dumps({"exit": code, "counts": report["counts"],
                      "n_warnings": len(report["warnings"]),
                      "n_errors": len(report["errors"])}, ensure_ascii=False))
    sys.exit(code)


if __name__ == "__main__":
    main()
