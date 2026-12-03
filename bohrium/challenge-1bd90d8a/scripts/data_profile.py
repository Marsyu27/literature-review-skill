#!/usr/bin/env python3
"""data_profile.py -- profile a source data table before any plotting.

Part of the sci-chart-studio skill. Pure Python 3 stdlib (csv), no third-party deps.

Reports per column: inferred type, missing cells (with row numbers, 1-based data rows),
numeric min/max/mean, order-of-magnitude span, max label length, CJK presence, and a
unit hint parsed from the header (text in parentheses). Plot nothing before this report
agrees with the case requirements -- the table, not the task label, is the fact base.

Optional plotting context (--chart/--x/--y/--series/--row/--col/--value/--error/
--expected-categories) adds a "plotting" section: duplicate-key detection for
categorical/XY/heatmap charts with replicate counts (n per key), missing categories and
series gaps, ignored extra numeric columns, error-column consistency, and an explicit
recommended_spec_fields (e.g. aggregate mean) plus a figure_note suggestion. The
recommendation only restates facts found in the table; it never invents statistics.
"""
import argparse
import csv
import json
import math
import sys


def sniff_delimiter(path):
    with open(path, encoding="utf-8-sig") as fh:
        head = fh.read(4096)
    for d in ("\t", ",", ";"):
        if d in head.splitlines()[0]:
            return d
    return ","


def is_number(s):
    try:
        float(str(s).strip())
        return True
    except (TypeError, ValueError):
        return False


def has_cjk(s):
    return any(ord(c) > 0x2E7F for c in s)


def unit_hint(header):
    h = str(header)
    for l, r in (("(", ")"), ("（", "）"), ("[", "]")):
        if l in h and r in h:
            return h[h.index(l) + 1:h.index(r, h.index(l))]
    return None


AGGREGATE_METHODS = ("mean", "sum", "median", "min", "max", "first")


def error_measure_name(header):
    """Name the precomputed error measure ONLY if the header itself says so."""
    h = str(header).lower()
    if "sem" in h or "stderr" in h or h.strip() in ("se", "s.e.", "s.e.m."):
        return "SEM"
    if "sd" in h or "std" in h or "stdev" in h:
        return "SD"
    if "ci" in h:
        return "CI"
    return "error values"


def n_range_text(ns):
    return f"n={ns[0]}" if ns[0] == ns[1] else f"n={ns[0]}-{ns[1]}"


def plot_key_fields(chart, args):
    if chart in ("bar", "grouped_bar", "line", "scatter", "box"):
        fields = [("x", args.x)]
        if args.series and chart != "box":
            fields.append(("series", args.series))
        return fields
    if chart == "heatmap":
        return [("row", args.row), ("col", args.col)]
    return []


def required_fields(chart, args):
    if chart in ("bar", "grouped_bar", "line", "scatter", "box"):
        req = [("x", args.x), ("y", args.y)]
    elif chart == "heatmap":
        req = [("row", args.row), ("col", args.col), ("value", args.value)]
    else:
        raise SystemExit(f"ERROR: unknown --chart '{chart}'; expected one of "
                         f"bar, grouped_bar, line, scatter, box, heatmap")
    missing = [name for name, val in req if not val]
    if missing:
        raise SystemExit(f"ERROR: --chart {chart} requires {', '.join('--' + m for m in missing)}")
    return req


def recommend_for_duplicates(chart, dup_keys, min_n, max_n, err_col, err_consistent):
    """Return (recommended_spec_fields, reason, figure_note|None).

    Only facts from the table are used; no statistics are invented.
    """
    ntxt = n_range_text((min_n, max_n))
    err_ok = (not err_col) or err_consistent
    if chart in ("bar", "grouped_bar"):
        if err_col and err_ok:
            rec = {"aggregate": "mean"}
            reason = (f"each (x, series) key has {ntxt} replicate rows and the error column "
                      f"'{err_col}' is consistent within keys (precomputed per group), so an "
                      f"explicit mean reproduces the usual 'mean +/- precomputed error' bar chart")
            note = (f"Bars show mean of {ntxt} replicates; error bars show precomputed "
                    f"{error_measure_name(err_col)} from column '{err_col}'.")
            return rec, reason, note
        if not err_col and min_n >= 3:
            rec = {"aggregate": "mean"}
            reason = (f"each (x, series) key has {ntxt} replicate rows; an explicit mean is the "
                      f"standard group summary for n>=3 replicates. No error column was mapped, "
                      f"so nothing about spread is claimed")
            note = f"Bars show mean of {ntxt} replicates; no error column was mapped."
            return rec, reason, note
        # n<3 without precomputed errors, or inconsistent errors: aggregation not justified
        rec = {"chart": "scatter"}
        why = (f"error column '{err_col}' has inconsistent values within replicate keys; "
               f"precompute a single per-group error first" if err_col and not err_ok
               else f"groups have only {ntxt} replicate rows and no precomputed error column; "
                    f"averaging so few points would hide the data")
        reason = (f"no aggregation is scientifically justified here: {why}. Plot the individual "
                  f"points with a scatter (or strip) chart instead, or set 'aggregate' explicitly "
                  f"with your own justification")
        return rec, reason, None
    if chart in ("line", "scatter"):
        rec = {"chart": "scatter"} if chart == "line" else {}
        reason = (f"x values repeat with {ntxt} rows each; these are independent replicate "
                  f"measurements, and silently averaging them would discard information. Plot the "
                  f"individual points with scatter"
                  + (" instead of a connected line" if chart == "line" else "")
                  + "; if a summary is scientifically justified, set 'aggregate' explicitly")
        note = f"Individual replicate measurements shown ({ntxt} per x value); no aggregation applied."
        return rec, reason, note
    if chart == "heatmap":
        rec = {"aggregate": "mean"}
        reason = (f"{len(dup_keys)} (row, col) cells have {ntxt} replicate rows but a heatmap cell "
                  f"holds a single value; an explicit mean summarizes the replicate measurements. "
                  f"chart_build.py refuses duplicate cells without an explicit 'aggregate' anyway")
        note = f"Cell values show mean of {ntxt} replicates."
        return rec, reason, note
    return {}, "", None


def add_plotting_context(rows, cols, args, report):
    chart = args.chart
    required_fields(chart, args)
    used = {}
    for name in ("x", "y", "series", "row", "col", "value", "error"):
        val = getattr(args, name)
        if val:
            if val not in cols:
                raise SystemExit(f"ERROR: --{name} column '{val}' not in source columns {sorted(cols)}")
            used[name] = val
    key_fields = plot_key_fields(chart, args)

    plotting = {"chart": chart, "mapping": used,
                "key_fields": [f for f, _ in key_fields], "warnings": []}

    # --- duplicate keys + replicate counts (1-based data rows) ---
    keys = {}
    for i, r in enumerate(rows, start=1):
        k = tuple(str(r.get(c, "")).strip() for _, c in key_fields)
        keys.setdefault(k, []).append(i)
    dups = [{"key": dict(zip((f for f, _ in key_fields), k)), "n": len(v), "rows": v}
            for k, v in keys.items() if len(v) > 1]
    if chart == "box":
        # repeated keys ARE the distribution a box summarizes; report group sizes instead
        plotting["n_per_category"] = {k[0]: len(v) for k, v in keys.items()}
        small = {k: n for k, n in plotting["n_per_category"].items() if n < 3}
        if small:
            plotting["warnings"].append(
                f"groups {small} have n<3; a box hides such small distributions, "
                f"consider scatter/strip instead")
        dups = []
    ns = [d["n"] for d in dups]
    plotting["n_keys"] = len(keys)
    plotting["duplicates"] = dups
    plotting["replicates"] = ({"n_keys_with_replicates": len(dups),
                               "min_n": min(ns), "max_n": max(ns)}
                              if dups else {"n_keys_with_replicates": 0})
    if dups:
        plotting["warnings"].append(
            f"duplicate_keys: {len(dups)} keys have multiple rows ({n_range_text((min(ns), max(ns)))} "
            f"replicates); chart_build.py will fail unless the spec sets 'aggregate' explicitly")

    # --- missing categories / series gaps ---
    expected = [c.strip() for c in (args.expected_categories or "").split(",") if c.strip()]
    cat_field = {"heatmap": args.col}.get(chart, args.x)
    cats = []
    for r in rows:
        v = str(r.get(cat_field, "")).strip()
        if v not in cats:
            cats.append(v)
    if expected:
        absent = [c for c in expected if c not in cats]
        extra = [c for c in cats if c not in expected]
        plotting["expected_categories"] = expected
        plotting["expected_categories_missing"] = absent
        plotting["unexpected_categories"] = extra
        if absent:
            plotting["warnings"].append(
                f"missing_category: expected categories {absent} absent from column '{cat_field}'")
        if extra:
            plotting["warnings"].append(
                f"categories {extra} in column '{cat_field}' are not in --expected-categories")
    if chart in ("bar", "grouped_bar") and args.series:
        series_names = []
        for r in rows:
            v = str(r[args.series]).strip()
            if v not in series_names:
                series_names.append(v)
        gaps = [{"series": s, "missing_category": c}
                for s in series_names for c in (expected or cats)
                if (s, c) not in {(str(r[args.series]).strip(), str(r[args.x]).strip())
                                  for r in rows}]
        plotting["series_category_gaps"] = gaps
        if gaps:
            plotting["warnings"].append(
                f"series gaps: {len(gaps)} (series, category) combinations have no rows, "
                f"e.g. {gaps[:5]}; the chart will show empty slots, confirm they are truly absent")
    if chart == "heatmap":
        rnames, cnames = [], []
        for r in rows:
            for lst, f in ((rnames, args.row), (cnames, args.col)):
                v = str(r[f]).strip()
                if v not in lst:
                    lst.append(v)
        present = {(str(r[args.row]).strip(), str(r[args.col]).strip()) for r in rows}
        gaps = [{"row": a, "col": b} for a in rnames for b in cnames if (a, b) not in present]
        plotting["missing_cells"] = gaps
        if gaps:
            plotting["warnings"].append(
                f"missing cells: {len(gaps)} (row, col) combinations have no rows, e.g. {gaps[:5]}; "
                f"they will render as masked/empty cells")

    # --- ignored extra numeric columns ---
    used_cols = set(used.values())
    ignored = [c for c in cols
               if c not in used_cols and report["columns"].get(c, {}).get("type") == "numeric"]
    plotting["ignored_numeric_columns"] = ignored
    if ignored:
        plotting["warnings"].append(
            f"numeric column(s) {ignored} are not referenced by --x/--y/--series/--row/--col/"
            f"--value/--error and will be ignored by this chart; confirm they are not needed")

    # --- error-column consistency ---
    err_consistent = True
    if args.error:
        ecol = args.error
        einfo = {"column": ecol, "measure_hint": error_measure_name(ecol)}
        bad = [i + 1 for i, r in enumerate(rows)
               if str(r.get(ecol, "")).strip() != "" and not is_number(r[ecol])]
        miss = [i + 1 for i, r in enumerate(rows) if str(r.get(ecol, "")).strip() == ""]
        einfo["non_numeric_rows"] = bad[:20]
        einfo["missing_rows"] = miss[:20]
        if bad:
            plotting["warnings"].append(
                f"error column '{ecol}' has non-numeric values at data rows {bad[:10]}")
        inconsistent = []
        for d in dups:
            vals = {str(rows[rn - 1].get(ecol, "")).strip() for rn in d["rows"]}
            vals.discard("")
            if len(vals) > 1:
                inconsistent.append({"key": d["key"], "values": sorted(vals), "rows": d["rows"]})
        einfo["consistent_within_duplicate_keys"] = not inconsistent
        einfo["inconsistent_keys"] = inconsistent
        err_consistent = not inconsistent
        if inconsistent:
            plotting["warnings"].append(
                f"error column '{ecol}' has different values within {len(inconsistent)} duplicate "
                f"keys, e.g. {inconsistent[:3]}; chart_build.py refuses such input -- precompute "
                f"one error per group")
        plotting["error_check"] = einfo

    # --- recommendation ---
    if dups:
        rec, reason, note = recommend_for_duplicates(
            chart, dups, min(ns), max(ns), args.error, err_consistent)
    elif chart == "box":
        rec, reason, note = {}, ("a box plot summarizes the full per-category distribution; "
                                 "no aggregation is applied to the values"), None
    else:
        rec, reason, note = {}, ("no duplicate keys: every plotted key maps to exactly one row, "
                                 "so no aggregation is needed or applied"), None
    plotting["recommended_spec_fields"] = rec
    plotting["recommendation_reason"] = reason
    plotting["figure_note"] = note
    report["plotting"] = plotting
    report["warnings"].extend(plotting["warnings"])


def main():
    ap = argparse.ArgumentParser(description="Profile a source data table (pre-plot gate).")
    ap.add_argument("--data", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--chart", default=None,
                    help="optional plotting context: bar|grouped_bar|line|scatter|box|heatmap")
    ap.add_argument("--x", default=None)
    ap.add_argument("--y", default=None)
    ap.add_argument("--series", default=None)
    ap.add_argument("--row", default=None, help="heatmap row column")
    ap.add_argument("--col", default=None, help="heatmap col column")
    ap.add_argument("--value", default=None, help="heatmap value column")
    ap.add_argument("--error", default=None, help="precomputed error column (e.g. SEM)")
    ap.add_argument("--expected-categories", default=None,
                    help="comma-separated expected categories for the x (or heatmap col) axis")
    args = ap.parse_args()

    delim = sniff_delimiter(args.data)
    with open(args.data, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh, delimiter=delim))
    if not rows:
        raise SystemExit("ERROR: data table is empty")
    cols = list(rows[0].keys())

    report = {"file": args.data, "delimiter": "\\t" if delim == "\t" else delim,
              "n_rows": len(rows), "columns": {}, "warnings": []}
    for c in cols:
        vals = [r.get(c, "") for r in rows]
        missing = [i + 1 for i, v in enumerate(vals) if str(v).strip() == ""]
        numeric = [float(str(v).strip()) for i, v in enumerate(vals)
                   if str(v).strip() != "" and is_number(v)]
        nonnum = [str(v) for v in vals if str(v).strip() != "" and not is_number(v)]
        ctype = "numeric" if numeric and not nonnum else ("mixed" if numeric else "text")
        entry = {"type": ctype, "n_missing": len(missing),
                 "missing_rows": missing[:20],
                 "unit_hint": unit_hint(c),
                 "has_cjk": any(has_cjk(v) for v in vals)}
        if numeric:
            pos = [abs(v) for v in numeric if v != 0]
            entry.update({"min": min(numeric), "max": max(numeric),
                          "mean": sum(numeric) / len(numeric),
                          "n_negative": sum(1 for v in numeric if v < 0)})
            if pos:
                om = math.log10(max(pos) / min(pos)) if min(pos) > 0 else 0
                entry["orders_of_magnitude"] = round(om, 2)
                if om >= 3:
                    report["warnings"].append(
                        f"column '{c}' spans {om:.1f} orders of magnitude; "
                        f"use a log axis or scientific notation and say so on the axis")
        if nonnum:
            uniq = sorted(set(nonnum))
            entry["n_unique"] = len(uniq)
            entry["max_label_len"] = max(len(u) for u in uniq)
            entry["examples"] = uniq[:8]
            if entry["max_label_len"] > 24:
                report["warnings"].append(
                    f"column '{c}' has labels up to {entry['max_label_len']} chars; "
                    f"expect tick-label overflow, plan rotation/abbreviation")
        if ctype == "mixed":
            bad = [i + 1 for i, v in enumerate(vals)
                   if str(v).strip() != "" and not is_number(v)]
            report["warnings"].append(
                f"column '{c}' is mixed numeric/text; non-numeric at data rows {bad[:10]}")
        report["columns"][c] = entry

    if args.chart or any((args.x, args.y, args.series, args.row, args.col,
                          args.value, args.error, args.expected_categories)):
        if not args.chart:
            raise SystemExit("ERROR: plotting-context flags (--x/--y/...) require --chart")
        add_plotting_context(rows, cols, args, report)

    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    for w in report["warnings"]:
        print(f"WARN: {w}", file=sys.stderr)
    plotting = report.get("plotting")
    if plotting:
        print(f"RECOMMEND: {json.dumps(plotting['recommended_spec_fields'], ensure_ascii=False)} "
              f"-- {plotting['recommendation_reason']}", file=sys.stderr)
        if plotting.get("figure_note"):
            print(f"FIGURE_NOTE: {plotting['figure_note']}", file=sys.stderr)
    summary = {"file": args.data, "rows": len(rows), "columns": len(cols),
               "n_warnings": len(report["warnings"])}
    if plotting:
        summary["plotting"] = {"chart": plotting["chart"], "n_keys": plotting["n_keys"],
                               "n_duplicate_keys": len(plotting["duplicates"]),
                               "recommended_spec_fields": plotting["recommended_spec_fields"],
                               "figure_note": plotting["figure_note"]}
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
