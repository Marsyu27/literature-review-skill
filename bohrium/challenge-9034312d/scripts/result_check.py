#!/usr/bin/env python3
"""result_check.py -- configurable delivery gate for /app/output/result.json.

The implementation is shared by all nine weekly-contest skills. Each skill packages
references/result-check-config.json describing its own report families, for example:

{
  "reproducible": true,
  "reports": [
    {"name": "ledger", "file": "ledger_report.json", "summary": "validity", "required": true},
    {"name": "export", "file": "export_report.json", "summary": "export", "required": true,
     "ok_status": ["ok", "ok_with_warnings"]}
  ]
}

summary types:
  validity  -> valid, n_errors=len(errors), n_warnings=len(warnings)
  status    -> status, n_errors/n_warnings from checks[]
  export    -> status plus status and renderer (top-level or export.renderer)
  warnings  -> n_warnings=len(warnings)

Checks performed:
  * required fields from case output_contract are present; case_id agrees;
  * every path declared under result["files"] exists;
  * any declared checks values must agree with actual reports; missing summary keys
    are derived from the actual report and are not transcription errors. A completed
    delivery is judged directly from the actual reports and cannot contain
    failed/invalid reports; partial/failed need a non-empty limits explanation;
  * optional reproducible fingerprints match their real .fingerprint.json files;
  * with --strict-layout, actual reports are also subject to the delivery-level
    layout policy, independently of their configured summary family.

Exit codes: 0 = deliverable (warnings allowed), 2 = contract violation (block delivery),
1 = the checker itself could not run. Stdlib only. --self-test runs synthetic
integration and legacy-classification tests without touching real submissions.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

VALID_STATUS = {"completed", "partial", "failed"}
DEFAULT_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "..", "references", "result-check-config.json")


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def required_fields(contract):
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


def get_path(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def collect_file_paths(files):
    paths = []
    if isinstance(files, str):
        paths.append(files)
    elif isinstance(files, list):
        for item in files:
            paths.extend(collect_file_paths(item))
    elif isinstance(files, dict):
        for val in files.values():
            paths.extend(collect_file_paths(val))
    return [p for p in paths if isinstance(p, str) and p.strip()]


def resolve_existing(path, search_dirs):
    candidates = [path] if os.path.isabs(path) else \
        [os.path.join(d, path) for d in search_dirs]
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return None


def check_counts(report):
    checks = report.get("checks", [])
    if not isinstance(checks, list):
        checks = []
    return (sum(1 for c in checks if isinstance(c, dict) and c.get("status") == "fail"),
            sum(1 for c in checks if isinstance(c, dict) and c.get("status") == "warn"))


def report_summary(spec, report):
    """Comparable summary according to the configured report family."""
    kind = spec.get("summary", "status")
    if kind == "validity":
        return {"valid": report.get("valid"),
                "n_errors": report.get("n_errors", len(report.get("errors", []))),
                "n_warnings": report.get("n_warnings", len(report.get("warnings", [])))}
    if kind == "warnings":
        return {"n_warnings": len(report.get("warnings", []))}
    n_errors, n_warnings = check_counts(report)
    out = {"status": report.get("status"), "n_errors": n_errors, "n_warnings": n_warnings}
    if kind == "export":
        renderer = report.get("renderer") or (report.get("export", {}) or {}).get("renderer")
        if renderer is not None:
            out["renderer"] = renderer
    return out


def check_report_consistency(name, claimed, actual, expected, errors):
    """Reject contradictions, not incomplete transcription of the actual report.

    ``expected`` is computed from the authoritative report.  Omitting a summary
    key (or the whole checks.<name> entry) cannot make a true report false, so it
    is not a delivery error.  A supplied value that disagrees with the report is
    an integrity violation and remains blocking.
    """
    if not isinstance(claimed, dict):
        errors.append(f"checks.{name} must be an object when present")
        return
    for key, val in expected.items():
        if key in claimed and claimed[key] != val:
            errors.append(f"checks.{name}.{key}={claimed[key]!r} contradicts actual "
                          f"report value {val!r}")


def summarize_reports(config, report_dirs, claimed_checks=None):
    """Derive checks from real configured reports, preferring the final work copy.

    Returns ``(checks, reports_used, errors)``.  Missing optional reports are
    omitted; callers decide whether a required missing report is compatible with
    the requested status.  This is the single summary implementation used by both
    result_check.py and make_result.py, so their field names cannot drift apart.
    """
    checks, reports_used, errors = {}, {}, []
    claimed_checks = claimed_checks if isinstance(claimed_checks, dict) else {}
    for spec in config["reports"]:
        name = spec["name"]
        claimed = claimed_checks.get(name)
        explicit = claimed.get("report_file") if isinstance(claimed, dict) else None
        path = None
        for candidate in (explicit, spec["file"]):
            if candidate:
                path = resolve_existing(candidate, report_dirs)
                if path:
                    break
        if not path:
            continue
        try:
            actual = load_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"cannot read actual {name} report {path}: {exc}")
            continue
        checks[name] = report_summary(spec, actual)
        reports_used[name] = path
    return checks, reports_used, errors


def report_allows_completed(spec, actual):
    if actual.get("valid") is False or actual.get("errors"):
        return False
    n_errors, _ = check_counts(actual)
    if n_errors:
        return False
    status = actual.get("status")
    if status is not None and status not in spec.get("ok_status", ["ok", "ok_with_warnings"]):
        return False
    if spec.get("warnings_block_completed") and actual.get("warnings"):
        return False
    return True


def issue_text(entry):
    """Stable searchable/display text for string and structured report entries."""
    if isinstance(entry, str):
        return entry
    if isinstance(entry, (dict, list)):
        return json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(entry)


def classify_layout_issue(entry):
    """Return the blocking layout category represented by a legacy entry.

    This deliberately classifies report content, not the configured summary family.
    Passing checks are filtered by the caller; entries in warnings are active issues.
    Length-only diagnostics (long_labels/label_length) remain advisory because they
    do not establish clipping or overflow.
    """
    normalized = re.sub(r"[\s-]+", "_", issue_text(entry).lower())
    if re.search(r"cjk_font_missing|missing_cjk_font|no_cjk_font|missing_glyphs?|"
                 r"no_glyphs?|glyphs?_missing|missing_[a-z0-9_]*glyph|\.notdef\b",
                 normalized):
        return "missing_glyph"
    if re.search(r"out_of_bounds|out_of_canvas|canvas_(?:overflow|clipping)|"
                 r"off_(?:canvas|slide|page|artboard)", normalized) or re.search(
            r"(?:outside|beyond|exceeds?)_(?:the_)?(?:canvas|page|slide|artboard|"
            r"frame|viewport|bounds)", normalized):
        return "out_of_bounds"
    text = r"(?:text|label|caption|title|bullet|content)"
    damage = r"(?:clip(?:ped|ping)?|overflow(?:ing)?|truncat(?:ed|ion)?)"
    length_only = bool(re.search(r"long_labels|label_length", normalized)) and not re.search(
        r"text_clipping|text_overflow|label_clipp|label_overflow|content_height_exceeds|"
        r"needs_~?\d+_lines", normalized)
    if not length_only and (re.search(text + r"_[a-z0-9_]*" + damage, normalized) or re.search(
            damage + r"_[a-z0-9_]*" + text, normalized) or re.search(
            r"content_height_exceeds|needs_~?\d+_lines", normalized)):
        return "text_clipping_overflow"
    if re.search(r"legend_missing|missing_legend|legend_entries?_absent|"
                 r"legend_(?:series_)?mismatch", normalized):
        return "legend_missing"
    if re.search(r"legend_redundant|redundant_legend", normalized):
        return "legend_redundant"
    # Speaker-note token overlap is a content-quality warning, not visual overlap.
    if ("overlap" in normalized or "collid" in normalized or re.search(
            r"edge_[a-z0-9_]*crosses?_nodes?", normalized)) and not (
            "notes" in normalized and "slide" in normalized and "repeat" in normalized):
        return "overlap"
    return None


def issue_entries(value):
    """Normalize legacy scalar/list fields while retaining their original index."""
    values = value if isinstance(value, list) else [value]
    for index, entry in enumerate(values):
        if entry is None or (isinstance(entry, str) and not entry.strip()):
            continue
        if isinstance(entry, (dict, list)) and not entry:
            continue
        yield index, entry


def collect_delivery_layout_issues(name, report, path):
    """Inspect every actual report without relying on result.json or config hints."""
    issues = []

    def add(source, index, entry, category):
        issues.append({"report": name, "report_path": path,
                       "source": f"{source}[{index}]", "category": category,
                       "detail": issue_text(entry)})

    # delivery_errors are already explicit unresolved delivery failures; do not
    # require a recognizable code or message before treating them as blocking.
    for index, entry in issue_entries(report.get("delivery_errors")):
        add("delivery_errors", index, entry, "delivery_error")

    for source in ("warnings", "checks"):
        for index, entry in issue_entries(report.get(source)):
            if source == "checks" and isinstance(entry, dict) and str(
                    entry.get("status", "")).strip().lower() in (
                        "pass", "passed", "ok", "success", "skip", "skipped"):
                continue
            category = classify_layout_issue(entry)
            if category:
                add(source, index, entry, category)
    return issues


def load_config(path):
    config = load_json(path)
    reports = config.get("reports")
    if not isinstance(reports, list) or not reports:
        raise ValueError("result-check config needs a non-empty reports[] list")
    names = set()
    for spec in reports:
        if not spec.get("name") or not spec.get("file"):
            raise ValueError("each report needs name and file")
        if spec.get("summary", "status") not in ("validity", "status", "export", "warnings"):
            raise ValueError(f"unknown summary type for {spec.get('name')}")
        if spec["name"] in names:
            raise ValueError(f"duplicate report name {spec['name']}")
        names.add(spec["name"])
    return config


def run_self_test():
    """Exercise strict-layout gating with temporary synthetic report families."""
    failures = []

    def expect(condition, message):
        if not condition:
            failures.append(message)

    legacy_samples = [
        ("out_of_bounds", "node extends outside the canvas"),
        ("missing_glyph", "cjk_font_missing: Chinese labels may render as boxes"),
        ("text_clipping_overflow", "text_overflow: caption exceeds its frame"),
        ("text_clipping_overflow", "label_clipped: measured glyph bounds exceed clip rectangle"),
        ("legend_missing", "legend_missing: used series absent from legend"),
        ("legend_redundant", "legend_redundant: unused swatch in legend"),
        ("overlap", "node bounding boxes overlap"),
    ]
    for category, sample in legacy_samples:
        expect(classify_layout_issue(sample) == category,
               f"classifier failed for {category}: {sample}")
        warning_issues = collect_delivery_layout_issues(
            "legacy", {"warnings": [sample]}, "legacy.json")
        expect(any(i["category"] == category for i in warning_issues),
               f"legacy warnings bypassed {category}")
        check = {"name": category, "status": "warn", "detail": sample}
        check_issues = collect_delivery_layout_issues(
            "legacy", {"checks": [check]}, "legacy.json")
        expect(any(i["category"] == category for i in check_issues),
               f"legacy checks bypassed {category}")
    for sample in (
            "long_labels: axis title exceeds 40 characters",
            "long_labels: figure.title exceeds 40 characters; check exported clipping and wrap it",
            {"name": "label_length", "status": "warn",
             "detail": "long labels: ['panel.x_label']; length-only heuristic"}):
        expect(classify_layout_issue(sample) is None,
               f"length-only diagnostic was treated as clipping: {sample}")
        expect(not collect_delivery_layout_issues(
            "legacy", {"warnings": [sample]}, "legacy.json"),
            f"length-only diagnostic became a delivery blocker: {sample}")
    expect(not collect_delivery_layout_issues(
        "legacy", {"checks": [{"name": "overlap", "status": "pass"}]}, "legacy.json"),
        "a passing overlap check was treated as an active issue")
    expect(not collect_delivery_layout_issues(
        "legacy", {"warnings": ["aesthetics: improve color harmony"]}, "legacy.json"),
        "generic aesthetics was treated as a layout blocker")
    expect(not collect_delivery_layout_issues(
        "legacy", {"warnings": ["notes largely repeat the slide text (overlap 90%)"]},
        "legacy.json"), "speaker-note token overlap was treated as visual overlap")
    expect(collect_delivery_layout_issues(
        "legacy", {"delivery_errors": ["unresolved renderer delivery error"]},
        "legacy.json")[0]["category"] == "delivery_error",
        "an unclassified delivery_errors entry was not retained")

    cases = [
        {"name": "completed_blocked", "status": "completed", "limits": "", "expected": 2,
         "layout_block": True,
         "report": {"status": "ok", "checks": [], "warnings": [],
                    "delivery_errors": [{"code": "render_delivery",
                                         "detail": "unresolved output delivery error"}]}},
        {"name": "completed_missing_summary_allowed", "status": "completed", "limits": "",
         "expected": 0, "checks": {"layout": {"status": "ok"}},
         "report": {"status": "ok", "checks": [{"name": "a", "status": "warn"}],
                    "warnings": [], "delivery_errors": []}},
        {"name": "completed_absent_checks_allowed", "status": "completed", "limits": "",
         "expected": 0, "checks": {},
         "report": {"status": "ok_with_warnings", "checks": [], "warnings": [],
                    "delivery_errors": []}},
        {"name": "long_label_completed_allowed", "status": "completed", "limits": "",
         "expected": 0, "checks": {},
         "report": {"status": "ok_with_warnings",
                    "checks": [{"name": "label_length", "status": "warn",
                                "detail": "long labels: ['panel.x_label']"}],
                    "warnings": ["long_labels: axis title exceeds 40 characters"],
                    "delivery_errors": []}},
        {"name": "completed_summary_mismatch_blocked", "status": "completed", "limits": "",
         "expected": 2, "checks": {"layout": {"status": "ok", "n_errors": 1}},
         "report": {"status": "ok", "checks": [], "warnings": [], "delivery_errors": []}},
        {"name": "completed_failed_actual_blocked", "status": "completed", "limits": "",
         "expected": 2, "checks": {},
         "report": {"status": "failed", "checks": [], "warnings": [], "delivery_errors": []}},
        {"name": "partial_absent_checks_allowed", "status": "partial",
         "limits": "Only the synthetic partial artifact is available.", "expected": 0,
         "checks": {},
         "report": {"status": "ok_with_warnings", "checks": [], "warnings": [],
                    "delivery_errors": []}},
        {"name": "partial_with_limits_allowed", "status": "partial",
         "limits": "Renderer could not resolve CJK font and label collisions.", "expected": 0,
         "report": {"status": "ok_with_warnings",
                    "warnings": ["cjk_font_missing: labels may render as boxes",
                                 "node bounding boxes overlap"],
                    "checks": [{"name": "text_overflow", "status": "warn",
                                "detail": "caption exceeds its frame"}],
                    "delivery_errors": ["known unresolved delivery error"]}},
        {"name": "partial_without_limits_blocked", "status": "partial", "limits": "",
         "expected": 2,
         "report": {"status": "ok_with_warnings", "checks": [],
                    "warnings": ["legend_missing: used series absent from legend"]}},
        {"name": "aesthetic_only_completed_allowed", "status": "completed", "limits": "",
         "expected": 0,
         "report": {"status": "ok_with_warnings",
                    "warnings": ["aesthetics: improve color harmony"],
                    "checks": [{"name": "aesthetic_balance", "status": "warn",
                                "detail": "whitespace could be more even"}]}},
    ]
    script = os.path.abspath(__file__)
    with tempfile.TemporaryDirectory(prefix="result-check-self-test-") as temp_dir:
        for case in cases:
            case_dir = os.path.join(temp_dir, case["name"])
            os.makedirs(case_dir)
            spec = {"name": "layout", "file": "layout_report.json",
                    "summary": "status", "required": True}
            config = {"version": 1, "reproducible": False, "reports": [spec]}
            report = case["report"]
            result = {"case_id": "synthetic", "status": case["status"],
                      "limits": case["limits"],
                      "files": {"report": "layout_report.json"},
                      "checks": (case["checks"] if "checks" in case else
                                 {"layout": report_summary(spec, report)})}
            case_doc = {"case_id": "synthetic",
                        "output_contract": {"required": [
                            "case_id", "status", "limits", "files", "checks"]}}
            paths = {key: os.path.join(case_dir, filename) for key, filename in (
                ("config", "config.json"), ("result", "result.json"),
                ("case", "case.json"), ("actual", "layout_report.json"),
                ("verdict", "verdict.json"))}
            for key, value in (("config", config), ("result", result),
                               ("case", case_doc), ("actual", report)):
                with open(paths[key], "w", encoding="utf-8") as fh:
                    json.dump(value, fh, ensure_ascii=False, indent=2)
            proc = subprocess.run([
                sys.executable, script, "--strict-layout", "--config", paths["config"],
                "--case", paths["case"], "--result", paths["result"],
                "--work-dir", case_dir, "--report", paths["verdict"]],
                text=True, capture_output=True, check=False)
            expect(proc.returncode == case["expected"],
                   f"{case['name']}: exit {proc.returncode}, expected {case['expected']}; "
                   f"stdout={proc.stdout.strip()}; stderr={proc.stderr.strip()}")
            if case.get("layout_block"):
                without_flag = subprocess.run([
                    sys.executable, script, "--config", paths["config"],
                    "--case", paths["case"], "--result", paths["result"],
                    "--work-dir", case_dir], text=True, capture_output=True, check=False)
                expect(without_flag.returncode == 2,
                       f"{case['name']}: completed layout issue escaped without --strict-layout")
            try:
                verdict = load_json(paths["verdict"])
            except (OSError, json.JSONDecodeError) as exc:
                failures.append(f"{case['name']}: cannot read verdict: {exc}")
                continue
            policy = verdict.get("delivery_policy", {})
            expect(policy.get("enabled") is True,
                   f"{case['name']}: delivery_policy summary missing")
            expect(policy.get("reports_inspected") == ["layout"],
                   f"{case['name']}: actual configured report was not inspected")
            if case.get("layout_block"):
                expect(policy.get("n_blocking_issues", 0) > 0 and any(
                    "strict layout policy" in error for error in verdict.get("errors", [])),
                    f"{case['name']}: completed layout issue did not block clearly")
            if case["name"] == "completed_summary_mismatch_blocked":
                expect(any("contradicts actual" in error for error in verdict.get("errors", [])),
                       "a contradictory declared summary was not blocked")
            if case["name"] == "completed_failed_actual_blocked":
                expect(any("contradicts failed/invalid" in error
                           for error in verdict.get("errors", [])),
                       "completed did not follow the failed actual report")
            if case["name"] in ("completed_missing_summary_allowed",
                                "completed_absent_checks_allowed"):
                expect(verdict.get("derived_checks", {}).get("layout", {}).get("status") ==
                       report["status"] and verdict.get("deliverable") is True,
                       f"{case['name']}: actual report was not derived/accepted")
            if case["name"] == "long_label_completed_allowed":
                expect(policy.get("n_issues") == 0 and verdict.get("deliverable") is True,
                       "length-only warning blocked a completed delivery")
            if case["name"] == "partial_with_limits_allowed":
                expect(policy.get("n_issues", 0) > 0 and
                       policy.get("n_blocking_issues") == 0,
                       "honest partial with limits did not retain/non-block its issues")
            if case["name"] == "partial_without_limits_blocked":
                expect(any("non-empty limits" in error for error in verdict.get("errors", [])),
                       "partial without limits was not blocked for missing limits")
            if case["name"] == "aesthetic_only_completed_allowed":
                expect(policy.get("n_issues") == 0 and verdict.get("deliverable") is True,
                       "aesthetic-only completed delivery was not allowed")
            if proc.returncode == case["expected"]:
                print(f"SELF-TEST PASS: {case['name']} (exit {proc.returncode})")

    if failures:
        for failure in failures:
            print(f"SELF-TEST FAIL: {failure}", file=sys.stderr)
        print(f"SELF-TEST FAIL: {len(failures)} assertion(s) failed", file=sys.stderr)
        return 1
    print(f"SELF-TEST PASS: {len(cases)} CLI scenarios and legacy classification matrix")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Validate result.json against the case contract.")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--config", default=DEFAULT_CONFIG,
                    help="report-family config (default: references/result-check-config.json)")
    ap.add_argument("--report", default=None)
    ap.add_argument("--strict-layout", action="store_true",
                    help="block completed deliveries with report-level layout issues")
    ap.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.self_test:
        return run_self_test()

    errors, warnings = [], []
    try:
        config = load_config(args.config)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"CHECKER ERROR: cannot load report-family config {args.config}: {exc}",
              file=sys.stderr)
        return 1
    try:
        result = load_json(args.result)
    except FileNotFoundError:
        print(f"BLOCK: result.json not found at {args.result}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"BLOCK: result.json is not valid JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(result, dict):
        print("BLOCK: result.json root must be an object", file=sys.stderr)
        return 2

    result_dir = os.path.dirname(os.path.abspath(args.result))
    search_dirs = [result_dir]
    if args.work_dir and os.path.isdir(args.work_dir):
        search_dirs.append(args.work_dir)

    if os.path.exists(args.case):
        case = load_json(args.case)
        if case.get("case_id") is not None and result.get("case_id") != case.get("case_id"):
            errors.append(f"case_id mismatch: result has {result.get('case_id')!r}, "
                          f"case requires {case.get('case_id')!r}")
        fields = required_fields(case.get("output_contract"))
        if not fields:
            warnings.append("case output_contract missing or empty; only generic checks ran")
        for field in fields:
            present, val = get_path(result, field)
            if not present or val is None:
                errors.append(f"required output_contract field '{field}' missing/null")
    else:
        warnings.append(f"case file not found at {args.case}; contract fields cannot be verified")
    if not result.get("case_id"):
        errors.append("result.json must contain non-empty case_id")

    declared = collect_file_paths(result.get("files", {}))
    if not declared:
        errors.append("result.json files section is empty")
    for rel in declared:
        found = resolve_existing(rel, search_dirs)
        if not found:
            errors.append(f"declared file does not exist: {rel}")
        elif os.path.dirname(os.path.abspath(found)) != result_dir and not os.path.isabs(rel):
            warnings.append(f"file '{rel}' exists only outside the output dir ({found}); "
                            f"copy it into /app/output")

    status = result.get("status")
    if status not in VALID_STATUS:
        errors.append(f"status must be one of {sorted(VALID_STATUS)}, got {status!r}")
    if status in ("partial", "failed") and not str(result.get("limits", "")).strip():
        errors.append(f"status '{status}' requires a non-empty limits explanation")
    checks = result.get("checks")
    if not isinstance(checks, dict):
        errors.append("result.json must contain a checks object")
        checks = {}

    reports_used = {}
    derived_checks = {}
    # Delivery-level defects ALWAYS forbid "completed". --strict-layout is also
    # available on builders for early exit; here it only marks the verdict metadata.
    delivery_policy = {"enabled": True, "strict_cli": args.strict_layout,
                       "reports_inspected": [], "issues": []}
    # The final report in the work dir is authoritative; output copies must match it.
    report_dirs = list(reversed(search_dirs))
    for spec in config["reports"]:
        name = spec["name"]
        claimed = checks.get(name)
        explicit = claimed.get("report_file") if isinstance(claimed, dict) else None
        path = None
        for candidate in [explicit, spec["file"]]:
            if candidate:
                path = resolve_existing(candidate, report_dirs)
                if path:
                    break
        if path:
            reports_used[name] = path
            try:
                actual = load_json(path)
            except json.JSONDecodeError as exc:
                errors.append(f"{name} report {path} is not valid JSON: {exc}")
                continue
            other = resolve_existing(spec["file"], [d for d in search_dirs
                                     if os.path.abspath(d) != os.path.dirname(path)])
            if other and os.path.abspath(other) != os.path.abspath(path):
                if load_json(other) != actual:
                    errors.append(f"{spec['file']} output copy differs from actual report {path}")
            expected = report_summary(spec, actual)
            derived_checks[name] = expected
            if claimed is not None:
                check_report_consistency(name, claimed, actual, expected, errors)
            # An absent/incomplete checks entry is repaired by derivation, not by
            # trusting the agent: the actual report remains authoritative below.
            if status == "completed" and not report_allows_completed(spec, actual):
                errors.append(f"status 'completed' contradicts failed/invalid {name} report {path}")
            if delivery_policy is not None:
                delivery_policy["reports_inspected"].append(name)
                report_issues = collect_delivery_layout_issues(name, actual, path)
                delivery_policy["issues"].extend(report_issues)
                if status == "completed":
                    for issue in report_issues:
                        detail = issue["detail"]
                        if len(detail) > 500:
                            detail = detail[:497] + "..."
                        errors.append(
                            f"strict layout policy: status 'completed' blocked by {name} "
                            f"report {path} {issue['source']} ({issue['category']}): {detail}")
        else:
            if claimed is not None:
                errors.append(f"checks.{name} present but actual report not found")
            elif status == "completed" and spec.get("required", True):
                errors.append(f"status 'completed' requires actual {spec['file']}")

    if status == "completed":
        for name, claimed in checks.items():
            if name == "reproducible":
                continue
            if isinstance(claimed, dict) and (claimed.get("valid") is False or
                                               claimed.get("n_errors", 0)):
                errors.append(f"status 'completed' incompatible with checks.{name}")

    repro = checks.get("reproducible")
    if config.get("reproducible") and status == "completed" and \
            (not isinstance(repro, dict) or not repro):
        errors.append("status 'completed' requires checks.reproducible fingerprints")
    if repro is not None:
        if not isinstance(repro, dict):
            errors.append("checks.reproducible must be an object")
        else:
            for artifact, info in repro.items():
                if not isinstance(info, dict):
                    errors.append(f"checks.reproducible.{artifact} must be an object")
                    continue
                fp, fp_file = info.get("fingerprint"), info.get("fingerprint_file")
                if not fp or not fp_file:
                    errors.append(f"checks.reproducible.{artifact} needs fingerprint and fingerprint_file")
                    continue
                path = resolve_existing(fp_file, search_dirs)
                if not path:
                    errors.append(f"fingerprint file for '{artifact}' does not exist: {fp_file}")
                    continue
                try:
                    actual = load_json(path)
                except json.JSONDecodeError as exc:
                    errors.append(f"fingerprint file {path} is not valid JSON: {exc}")
                    continue
                # Compare every declared scalar/component hash that the fingerprint
                # file exposes, including style/font/assets/template/renderer/PPTX.
                for key, claimed_value in info.items():
                    if key in ("fingerprint_file", "path", "artifact"):
                        continue
                    candidates = [actual]
                    for container in ("components", "canonical_sha256"):
                        if isinstance(actual.get(container), dict):
                            candidates.append(actual[container])
                    matched_container = next((c for c in candidates if key in c), None)
                    if matched_container is not None and matched_container[key] != claimed_value:
                        errors.append(f"checks.reproducible.{artifact}.{key} does not match {path}")
                if actual.get("fingerprint") != fp:
                    errors.append(f"fingerprint mismatch for '{artifact}'")

    if delivery_policy is not None:
        delivery_policy["n_issues"] = len(delivery_policy["issues"])
        delivery_policy["n_blocking_issues"] = (
            len(delivery_policy["issues"]) if status == "completed" else 0)
        delivery_policy["categories"] = sorted({
            issue["category"] for issue in delivery_policy["issues"]})
        delivery_policy["blocking"] = bool(delivery_policy["n_blocking_issues"])

    verdict = {"result": args.result, "case": args.case, "config": args.config,
               "status": status, "n_errors": len(errors), "n_warnings": len(warnings),
               "errors": errors, "warnings": warnings, "reports_used": reports_used,
               "derived_checks": derived_checks, "deliverable": not errors}
    if delivery_policy is not None:
        verdict["delivery_policy"] = delivery_policy
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(verdict, fh, ensure_ascii=False, indent=2)
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    for e in errors:
        print(f"BLOCK: {e}", file=sys.stderr)
    print(json.dumps({"deliverable": not errors, "n_errors": len(errors),
                      "n_warnings": len(warnings)}, ensure_ascii=False))
    return 0 if not errors else 2


if __name__ == "__main__":
    sys.exit(main())
