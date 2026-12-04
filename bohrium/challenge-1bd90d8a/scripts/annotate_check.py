#!/usr/bin/env python3
"""annotate_check.py -- validate chart annotations against the source data.

Part of the sci-chart-studio skill. Pure stdlib + fontconfig (fc-list) when present.

Six checkpoints (references/annotation-checklist.md): entity naming, axis/unit/magnitude,
legend-series match, error/significance consistency, sample-size consistency, CJK font
coverage, plus label-overflow warning. Reads the SAME spec and data the builder used and
the builder's mapping.json; writes a pass/warn/fail report. Exit 0 ok, 2 on fail.
"""
import argparse
import csv
import json
import math
import os
import re
import shutil
import subprocess
import sys

from delivery_policy import delivery_fields

UNIT_RE = re.compile(r"[(\[（][^)\]）]{1,20}[)\]）]")


def load_rows(path):
    with open(path, encoding="utf-8-sig") as fh:
        head = fh.read(4096)
    delim = "\t" if "\t" in head.splitlines()[0] else ","
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh, delimiter=delim))


def has_cjk(s):
    return any(ord(c) > 0x2E7F for c in (s or ""))


def cjk_font_available():
    if not shutil.which("fc-list"):
        return None  # cannot determine
    try:
        out = subprocess.run(["fc-list", ":lang=zh", "family"],
                             capture_output=True, text=True, timeout=30).stdout
        return bool(out.strip())
    except (OSError, subprocess.TimeoutExpired):
        return None


def main():
    ap = argparse.ArgumentParser(description="Validate chart annotations against source data.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--data-dir", default=".")
    ap.add_argument("--mapping", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 when delivery-blocking layout issues exist")
    args = ap.parse_args()

    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    with open(args.mapping, encoding="utf-8") as fh:
        mapping = json.load(fh)

    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    panels = spec.get("panels") or [spec.get("panel", {})]
    map_panels = {p.get("label"): p for p in mapping.get("panels", [])}

    # ---- per-panel data-driven checks ----
    for panel in panels:
        tag = f"panel {panel.get('label', '?')}"
        data_path = os.path.join(args.data_dir, panel.get("data", ""))
        if not os.path.exists(data_path):
            add(f"{tag}: data_file", "fail", f"missing {data_path}")
            continue
        rows = load_rows(data_path)
        cols = set(rows[0].keys())
        pm = map_panels.get(panel.get("label")) or {}

        # 1. entity naming: every series legend string must exist verbatim in the data
        scol = panel.get("series")
        if scol and scol in cols:
            data_series = {r[scol] for r in rows}
            mapped = {s.get("legend") for s in pm.get("series", [])}
            bad = mapped - data_series
            add(f"{tag}: entity_naming",
                "pass" if not bad else "fail",
                "legend strings match source column verbatim"
                if not bad else f"legend entries NOT in source '{scol}': {sorted(bad)}")
        # category labels for bar/box
        if panel.get("chart") in ("bar", "grouped_bar", "box") and panel.get("x") in cols:
            data_cats = {r[panel["x"]] for r in rows}
            mapped_rows = set()
            for s in pm.get("series", []):
                mapped_rows.update(s.get("data_rows", []))
            add(f"{tag}: row_coverage",
                "pass" if mapped_rows else "warn",
                f"{len(mapped_rows)} source row(s) mapped to glyphs"
                if mapped_rows else "no row-level mapping found")

        # 2. axis labels carry units (heuristic: parenthesised unit in label)
        for axis in ("x_label", "y_label"):
            lbl = panel.get(axis)
            if lbl:
                ok = bool(UNIT_RE.search(lbl))
                add(f"{tag}: {axis}_unit", "pass" if ok else "warn",
                    f"'{lbl}' " + ("carries a unit" if ok
                                   else "has no visible unit; add one if the quantity has units"))

        # 3. legend-series match (builder already enforces; re-verify from mapping)
        if scol and scol in cols:
            data_series = []
            for r in rows:
                if r[scol] not in data_series:
                    data_series.append(r[scol])
            mapped = [s.get("legend") for s in pm.get("series", [])]
            add(f"{tag}: legend_series_match",
                "pass" if sorted(mapped) == sorted(data_series) else "fail",
                f"legend {sorted(mapped)} vs data series {sorted(data_series)}")

        # 4. error / significance consistency
        ecol = panel.get("error")
        if ecol:
            if ecol not in cols:
                add(f"{tag}: error_column", "fail",
                    f"error column '{ecol}' not in source {sorted(cols)}")
            else:
                neg = [i + 1 for i, r in enumerate(rows)
                       if r.get(ecol, "").strip() and float(r[ecol]) < 0]
                add(f"{tag}: error_column",
                    "pass" if not neg else "warn",
                    f"error column '{ecol}' present" + ("" if not neg else
                    f"; negative error values at rows {neg[:10]} -- check what this column means"))
        for sig in panel.get("significance", []):
            cats = {r[panel["x"]] for r in rows} if panel.get("x") in cols else set()
            ok = sig.get("x1") in cats and sig.get("x2") in cats
            add(f"{tag}: significance", "pass" if ok else "fail",
                f"{sig} " + ("categories exist in source" if ok else
                             "references categories absent from source data"))

        # 5. sample size consistency
        n_note = panel.get("n_note")
        if n_note and panel.get("chart") in ("bar", "grouped_bar", "box"):
            m = re.search(r"(\d+)", n_note)
            if m and panel.get("x") in cols:
                declared = int(m.group(1))
                counts = {}
                for r in rows:
                    key = (r[panel["x"]], r.get(scol, "")) if scol else (r[panel["x"]],)
                    counts[key] = counts.get(key, 0) + 1
                mism = {k: v for k, v in counts.items() if v != declared}
                add(f"{tag}: sample_size",
                    "pass" if not mism else "warn",
                    "declared n matches per-group row counts" if not mism else
                    f"declared n={declared} but row counts differ: {dict(list(mism.items())[:5])}")

        # 6. magnitude: log axis claimed when data spans >=3 orders
        if panel.get("y") in cols:
            vals = [float(r[panel["y"]]) for r in rows
                    if r.get(panel["y"], "").strip() and re.fullmatch(r"[-\d.eE+]+", r[panel["y"]].strip())]
            pos = [abs(v) for v in vals if v]
            if pos and min(pos) > 0:
                om = math.log10(max(pos) / min(pos))
                if om >= 3 and not panel.get("log_y"):
                    add(f"{tag}: magnitude", "warn",
                        f"y spans {om:.1f} orders of magnitude but axis is linear")

    # 7. CJK font coverage for CJK labels
    text_blobs = json.dumps(spec, ensure_ascii=False)
    if has_cjk(text_blobs):
        avail = cjk_font_available()
        add("cjk_font", "pass" if avail else ("warn" if avail is False else "warn"),
            {"True": "CJK-capable font present", "False":
             "NO CJK font found by fc-list: Chinese labels will render as boxes; "
             "install a CJK font or switch labels to English and record the choice"}.get(str(avail),
             "fc-list unavailable; manually confirm a CJK font before export"))

    # 8. Label length is advisory only. Length alone is not clipping evidence;
    # delivery_policy deliberately does not map label_length/long_labels to overflow.
    long_lbl = []
    for panel in panels:
        for k in ("x_label", "y_label", "title"):
            if len(str(panel.get(k, ""))) > 40:
                long_lbl.append(f"{panel.get('label', '?')}.{k}")
    add("label_length", "pass" if not long_lbl else "warn",
        "all labels <= 40 chars" if not long_lbl else f"long labels: {long_lbl}")

    report = {"spec": args.spec,
              "status": ("fail" if any(c["status"] == "fail" for c in checks) else
                         "ok_with_warnings" if any(c["status"] == "warn" for c in checks) else "ok"),
              "checks": checks}
    report.update(delivery_fields(checks))
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    for c in checks:
        if c["status"] != "pass":
            print(f"{c['status'].upper()}: {c['name']}: {c['detail']}", file=sys.stderr)
    layout_blocked = args.strict_layout and bool(report["delivery_errors"])
    print(json.dumps({"status": "layout_blocked" if layout_blocked else report["status"],
                      "layout_status": report["layout_status"],
                      "n_delivery_errors": len(report["delivery_errors"]),
                      "n_fail": sum(c["status"] == "fail" for c in checks),
                      "n_warn": sum(c["status"] == "warn" for c in checks)},
                     ensure_ascii=False))
    sys.exit(2 if report["status"] == "fail" or layout_blocked else 0)


if __name__ == "__main__":
    main()
