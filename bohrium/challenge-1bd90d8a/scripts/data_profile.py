#!/usr/bin/env python3
"""data_profile.py -- profile a source data table before any plotting.

Part of the sci-chart-studio skill. Pure Python 3 stdlib (csv), no third-party deps.

Reports per column: inferred type, missing cells (with row numbers, 1-based data rows),
numeric min/max/mean, order-of-magnitude span, max label length, CJK presence, and a
unit hint parsed from the header (text in parentheses). Plot nothing before this report
agrees with the case requirements -- the table, not the task label, is the fact base.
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


def main():
    ap = argparse.ArgumentParser(description="Profile a source data table (pre-plot gate).")
    ap.add_argument("--data", required=True)
    ap.add_argument("--report", required=True)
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

    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    for w in report["warnings"]:
        print(f"WARN: {w}", file=sys.stderr)
    print(json.dumps({"file": args.data, "rows": len(rows), "columns": len(cols),
                      "n_warnings": len(report["warnings"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
