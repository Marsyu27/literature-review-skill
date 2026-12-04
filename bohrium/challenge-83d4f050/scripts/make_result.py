#!/usr/bin/env python3
"""make_result.py -- assemble result.json from real delivery reports.

Shared by all nine weekly-contest skills.  The configured reports are authoritative:
checks are derived with result_check.report_summary, never transcribed or invented by
the agent.  Typical three-call delivery workflow:
  1. workflow_checkpoint.py --stage minimal creates the honest partial scaffold.
  2. workflow_checkpoint.py --stage enhanced --file ... registers all real artifacts
     together after the main deliverable is complete.
  3. make_result.py --case /input/case.json --output-dir /app/output \
       --work-dir /app/work --status completed --source table.csv
     inherits the registered result.json, derives checks, writes the final result,
     and runs result_check.py once as the independent final gate.

--assemble-only preserves the old two-command assembly/check workflow when needed.
Semantic fields (sources, uncertainty, design choices, limits) remain the agent's
responsibility and can be supplied through --base, --source and --set.
Exit codes: 0 = result written, 2 = invalid inputs/status/evidence, 1 = assembler error.
"""
import argparse
import copy
import json
import os
import subprocess
import sys
import tempfile

from result_check import (DEFAULT_CONFIG, VALID_STATUS, collect_file_paths, get_path,
                          load_config, load_json, report_allows_completed, required_fields,
                          resolve_existing, summarize_reports)


def set_path(obj, dotted, value):
    parts = dotted.split(".")
    cur = obj
    for part in parts[:-1]:
        if not isinstance(cur.get(part), dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value


def parse_assignment(text):
    if "=" not in text:
        raise ValueError(f"--set needs FIELD=JSON, got {text!r}")
    field, raw = text.split("=", 1)
    field = field.strip()
    if not field or field.startswith("."):
        raise ValueError(f"invalid --set field {field!r}")
    if field.split(".")[0] in ("case_id", "status", "checks"):
        raise ValueError(f"{field.split('.')[0]} is authoritative; use --case/--status, "
                         "and let make_result derive checks")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"--set {field} value is not JSON: {exc}") from exc
    return field, value


def delivery_name(path, output_dir, work_dir):
    """Stable result.json path for a real file in output or work."""
    if not os.path.isabs(path):
        return os.path.normpath(path)
    abs_out = os.path.abspath(output_dir)
    abs_path = os.path.abspath(path)
    if os.path.commonpath([abs_out, abs_path]) == abs_out:
        return os.path.relpath(abs_path, abs_out)
    # result_check resolves basenames in output then work; retain a relative name
    # rather than leaking a sandbox-specific absolute work path into the contract.
    if os.path.commonpath([os.path.abspath(work_dir), abs_path]) == os.path.abspath(work_dir):
        return os.path.basename(abs_path)
    return abs_path


def unique(paths):
    return sorted({p for p in paths if isinstance(p, str) and p.strip()})


def fingerprint_evidence(files, output_dir, work_dir):
    """Derive reproducible checks from actual .fingerprint.json files."""
    search_dirs = [output_dir]
    if os.path.isdir(work_dir):
        search_dirs.append(work_dir)
    candidates = [p for p in files if p.endswith(".fingerprint.json")]
    for directory in search_dirs:
        if os.path.isdir(directory):
            candidates.extend(os.path.join(directory, name) for name in os.listdir(directory)
                              if name.endswith(".fingerprint.json") and
                              os.path.isfile(os.path.join(directory, name)))
    resolved = {}
    for candidate in candidates:
        path = resolve_existing(candidate, search_dirs)
        if path:
            resolved[os.path.abspath(path)] = path
    evidence = {}
    fingerprint_files = []
    scalar_keys = ("spec_sha256", "data_sha256", "style_sha256", "fonts_sha256",
                   "assets_sha256", "template_sha256", "builder_version")
    for path in (resolved[key] for key in sorted(resolved)):
        actual = load_json(path)
        fingerprint = actual.get("fingerprint")
        if not fingerprint:
            raise ValueError(f"fingerprint file has no fingerprint: {path}")
        filename = delivery_name(path, output_dir, work_dir)
        fingerprint_files.append(filename)
        artifact = os.path.basename(path)[:-len(".fingerprint.json")]
        base = artifact
        serial = 2
        while artifact in evidence:
            artifact = f"{base}#{serial}"
            serial += 1
        entry = {"fingerprint": fingerprint, "fingerprint_file": filename}
        for key in scalar_keys:
            if actual.get(key) is not None:
                entry[key] = actual[key]
        for key, value in (actual.get("canonical_sha256") or {}).items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                entry[key] = value
        evidence[artifact] = entry
    return evidence, unique(fingerprint_files)


def assemble(args):
    case = load_json(args.case)
    if not isinstance(case, dict) or not case.get("case_id"):
        raise ValueError("case.json must contain a non-empty case_id")
    config = load_config(args.config)
    base = {}
    if args.base:
        base = load_json(args.base)
        if not isinstance(base, dict):
            raise ValueError("--base result must be a JSON object")
        if base.get("case_id") not in (None, case["case_id"]):
            raise ValueError(f"base result case_id {base.get('case_id')!r} does not match "
                             f"case {case['case_id']!r}")
    result = copy.deepcopy(base)
    output_dir = os.path.abspath(args.output_dir)
    work_dir = os.path.abspath(args.work_dir)
    out_path = os.path.abspath(args.out)
    os.makedirs(output_dir, exist_ok=True)

    # Match result_check: the final work-dir report is authoritative, then output.
    report_dirs = [work_dir, output_dir] if os.path.isdir(work_dir) else [output_dir]
    old_checks = base.get("checks") if isinstance(base.get("checks"), dict) else {}
    checks, reports_used, report_errors = summarize_reports(config, report_dirs, old_checks)
    if report_errors:
        raise ValueError("; ".join(report_errors))

    errors = []
    if args.status == "completed":
        for spec in config["reports"]:
            name = spec["name"]
            path = reports_used.get(name)
            if not path and spec.get("required", True):
                errors.append(f"completed requires actual {spec['file']}")
            if path:
                actual = load_json(path)
                if not report_allows_completed(spec, actual):
                    errors.append(f"completed contradicts failed/invalid {name} report {path}")
    if args.status in ("partial", "failed") and not args.limits.strip():
        errors.append(f"status {args.status} requires non-empty --limits")

    files = collect_file_paths(base.get("files", {})) + list(args.file or [])
    files.extend(delivery_name(path, output_dir, work_dir)
                 for path in reports_used.values())
    reproducible, fingerprint_files = fingerprint_evidence(files, output_dir, work_dir)
    files.extend(fingerprint_files)
    if reproducible:
        checks["reproducible"] = reproducible
    if config.get("reproducible") and args.status == "completed" and not reproducible:
        errors.append("completed requires at least one real .fingerprint.json")
    files.append(delivery_name(out_path, output_dir, work_dir))
    files = unique(files)

    if result.get("sources") is None:
        result["sources"] = []
    if result.get("uncertainty") is None:
        result["uncertainty"] = []
    if args.source:
        if not isinstance(result["sources"], list):
            errors.append("sources must be a list when --source is used")
        else:
            result["sources"].extend({"file": source} for source in args.source)
    for assignment in args.set or []:
        field, value = parse_assignment(assignment)
        set_path(result, field, value)
    result["case_id"] = case["case_id"]
    result["status"] = args.status
    result["limits"] = args.limits
    result["files"] = files
    result["checks"] = checks

    for field in required_fields(case.get("output_contract")):
        present, value = get_path(result, field)
        if not present or value is None:
            errors.append(f"required output_contract field '{field}' missing; "
                          "provide it with --base or --set FIELD=JSON")
    for rel in collect_file_paths(result.get("files", {})):
        if os.path.abspath(rel) == out_path:
            continue
        if os.path.abspath(out_path) == os.path.join(output_dir, os.path.basename(out_path)) \
                and rel == os.path.basename(out_path):
            continue
        if not resolve_existing(rel, [output_dir, work_dir]):
            errors.append(f"declared file does not exist: {rel}")
    if errors:
        raise ValueError("; ".join(errors))

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".result.", suffix=".tmp",
                                     dir=os.path.dirname(out_path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2, sort_keys=True,
                      allow_nan=False)
            fh.write("\n")
        os.replace(temporary, out_path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return result, reports_used


def run_self_test():
    script = os.path.abspath(__file__)
    checker = os.path.join(os.path.dirname(script), "result_check.py")
    failures = []

    def expect(condition, message):
        if not condition:
            failures.append(message)

    def run(command):
        return subprocess.run(command, text=True, capture_output=True, check=False)

    with tempfile.TemporaryDirectory(prefix="make-result-self-test-") as root:
        out, work = os.path.join(root, "out"), os.path.join(root, "work")
        os.makedirs(out), os.makedirs(work)
        case = {"case_id": "synthetic", "output_contract": {"required": [
            "case_id", "status", "limits", "files", "sources", "uncertainty", "checks"]}}
        config = {"version": 1, "reproducible": False, "reports": [
            {"name": "annotation", "file": "annotation_report.json", "summary": "status",
             "required": True, "ok_status": ["ok", "ok_with_warnings"]},
            {"name": "export", "file": "export_report.json", "summary": "export",
             "required": True, "ok_status": ["ok", "ok_with_warnings"]}]}
        annotation = {"status": "ok_with_warnings",
                      "checks": [{"name": "unit", "status": "warn"}]}
        export = {"status": "ok", "checks": [],
                  "export": {"renderer": "libreoffice"}}
        for directory in (out, work):
            for name, payload in (("case.json", case), ("config.json", config),
                                  ("annotation_report.json", annotation),
                                  ("export_report.json", export)):
                with open(os.path.join(directory, name), "w", encoding="utf-8") as fh:
                    json.dump(payload, fh)
        with open(os.path.join(out, "figure.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg xmlns='http://www.w3.org/2000/svg'/>\n")
        result_path = os.path.join(out, "result.json")
        command = [sys.executable, script, "--case", os.path.join(out, "case.json"),
                   "--config", os.path.join(out, "config.json"), "--output-dir", out,
                   "--work-dir", work, "--status", "completed", "--file", "figure.svg",
                   "--source", "data.csv", "--out", result_path]
        made = run(command)
        expect(made.returncode == 0, f"completed assembly failed: {made.stderr}")
        if made.returncode == 0:
            result = load_json(result_path)
            expect(result["checks"]["annotation"] == {
                "status": "ok_with_warnings", "n_errors": 0, "n_warnings": 1},
                "annotation summary was not derived")
            expect(result["checks"]["export"]["renderer"] == "libreoffice",
                   "nested export.renderer was not derived")
            checked = run([sys.executable, checker, "--case", os.path.join(out, "case.json"),
                           "--config", os.path.join(out, "config.json"), "--result", result_path,
                           "--work-dir", work])
            expect(checked.returncode == 0, f"generated completed was blocked: {checked.stderr}")
            # Missing transcription fields are harmless; contradictions are not.
            result["checks"]["annotation"].pop("n_warnings")
            result["checks"].pop("export")
            with open(result_path, "w", encoding="utf-8") as fh:
                json.dump(result, fh)
            checked = run([sys.executable, checker, "--case", os.path.join(out, "case.json"),
                           "--config", os.path.join(out, "config.json"), "--result", result_path,
                           "--work-dir", work])
            expect(checked.returncode == 0, "incomplete checks transcription was blocked")
            result["checks"]["annotation"]["status"] = "ok"
            with open(result_path, "w", encoding="utf-8") as fh:
                json.dump(result, fh)
            checked = run([sys.executable, checker, "--case", os.path.join(out, "case.json"),
                           "--config", os.path.join(out, "config.json"), "--result", result_path,
                           "--work-dir", work])
            expect(checked.returncode == 2, "a contradictory declared status was accepted")
        # A failed actual report cannot be assembled as completed, even with checks omitted.
        for directory in (out, work):
            with open(os.path.join(directory, "annotation_report.json"), "w") as fh:
                json.dump({"status": "failed", "checks": []}, fh)
        failed = run(command)
        expect(failed.returncode == 2 and "failed/invalid" in failed.stderr,
               "failed actual report did not stop completed assembly")
        partial = run([sys.executable, script, "--case", os.path.join(out, "case.json"),
                       "--config", os.path.join(out, "config.json"), "--output-dir", out,
                       "--work-dir", work, "--status", "partial", "--limits", "annotation failed",
                       "--file", "figure.svg", "--source", "data.csv", "--out", result_path])
        expect(partial.returncode == 0, f"honest partial assembly failed: {partial.stderr}")

        # Reproducible configuration: fingerprints are derived and verified too.
        repro = os.path.join(root, "repro")
        os.makedirs(repro)
        with open(os.path.join(repro, "figure.svg"), "w") as fh:
            fh.write("<svg/>\n")
        fingerprint = {"fingerprint": "abc123", "builder_version": "1.5.0",
                       "canonical_sha256": {"spec": "spec-hash"}}
        for name, payload in (
                ("case.json", {"case_id": "repro", "output_contract": {"required": [
                    "case_id", "status", "limits", "files", "checks"]}}),
                ("config.json", {"reproducible": True, "reports": [
                    {"name": "ledger", "file": "ledger_report.json", "summary": "validity",
                     "required": True}]}),
                ("ledger_report.json", {"valid": True, "errors": [], "warnings": []}),
                ("figure.svg.fingerprint.json", fingerprint)):
            with open(os.path.join(repro, name), "w") as fh:
                json.dump(payload, fh)
        repro_result = os.path.join(repro, "result.json")
        made = run([sys.executable, script, "--case", os.path.join(repro, "case.json"),
                    "--config", os.path.join(repro, "config.json"), "--output-dir", repro,
                    "--work-dir", repro, "--status", "completed", "--file", "figure.svg",
                    "--out", repro_result])
        expect(made.returncode == 0, f"reproducible assembly failed: {made.stderr}")
        if made.returncode == 0:
            result = load_json(repro_result)
            entry = result["checks"]["reproducible"]["figure.svg"]
            expect(entry["fingerprint"] == "abc123" and entry["spec"] == "spec-hash",
                   "fingerprint evidence was not derived")
            checked = run([sys.executable, checker, "--case", os.path.join(repro, "case.json"),
                           "--config", os.path.join(repro, "config.json"), "--result", repro_result,
                           "--work-dir", repro])
            expect(checked.returncode == 0, f"derived fingerprints were blocked: {checked.stderr}")

        # Exactly three workflow calls: initialize, register everything once, finalize+check.
        flow = os.path.join(root, "three-call")
        flow_out, flow_work = os.path.join(flow, "out"), os.path.join(flow, "work")
        os.makedirs(flow_out), os.makedirs(flow_work)
        flow_case = os.path.join(flow, "case.json")
        flow_config = os.path.join(flow, "config.json")
        for path, payload in (
                (flow_case, {"case_id": "three-call", "output_contract": {"required": [
                    "case_id", "status", "limits", "files", "sources", "uncertainty", "checks", "summary"]}}),
                (flow_config, {"reports": [{"name": "annotation", "file": "annotation_report.json",
                                            "summary": "status", "required": True}]}),
                (os.path.join(flow_work, "annotation_report.json"),
                 {"status": "ok", "checks": [], "delivery_errors": []})):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
        with open(os.path.join(flow_work, "main.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg xmlns='http://www.w3.org/2000/svg'/>\n")
        checkpoint = os.path.join(os.path.dirname(script), "workflow_checkpoint.py")
        initialized = run([sys.executable, checkpoint, "--case", flow_case,
                           "--work-dir", flow_work, "--output-dir", flow_out,
                           "--stage", "minimal", "--report", os.path.join(flow, "init.json")])
        registered = run([sys.executable, checkpoint, "--case", flow_case,
                          "--work-dir", flow_work, "--output-dir", flow_out,
                          "--stage", "enhanced", "--report", os.path.join(flow, "register.json"),
                          "--file", os.path.join(flow_work, "main.svg"),
                          "--file", os.path.join(flow_work, "annotation_report.json")])
        expect(initialized.returncode == 0 and registered.returncode == 0,
               f"init/register failed: {initialized.stderr} {registered.stderr}")
        registered_result = load_json(os.path.join(flow_out, "result.json"))
        registered_result["summary"] = "semantic text preserved from registration"
        with open(os.path.join(flow_out, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(registered_result, fh)
        final_command = [sys.executable, script, "--case", flow_case, "--config", flow_config,
                         "--output-dir", flow_out, "--work-dir", flow_work,
                         "--status", "completed", "--source", "data.csv"]
        finalized = run(final_command)  # no --file/--base: registration is inherited
        expect(finalized.returncode == 0, f"three-call finalize/check failed: {finalized.stderr}")
        if finalized.returncode == 0:
            final_result = load_json(os.path.join(flow_out, "result.json"))
            final_verdict = load_json(os.path.join(flow_out, "result_check.json"))
            paths = collect_file_paths(final_result["files"])
            expect(final_result["summary"] == "semantic text preserved from registration"
                   and final_result["uncertainty"] == []
                   and "main.svg" in paths and "annotation_report.json" in paths
                   and final_verdict.get("deliverable") is True,
                   "final call did not inherit registration or run the final gate")
        # A report-level delivery error is caught by the automatic final gate,
        # even when the report's ordinary status is otherwise acceptable.
        for directory in (flow_out, flow_work):
            with open(os.path.join(directory, "annotation_report.json"), "w") as fh:
                json.dump({"status": "ok", "checks": [],
                           "delivery_errors": ["measured clipping remains"]}, fh)
        blocked = run(final_command)
        expect(blocked.returncode == 2,
               "automatic final gate did not propagate a real delivery-layout blocker")
    if failures:
        for failure in failures:
            print("SELF-TEST FAIL: " + failure, file=sys.stderr)
        return 1
    print("SELF-TEST PASS: generated checks, authoritative completed, contradiction blocking, "
          "honest partial, reproducible fingerprints, three-call registration, automatic final gate")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Assemble result.json from real reports.")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--out", default=None, help="default: OUTPUT_DIR/result.json")
    ap.add_argument("--report", default=None, help="default: OUTPUT_DIR/result_check.json")
    ap.add_argument("--base", default=None,
                    help="semantic result to retain; default: existing OUT/result.json")
    ap.add_argument("--assemble-only", action="store_true",
                    help="skip the automatic final result_check.py invocation")
    ap.add_argument("--status", choices=sorted(VALID_STATUS))
    ap.add_argument("--limits", default="")
    ap.add_argument("--file", action="append", default=[], help="deliverable path; repeatable")
    ap.add_argument("--source", action="append", default=[], help="source file name; repeatable")
    ap.add_argument("--set", action="append", default=[], metavar="FIELD=JSON",
                    help="set a semantic/contract field; case_id/status/checks are authoritative")
    ap.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.self_test:
        return run_self_test()
    if not args.status:
        ap.error("--status is required unless --self-test is used")
    if args.out is None:
        args.out = os.path.join(args.output_dir, "result.json")
    if args.report is None:
        args.report = os.path.join(args.output_dir, "result_check.json")
    if args.base is None and os.path.isfile(args.out):
        args.base = args.out
    try:
        result, reports = assemble(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"result": os.path.abspath(args.out), "status": result["status"],
                      "reports": sorted(reports), "n_files": len(collect_file_paths(result["files"])),
                      "base": os.path.abspath(args.base) if args.base else None},
                     ensure_ascii=False), flush=True)
    if args.assemble_only:
        return 0
    checker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "result_check.py")
    try:
        checked = subprocess.run(
            [sys.executable, checker, "--case", args.case, "--config", args.config,
             "--result", args.out, "--work-dir", args.work_dir, "--report", args.report],
            check=False)
    except OSError as exc:
        print(f"ERROR: cannot run final result_check.py: {exc}", file=sys.stderr)
        return 1
    return checked.returncode


if __name__ == "__main__":
    sys.exit(main())
