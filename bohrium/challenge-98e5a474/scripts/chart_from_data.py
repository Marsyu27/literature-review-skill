#!/usr/bin/env python3
"""chart_from_data.py -- render a chart strictly from an actual data table.

Part of the sci-schematic-studio skill. Requires matplotlib (scientific-python).

Legend entries are derived ONLY from the data table's real series/categories, never
from free text. Outputs: editable-text SVG, PDF, high-DPI PNG, and a mapping JSON
that ties every legend item back to its data column/category, color and source file.
Re-running after a data edit regenerates a synchronized figure.

chart_spec JSON:
{
  "chart": "bar | grouped_bar | line | scatter",
  "x": "column name for x / categories",
  "y": "column name"  or ["col1", "col2"]  (multiple y columns => series),
  "series": "column whose distinct values define series (grouped_bar/line/scatter)",
  "x_label": "Time (h)", "y_label": "Concentration (nM)", "title": "optional",
  "colors": {"seriesName": "#4C78A8"},        # optional; count must match series count
  "palette": ["#4C78A8", "#F58518", ...],      # optional fallback palette
  "figsize": [3.5, 2.6],                        # inches; match target journal column width
  "font": "Arial",                              # falls back with a recorded warning
  "dpi": 600,
  "source": {"file": "data.csv", "note": "Table 2 of source paper"}
}
"""
import argparse
import csv
import json
import sys

DEFAULT_PALETTE = ["#4C78A8", "#F58518", "#54A24B", "#E45756", "#72B7B2",
                   "#EECA3B", "#B279A2", "#FF9DA6", "#9D755D", "#BAB0AC"]


def load_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def to_float(v, where):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        raise SystemExit(f"ERROR: non-numeric value {v!r} at {where}; "
                         f"this skill plots only values present in the data table.")


def main():
    ap = argparse.ArgumentParser(description="Chart from an actual data table with ledger-grade mapping.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--data", required=True, help="CSV data table (the factual basis)")
    ap.add_argument("--out-prefix", required=True)
    args = ap.parse_args()

    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    rows = load_rows(args.data)
    if not rows:
        raise SystemExit("ERROR: data table is empty")
    cols = set(rows[0].keys())

    chart = spec.get("chart", "bar")
    xcol = spec.get("x")
    ycols = spec.get("y")
    scol = spec.get("series")
    if isinstance(ycols, str):
        ycols = [ycols]
    for c in ([xcol] if xcol else []) + (ycols or []) + ([scol] if scol else []):
        if c and c not in cols:
            raise SystemExit(f"ERROR: column '{c}' not in data table columns {sorted(cols)}")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    warnings = []
    font = spec.get("font", "Arial")
    available = {f.name for f in font_manager.fontManager.ttflist}
    if font not in available:
        fallback = "DejaVu Sans"
        warnings.append(f"font '{font}' not installed; fell back to '{fallback}' "
                        f"(recorded; declare target font in the SVG/PDF metadata notes)")
        font = fallback
    matplotlib.rcParams.update({
        "font.family": font,
        "svg.fonttype": "none",      # keep text editable in SVG
        "pdf.fonttype": 42,          # embed TrueType in PDF
        "axes.linewidth": 0.8,
        "lines.linewidth": 1.5,
        "font.size": 9,
    })

    figsize = tuple(spec.get("figsize", [3.5, 2.6]))
    fig, ax = plt.subplots(figsize=figsize)

    # ---- determine series strictly from data ----
    mapping = {"chart": chart, "data_file": args.data, "series": [], "warnings": warnings}
    if scol:
        series_names = []
        for r in rows:
            v = r[scol]
            if v not in series_names:
                series_names.append(v)
        groups = {s: [r for r in rows if r[scol] == s] for s in series_names}
    else:
        series_names = ycols or ["value"]
        groups = {s: rows for s in series_names}

    # ---- colors: spec colors must cover every series exactly ----
    colors = {}
    spec_colors = spec.get("colors") or {}
    if spec_colors:
        missing = [s for s in series_names if s not in spec_colors]
        extra = [c for c in spec_colors if c not in series_names]
        if missing or extra:
            raise SystemExit(f"ERROR: color map mismatch vs data series. "
                             f"missing={missing} extra={extra}. Legend must match data exactly.")
        colors = dict(spec_colors)
    else:
        palette = spec.get("palette") or DEFAULT_PALETTE
        if len(series_names) > len(palette):
            raise SystemExit("ERROR: more data series than palette colors; supply 'colors' explicitly.")
        colors = {s: palette[i] for i, s in enumerate(series_names)}

    x_label = spec.get("x_label", xcol or "")
    y_label = spec.get("y_label", (ycols[0] if ycols else ""))

    if chart in ("bar", "grouped_bar"):
        cats = []
        for r in rows:
            if r[xcol] not in cats:
                cats.append(r[xcol])
        n_g, n_s = len(cats), len(series_names)
        width = 0.8 / n_s
        for si, s in enumerate(series_names):
            ys, xs = [], []
            for ci, c in enumerate(cats):
                row = next((r for r in groups[s] if r[xcol] == c), None)
                if row is None:
                    continue
                xs.append(ci + (si - (n_s - 1) / 2.0) * width)
                ys.append(to_float(row[ycols[0]], f"{s}/{c}"))
            ax.bar(xs, ys, width=width * 0.92, label=s, color=colors[s],
                   edgecolor="black", linewidth=0.5)
            mapping["series"].append({"legend": s, "data_columns": [xcol, ycols[0]],
                                      "color": colors[s], "n_points": len(ys)})
        ax.set_xticks(range(n_g))
        ax.set_xticklabels(cats)
    elif chart in ("line", "scatter"):
        for s in series_names:
            grp = groups[s]
            xs = [to_float(r[xcol], f"{s}/x") for r in grp]
            ys = [to_float(r[ycols[0]], f"{s}/y") for r in grp]
            if chart == "line":
                order = sorted(range(len(xs)), key=lambda i: xs[i])
                xs = [xs[i] for i in order]
                ys = [ys[i] for i in order]
                ax.plot(xs, ys, marker="o", markersize=4, label=s, color=colors[s])
            else:
                ax.scatter(xs, ys, s=22, label=s, color=colors[s],
                           edgecolor="black", linewidth=0.4, zorder=3)
            mapping["series"].append({"legend": s, "data_columns": [xcol, ycols[0]],
                                      "color": colors[s], "n_points": len(xs)})
    else:
        raise SystemExit(f"ERROR: unsupported chart type '{chart}'")

    ax.set_xlabel(x_label)
    ax.set_ylabel(y_label)
    if spec.get("title"):
        ax.set_title(spec["title"], fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()

    stem = args.out_prefix
    dpi = int(spec.get("dpi", 600))
    fig.savefig(stem + ".svg")                      # editable text (svg.fonttype=none)
    fig.savefig(stem + ".pdf")                      # TrueType embedded
    fig.savefig(stem + ".png", dpi=dpi)

    mapping["axes"] = {"x_label": x_label, "y_label": y_label}
    if spec.get("source"):
        mapping["source"] = spec["source"]
    with open(stem + ".mapping.json", "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, ensure_ascii=False, indent=2)
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    print(f"OK: wrote {stem}.svg/.pdf/.png + mapping.json "
          f"({len(series_names)} series, legend from data only)")


if __name__ == "__main__":
    main()
