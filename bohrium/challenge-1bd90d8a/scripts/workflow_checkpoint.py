#!/usr/bin/env python3
"""workflow_checkpoint.py -- shared early-checkpoint utility for all nine skills.

Creates or updates an honest, never-fabricated checkpoint of output_dir/result.json
at any workflow stage (minimal/enhanced/final). The output_contract is parsed with
the same robust field-extraction style as result_check.py.

Behavior:
  * If output_dir/result.json does not exist (or --force is given), an honest
    partial scaffold is written preserving case_id and ALL required
    output_contract fields with structurally safe defaults only:
    status="partial", limits text, files={}, checks={}, list-like fields [],
    everything else null. A scaffold is never marked "completed".
  * At enhanced/final stage, existing regular files under output_dir are discovered
    and registered together (result.json, old result_check.json and the checkpoint
    report are excluded). Use --file only for additional work-dir artifacts.
  * Each existing --file PATH is copied into output_dir, preserving its path
    relative to --work-dir when possible (otherwise just its basename); missing
    files are recorded as warnings and are never fabricated.
  * result["files"] is updated with the existing copied files under stable keys
    (their output-relative paths).
  * An existing result.json is never downgraded from "completed" and user fields
    are never overwritten: only file entries are merged and status/limits are
    kept (they are only filled in when absent).
  * A case_id disagreement between an existing result.json and the case file is
    a hard contract/case mismatch.

checkpoint_report.json records copied_files, missing_files, result_created,
result_updated, required_fields, warnings and errors.

Exit codes: 0 = checkpoint written (missing input files only warn),
2 = contract/case mismatch or internal failure.
Stdlib only, UTF-8. --self-test runs synthetic integration tests.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

VALID_STAGES = ("minimal", "enhanced", "final")

# Structurally safe defaults by field-name shape. Names not listed here get null.
DICT_LIKE_FIELDS = {"files", "checks", "metadata", "provenance", "layout",
                    "export", "reproducible", "fingerprint"}
LIST_LIKE_FIELDS = {"sources", "figures", "slides", "pages", "sections", "items",
                    "entries", "rows", "data", "references", "assets", "notes",
                    "warnings", "errors", "steps", "columns", "highlights",
                    "limitations", "uncertainty", "uncertainties", "citations", "keywords",
                    "tags", "images", "tables", "attachments", "deliverables"}


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def required_fields(contract):
    """Same robust output_contract field-extraction style as result_check.py."""
    if contract is None:
        return []
    if isinstance(contract, list):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and (item.get("name") or item.get("field")):
                out.append(item.get("name") or item.get("field"))
        return out
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "fields"):
            val = contract.get(key)
            if isinstance(val, list):
                return required_fields(val)
        if isinstance(contract.get("properties"), dict):
            return list(contract["properties"].keys())
        return [k for k in contract.keys()
                if not k.startswith("_") and k not in ("description", "title", "type")]
    if isinstance(contract, str):
        return [contract]
    return []


def safe_default(field, case_id, limits_text):
    """Structurally safe default value for a contract field. Never fabricates."""
    if field == "case_id":
        return case_id
    if field == "status":
        return "partial"
    if field == "limits":
        return limits_text
    if field in DICT_LIKE_FIELDS:
        return {}
    if field in LIST_LIKE_FIELDS:
        return []
    return None


def build_scaffold(case_id, fields, limits_text):
    """Honest partial scaffold: case_id plus ALL required contract fields."""
    scaffold = {}
    for field in fields:
        scaffold[field] = safe_default(field, case_id, limits_text)
    # Guarantee the core delivery fields even if the contract omitted them.
    scaffold.setdefault("case_id", case_id)
    scaffold["status"] = "partial"  # a checkpoint scaffold is never completed
    scaffold.setdefault("limits", limits_text)
    if not scaffold.get("limits"):
        scaffold["limits"] = limits_text
    scaffold.setdefault("files", {})
    if not isinstance(scaffold.get("files"), dict):
        scaffold["files"] = {}
    scaffold.setdefault("checks", {})
    if not isinstance(scaffold.get("checks"), dict):
        scaffold["checks"] = {}
    return scaffold


def copy_into_output(source, work_dir, output_dir):
    """Copy source into output_dir, preserving work-dir-relative subdirs when
    possible. Returns (output-relative dest path, absolute dest path)."""
    abs_source = os.path.abspath(source)
    rel = None
    if work_dir:
        try:
            candidate = os.path.relpath(abs_source, os.path.abspath(work_dir))
            if candidate != ".." and not candidate.startswith(".." + os.sep) \
                    and not os.path.isabs(candidate):
                rel = candidate
        except ValueError:  # different drive on some platforms
            rel = None
    if not rel:
        rel = os.path.basename(abs_source)
    rel = rel.replace(os.sep, "/")
    dest = os.path.join(output_dir, *rel.split("/"))
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    # Registration accepts files already in /app/output as well as /app/work.
    # Copying a file onto itself is not an error and must not drop its entry.
    if os.path.abspath(dest) != abs_source:
        shutil.copy2(abs_source, dest)
    return rel, dest


def merge_file_entry(files, key, rel):
    """Insert rel under a stable key; never overwrite a different user entry."""
    if key not in files:
        files[key] = rel
        return key
    if files[key] == rel:
        return key
    index = 2
    while f"{key}#{index}" in files and files[f"{key}#{index}"] != rel:
        index += 1
    files[f"{key}#{index}"] = rel
    return f"{key}#{index}"


def run_checkpoint(args):
    report = {"stage": args.stage, "case": args.case, "work_dir": args.work_dir,
              "output_dir": args.output_dir, "force": bool(args.force),
              "copied_files": [], "missing_files": [], "output_files_discovered": [],
              "result_created": False,
              "result_updated": False, "required_fields": [],
              "warnings": [], "errors": []}

    def finish(code):
        try:
            write_json(args.report, report)
        except OSError as exc:
            print(f"CHECKPOINT ERROR: cannot write report {args.report}: {exc}",
                  file=sys.stderr)
            return 2
        for warning in report["warnings"]:
            print(f"WARN: {warning}", file=sys.stderr)
        for error in report["errors"]:
            print(f"ERROR: {error}", file=sys.stderr)
        print(json.dumps({"stage": args.stage, "result_created": report["result_created"],
                          "result_updated": report["result_updated"],
                          "n_copied": len(report["copied_files"]),
                          "n_missing": len(report["missing_files"]),
                          "n_errors": len(report["errors"])}, ensure_ascii=False))
        return code

    try:
        case = load_json(args.case)
    except FileNotFoundError:
        report["errors"].append(f"case file not found: {args.case}")
        return finish(2)
    except json.JSONDecodeError as exc:
        report["errors"].append(f"case file is not valid JSON: {exc}")
        return finish(2)
    except OSError as exc:
        report["errors"].append(f"cannot read case file: {exc}")
        return finish(2)
    if not isinstance(case, dict):
        report["errors"].append("case file root must be a JSON object")
        return finish(2)

    case_id = case.get("case_id")
    if not case_id:
        report["errors"].append("case file has no non-empty case_id")
        return finish(2)
    fields = required_fields(case.get("output_contract"))
    report["required_fields"] = fields
    if not fields:
        report["warnings"].append(
            "case output_contract missing or empty; scaffold uses core fields only")

    limits_text = (args.limits or "").strip() or (
        f"Checkpoint at stage '{args.stage}': honest partial scaffold created "
        "before the full delivery; missing pieces are listed in warnings/limits.")

    try:
        os.makedirs(args.output_dir, exist_ok=True)
    except OSError as exc:
        report["errors"].append(f"cannot create output dir {args.output_dir}: {exc}")
        return finish(2)
    result_path = os.path.join(args.output_dir, "result.json")

    # 1. Enhanced/final registration discovers the actual output directory once;
    # explicit --file entries add work-dir artifacts. Minimal initialization does
    # not scan or repeatedly require file-by-file checkpoint calls.
    declared_files = list(args.file or [])
    if args.stage in ("enhanced", "final"):
        excluded = {os.path.abspath(result_path), os.path.abspath(args.report),
                    os.path.abspath(os.path.join(args.output_dir, "result_check.json"))}
        for root, dirs, names in os.walk(args.output_dir):
            dirs.sort(), names.sort()
            for name in names:
                path = os.path.join(root, name)
                if os.path.abspath(path) in excluded:
                    continue
                declared_files.append(path)
                report["output_files_discovered"].append(
                    os.path.relpath(path, args.output_dir).replace(os.sep, "/"))
    seen_sources = set()
    unique_files = []
    for path in declared_files:
        absolute = os.path.abspath(path)
        if absolute not in seen_sources:
            seen_sources.add(absolute)
            unique_files.append(path)
    copied = []
    for declared in unique_files:
        if os.path.isfile(declared):
            try:
                rel, dest = copy_into_output(declared, args.work_dir, args.output_dir)
            except OSError as exc:
                report["warnings"].append(f"could not copy {declared}: {exc}")
                report["missing_files"].append(declared)
                continue
            copied.append({"key": rel, "source": os.path.abspath(declared),
                           "dest": rel})
            report["copied_files"].append({"key": rel,
                                           "source": os.path.abspath(declared),
                                           "output": rel})
        else:
            report["missing_files"].append(declared)
            report["warnings"].append(f"declared file does not exist (not fabricated): "
                                      f"{declared}")

    # 2. Create or update result.json.
    existing = None
    if os.path.isfile(result_path):
        try:
            existing = load_json(result_path)
        except json.JSONDecodeError as exc:
            report["errors"].append(f"existing result.json is not valid JSON: {exc}")
            return finish(2)
        except OSError as exc:
            report["errors"].append(f"cannot read existing result.json: {exc}")
            return finish(2)
        if not isinstance(existing, dict):
            report["errors"].append("existing result.json root must be an object")
            return finish(2)
        if existing.get("case_id") is not None and existing.get("case_id") != case_id:
            report["errors"].append(
                f"case_id mismatch: existing result.json has "
                f"{existing.get('case_id')!r}, case requires {case_id!r}")
            return finish(2)

    result = None
    if existing is None or (args.force and existing.get("status") != "completed"):
        result = build_scaffold(case_id, fields, limits_text)
        report["result_created"] = True
        if existing is not None and existing.get("status") == "partial" \
                and str(existing.get("limits", "")).strip() and not args.limits:
            # --force rebuilds the scaffold but keeps an existing honest limits note.
            result["limits"] = existing["limits"]
    else:
        if args.force and existing.get("status") == "completed":
            report["warnings"].append(
                "--force ignored: existing result.json is 'completed' and is never "
                "downgraded; only file entries are merged")
        result = existing
        report["result_updated"] = True
        for field in fields:
            if field not in result or result[field] is None:
                report["warnings"].append(
                    f"existing result.json lacks contract field '{field}'; left "
                    "untouched (user fields are never overwritten)")
        # Only fill absent core fields; never overwrite user content.
        result.setdefault("case_id", case_id)
        result.setdefault("status", "partial")
        if not str(result.get("limits", "")).strip() and result.get("status") != "completed":
            result["limits"] = limits_text
        if not isinstance(result.get("files"), dict):
            result["files"] = {}
        if "checks" not in result or not isinstance(result.get("checks"), dict):
            result.setdefault("checks", {})

    # 3. Merge copied files into result.files under stable keys.
    files = result.get("files")
    if not isinstance(files, dict):
        files = {}
        result["files"] = files
    for entry in copied:
        entry["key"] = merge_file_entry(files, entry["key"], entry["dest"])
    for entry in report["copied_files"]:
        match = next((c for c in copied if c["source"] == entry["source"]), None)
        if match is not None:
            entry["key"] = match["key"]

    # 4. A scaffold or checkpoint is never marked completed.
    if report["result_created"] and result.get("status") != "partial":
        result["status"] = "partial"

    try:
        write_json(result_path, result)
    except OSError as exc:
        report["errors"].append(f"cannot write result.json: {exc}")
        return finish(2)
    report["result_path"] = result_path
    return finish(0)


def run_self_test():
    """Synthetic integration tests in a temporary directory."""
    failures = []
    script = os.path.abspath(__file__)

    def expect(condition, message):
        if condition:
            print(f"SELF-TEST PASS: {message}")
        else:
            failures.append(message)
            print(f"SELF-TEST FAIL: {message}", file=sys.stderr)

    def invoke(case_dir, *extra):
        return subprocess.run(
            [sys.executable, script, "--case", os.path.join(case_dir, "case.json"),
             "--work-dir", os.path.join(case_dir, "work"),
             "--output-dir", os.path.join(case_dir, "out"),
             "--stage", "minimal",
             "--report", os.path.join(case_dir, "checkpoint_report.json"),
             *extra], text=True, capture_output=True, check=False)

    def make_case(case_dir, case_id="SYN-1"):
        os.makedirs(os.path.join(case_dir, "work"), exist_ok=True)
        case_doc = {"case_id": case_id, "output_contract": {"required": [
            "case_id", "status", "limits", "files", "sources", "checks", "summary"]}}
        write_json(os.path.join(case_dir, "case.json"), case_doc)

    with tempfile.TemporaryDirectory(prefix="workflow-checkpoint-self-test-") as temp:
        # 1. Contract fields preserved in the scaffold.
        case_dir = os.path.join(temp, "t1")
        make_case(case_dir)
        proc = invoke(case_dir)
        expect(proc.returncode == 0, f"t1 exit 0 (got {proc.returncode}: {proc.stderr.strip()})")
        result = load_json(os.path.join(case_dir, "out", "result.json"))
        expect(all(f in result for f in
                   ("case_id", "status", "limits", "files", "sources", "checks", "summary")),
               "t1 scaffold preserves ALL contract fields")
        expect(result.get("case_id") == "SYN-1" and result.get("status") == "partial"
               and result.get("files") == {} and result.get("checks") == {}
               and result.get("sources") == [] and result.get("summary") is None
               and str(result.get("limits", "")).strip(),
               "t1 scaffold uses only structurally safe defaults, status=partial")

        # 2. Existing files copied (subdir preserved) and merged into result.files.
        case_dir = os.path.join(temp, "t2")
        make_case(case_dir)
        asset = os.path.join(case_dir, "work", "figs", "plot.png")
        os.makedirs(os.path.dirname(asset), exist_ok=True)
        with open(asset, "w", encoding="utf-8") as fh:
            fh.write("png-bytes")
        proc = invoke(case_dir, "--file", asset)
        copied_ok = os.path.isfile(os.path.join(case_dir, "out", "figs", "plot.png"))
        result = load_json(os.path.join(case_dir, "out", "result.json"))
        expect(proc.returncode == 0 and copied_ok
               and result.get("files", {}).get("figs/plot.png") == "figs/plot.png",
               "t2 existing file copied with subdirs and merged into result.files")
        report = load_json(os.path.join(case_dir, "checkpoint_report.json"))
        expect(report.get("copied_files") and not report.get("missing_files")
               and report.get("result_created") is True,
               "t2 report records copied_files and result_created")

        # 3. Missing file warns, is not fabricated, exit stays 0.
        case_dir = os.path.join(temp, "t3")
        make_case(case_dir)
        ghost = os.path.join(case_dir, "work", "missing.csv")
        proc = invoke(case_dir, "--file", ghost)
        report = load_json(os.path.join(case_dir, "checkpoint_report.json"))
        result = load_json(os.path.join(case_dir, "out", "result.json"))
        expect(proc.returncode == 0 and ghost in report.get("missing_files", [])
               and report.get("warnings")
               and not os.path.exists(os.path.join(case_dir, "out", "missing.csv"))
               and not result.get("files"),
               "t3 missing file warned, not fabricated, exit 0")

        # 4. Rerun with --force never downgrades an existing completed result.
        case_dir = os.path.join(temp, "t4")
        make_case(case_dir)
        os.makedirs(os.path.join(case_dir, "out"), exist_ok=True)
        completed = {"case_id": "SYN-1", "status": "completed", "limits": "",
                     "files": {"report": "report.json"}, "checks": {"x": {"status": "ok"}},
                     "sources": ["doi:10.1/abc"], "summary": "user-written summary"}
        write_json(os.path.join(case_dir, "out", "result.json"), completed)
        proc = invoke(case_dir, "--force")
        result = load_json(os.path.join(case_dir, "out", "result.json"))
        expect(proc.returncode == 0 and result.get("status") == "completed"
               and result.get("summary") == "user-written summary"
               and result.get("sources") == ["doi:10.1/abc"]
               and result.get("files", {}).get("report") == "report.json",
               "t4 rerun with --force does not downgrade completed or overwrite user fields")
        report = load_json(os.path.join(case_dir, "checkpoint_report.json"))
        expect(report.get("result_updated") is True and report.get("result_created") is False,
               "t4 report records merge-only update of existing result")

        # 5. Bad case_id is a contract/case mismatch: exit 2.
        case_dir = os.path.join(temp, "t5")
        make_case(case_dir, case_id="SYN-5")
        os.makedirs(os.path.join(case_dir, "out"), exist_ok=True)
        write_json(os.path.join(case_dir, "out", "result.json"),
                   {"case_id": "WRONG", "status": "partial", "limits": "x",
                    "files": {}, "checks": {}})
        proc = invoke(case_dir)
        report = load_json(os.path.join(case_dir, "checkpoint_report.json"))
        expect(proc.returncode == 2
               and any("case_id mismatch" in e for e in report.get("errors", [])),
               f"t5 bad case_id fails with exit 2 (got {proc.returncode})")

        # 6. Unified enhanced registration accepts files already in output and
        # registers several artifacts in one invocation without self-copy errors.
        case_dir = os.path.join(temp, "t6")
        make_case(case_dir)
        os.makedirs(os.path.join(case_dir, "out"), exist_ok=True)
        first = os.path.join(case_dir, "out", "deck.pptx")
        preview = os.path.join(case_dir, "out", "preview.svg")
        second = os.path.join(case_dir, "work", "deck_report.json")
        write_json(first, {"not": "a real pptx; synthetic test marker"})
        write_json(preview, {"synthetic": "preview test marker"})
        write_json(second, {"status": "ok", "checks": []})
        proc = subprocess.run(
            [sys.executable, script, "--case", os.path.join(case_dir, "case.json"),
             "--work-dir", os.path.join(case_dir, "work"),
             "--output-dir", os.path.join(case_dir, "out"), "--stage", "enhanced",
             "--report", os.path.join(case_dir, "checkpoint_report.json"),
             "--file", second], text=True, capture_output=True, check=False)
        result = load_json(os.path.join(case_dir, "out", "result.json"))
        report = load_json(os.path.join(case_dir, "checkpoint_report.json"))
        expect(proc.returncode == 0 and len(report.get("copied_files", [])) == 3
               and set(report.get("output_files_discovered", [])) == {"deck.pptx", "preview.svg"}
               and not report.get("missing_files")
               and result.get("files", {}).get("deck.pptx") == "deck.pptx"
               and result.get("files", {}).get("preview.svg") == "preview.svg"
               and result.get("files", {}).get("deck_report.json") == "deck_report.json",
               "t6 one enhanced call auto-registers output plus work files without self-copy errors")

    if failures:
        print(f"SELF-TEST FAIL: {len(failures)} assertion(s) failed", file=sys.stderr)
        return 1
    print("SELF-TEST PASS: all 6 synthetic checkpoint scenarios")
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="Write an honest early checkpoint of output_dir/result.json.")
    ap.add_argument("--case", help="case.json with output_contract")
    ap.add_argument("--work-dir", help="working directory")
    ap.add_argument("--output-dir", help="delivery output directory")
    ap.add_argument("--stage", choices=VALID_STAGES)
    ap.add_argument("--report", help="checkpoint_report.json path")
    ap.add_argument("--file", action="append", default=[],
                    help="additional work-dir artifact; enhanced/final also scan output-dir")
    ap.add_argument("--limits", default=None, help="honest limits/notes text")
    ap.add_argument("--force", action="store_true",
                    help="rebuild the scaffold (still never downgrades completed)")
    ap.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.self_test:
        return run_self_test()
    missing = [name for name, value in (
        ("--case", args.case), ("--work-dir", args.work_dir),
        ("--output-dir", args.output_dir), ("--stage", args.stage),
        ("--report", args.report)) if not value]
    if missing:
        print(f"CHECKPOINT ERROR: missing required argument(s): {', '.join(missing)}",
              file=sys.stderr)
        return 2
    return run_checkpoint(args)


if __name__ == "__main__":
    sys.exit(main())
