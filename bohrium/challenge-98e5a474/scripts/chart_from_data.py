#!/usr/bin/env python3
"""chart_from_data.py -- render a chart strictly from an actual data table.

Part of the sci-schematic-studio skill. Requires matplotlib (scientific-python).

Legend entries are derived ONLY from the data table's real series/categories, never
from free text. Outputs: editable-text SVG, PDF, high-DPI PNG, and a mapping JSON
that ties every legend item back to its data column/category, color and source file.
Re-running after a data edit regenerates a synchronized figure.

Data integrity (v1.6): duplicate (x, series) keys are an ERROR unless "aggregate" is
explicitly one of mean/sum/median/min/max/first; "categories" lists expected categories,
and missing/unexpected categories, per-series gaps and ignored extra y columns all
produce explicit warnings. Data-quality details go into the mapping JSON.

CJK handling: when labels or table content contain CJK characters, available CJK fonts
(Noto Sans CJK SC/JP, Source Han Sans, WenQuanYi, SimHei, Microsoft YaHei, in this
preference order) are put at the head of font.family and axes.unicode_minus is disabled;
if none is available a "cjk_font_missing" warning is recorded in the mapping JSON.

chart_spec JSON:
{
  "chart": "bar | grouped_bar | line | scatter",
  "x": "column name for x / categories",
  "y": "column name"  or ["col1", "col2"]  (multiple y columns => series),
  "series": "column whose distinct values define series (grouped_bar/line/scatter)",
  "x_label": "Time (h)", "y_label": "Concentration (nM)", "title": "optional",
  "colors": {"seriesName": "#4C78A8"},        # optional; count must match series count
  "categories": ["expected", "x", "values"],  # optional; missing/extra categories warned
  "aggregate": "mean",                        # required when duplicate (x, series) keys exist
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
import re
import sys

from delivery_policy import delivery_fields
from reproducibility import file_record, make_fingerprint, write_fingerprint

CHART_BUILDER_VERSION = "1.7.0"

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


CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿　-〿＀-￯]")
CJK_FONT_PREFERENCE = ["Noto Sans CJK SC", "Noto Sans CJK JP", "Source Han Sans SC",
                       "Source Han Sans", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
                       "SimHei", "Microsoft YaHei"]


def select_cjk_fonts(available):
    return [name for name in CJK_FONT_PREFERENCE if name in available]


def configure_cjk_fonts(text, available, rc, warnings):
    """Detect CJK in chart labels/data; prefer real CJK fonts over DejaVu (which has
    no CJK glyphs), disable unicode minus. Explicit cjk_font_missing warning when no
    CJK font exists -- never leave only a vague main-font warning."""
    if not CJK_RE.search(text):
        return
    rc["axes.unicode_minus"] = False
    cjk_fonts = select_cjk_fonts(available)
    if cjk_fonts:
        base = rc.get("font.family", "DejaVu Sans")
        rc["font.family"] = cjk_fonts + [base]
    else:
        warnings.append(
            "cjk_font_missing: CJK characters detected in chart labels/data but none of "
            + ", ".join(CJK_FONT_PREFERENCE) + " is available; exported glyphs may render "
            "as boxes. Install Noto Sans CJK SC (or another listed font) and rerun.")


AGGREGATES = ("mean", "sum", "median", "min", "max", "first")


def aggregate_values(vals, method):
    if method == "mean":
        return sum(vals) / len(vals)
    if method == "sum":
        return sum(vals)
    if method == "median":
        ordered = sorted(vals)
        mid = len(ordered) // 2
        return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0
    if method == "min":
        return min(vals)
    if method == "max":
        return max(vals)
    return vals[0]  # explicit "first"


def build_fingerprint(spec, spec_path, data_path, out_path, ledger, ledger_path,
                      asset_paths, requested_font, rc, layout, renderer):
    """Bind canonical spec/ledger, exact CSV/assets, actual fonts and renderer."""
    inputs = [file_record(spec_path, "spec", spec),
              file_record(data_path, "data")]
    if ledger_path:
        inputs.append(file_record(ledger_path, "ledger", ledger))
    inputs.extend(file_record(path, "asset") for path in asset_paths)
    style = {"default_palette": DEFAULT_PALETTE, "rcParams": rc}
    font = {"requested_family": requested_font, "actual_family": rc["font.family"],
            "parameters": {"svg.fonttype": rc["svg.fonttype"],
                           "pdf.fonttype": rc["pdf.fonttype"],
                           "font.size": rc["font.size"]}}
    payload = make_fingerprint(
        "chart_from_data.py", CHART_BUILDER_VERSION, renderer,
        {"spec": spec, "ledger": ledger, "layout": layout, "style": style},
        inputs, font,
        {"output_formats": ["svg", "pdf", "png"], "png_dpi": layout["dpi"]})
    return write_fingerprint(out_path, payload)


def check_text_canvas(fig, warnings):
    """Detect rendered text whose bounding box actually leaves the figure canvas."""
    from matplotlib.text import Text
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    width, height = fig.bbox.width, fig.bbox.height
    for artist in fig.findobj(match=Text):
        if not artist.get_visible() or not artist.get_text():
            continue
        # Automatic ticks beyond the view interval are culled by Matplotlib and
        # must not be mistaken for delivered out-of-canvas text.
        outside_tick = False
        for ax in fig.axes:
            if artist in ax.get_xticklabels():
                lo, hi = sorted(ax.get_xlim())
                outside_tick = not lo <= artist.get_position()[0] <= hi
            if artist in ax.get_yticklabels():
                lo, hi = sorted(ax.get_ylim())
                outside_tick = not lo <= artist.get_position()[1] <= hi
        if outside_tick:
            continue
        try:
            box = artist.get_window_extent(renderer=renderer)
        except (RuntimeError, ValueError):
            continue
        if box.x0 < -1 or box.y0 < -1 or box.x1 > width + 1 or box.y1 > height + 1:
            sample = artist.get_text().replace("\n", " ")[:60]
            warnings.append(f"canvas_out_of_bounds: text '{sample}' extends outside "
                            f"the canvas (bbox {box.x0:.1f},{box.y0:.1f}.."
                            f"{box.x1:.1f},{box.y1:.1f}; canvas {width:.1f}x{height:.1f})")


def main():
    ap = argparse.ArgumentParser(description="Chart from an actual data table with ledger-grade mapping.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--data", required=True, help="CSV data table (the factual basis)")
    ap.add_argument("--ledger", default=None,
                    help="optional ledger JSON to bind into the reproducibility fingerprint")
    ap.add_argument("--asset", action="append", default=[],
                    help="optional source image/asset path; repeat to hash each exact file")
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 after writing outputs if delivery-blocking layout issues exist")
    args = ap.parse_args()

    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    ledger = None
    if args.ledger:
        with open(args.ledger, encoding="utf-8") as fh:
            ledger = json.load(fh)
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
    requested_font = spec.get("font", "Arial")
    font = requested_font
    available = {f.name for f in font_manager.fontManager.ttflist}
    if font not in available:
        fallback = "DejaVu Sans"
        warnings.append(f"font '{font}' not installed; fell back to '{fallback}' "
                        f"(recorded; declare target font in the SVG/PDF metadata notes)")
        font = fallback
    rc = {
        "font.family": font,
        "svg.fonttype": "none",      # keep text editable in SVG
        "svg.hashsalt": "bohr-reproducibility-v1",
        "pdf.fonttype": 42,          # embed TrueType in PDF
        "axes.linewidth": 0.8,
        "lines.linewidth": 1.5,
        "font.size": 9,
    }
    # CJK glyph support must be based on the actual labels and table content
    label_text = json.dumps(spec, ensure_ascii=False)
    with open(args.data, encoding="utf-8") as fh:
        label_text += "\n" + fh.read()
    configure_cjk_fonts(label_text, available, rc, warnings)
    matplotlib.rcParams.update(rc)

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

    # ---- data integrity: no silently dropped rows/categories/columns ----
    ycol = ycols[0] if ycols else None
    if scol and len(ycols) > 1:
        warnings.append(f"ignored_y_columns: {ycols[1:]} are not drawn because 'series' "
                        f"defines the series; use separate panels or remove 'series'")
    aggregate = spec.get("aggregate")
    if aggregate is not None and aggregate not in AGGREGATES:
        raise SystemExit(f"ERROR: aggregate must be one of {AGGREGATES}, got {aggregate!r}")
    series_x = {}
    duplicate_keys = []
    for s in series_names:
        byx = {}
        for r in groups[s]:
            xv = r.get(xcol, "") if xcol else ""
            byx.setdefault(xv, []).append(r)
        series_x[s] = byx
        for xv, rs in byx.items():
            if len(rs) > 1:
                duplicate_keys.append({"series": s, "x": xv, "n_rows": len(rs)})
    if duplicate_keys and not aggregate:
        raise SystemExit(f"ERROR: duplicate_keys: {len(duplicate_keys)} (x, series) keys have "
                         f"multiple rows, e.g. {duplicate_keys[:5]}. Refusing to drop data "
                         f"silently: set \"aggregate\" to one of {AGGREGATES} explicitly.")
    if duplicate_keys:
        warnings.append(f"duplicate_keys: {len(duplicate_keys)} duplicated (x, series) keys "
                        f"aggregated with explicit method '{aggregate}'")
    values = {}
    for s in series_names:
        for xv, rs in series_x[s].items():
            vals = [to_float(r[ycol], f"{s}/{xv}") for r in rs]
            values[(s, xv)] = aggregate_values(vals, aggregate) if len(vals) > 1 else vals[0]

    data_cats = []
    if xcol:
        for r in rows:
            if r[xcol] not in data_cats:
                data_cats.append(r[xcol])
    expected_cats = spec.get("categories")
    if expected_cats:
        missing = [c for c in expected_cats if c not in data_cats]
        extra = [c for c in data_cats if c not in expected_cats]
        if missing:
            warnings.append(f"missing_categories: expected categories absent from data: {missing}")
        if extra:
            warnings.append(f"unexpected_categories: data categories not listed in spec: {extra}")
        cats = [c for c in expected_cats if c in data_cats] + extra
    else:
        cats = data_cats
    for s in series_names:
        miss = [c for c in cats if c not in series_x[s]]
        if miss:
            warnings.append(f"missing_categories: series '{s}' has no data rows for {miss}; "
                            f"those bars/points are absent, not zero")
    mapping["data_quality"] = {"duplicate_keys": duplicate_keys, "aggregate": aggregate,
                               "ignored_y_columns": ycols[1:] if scol and len(ycols) > 1 else [],
                               "n_input_rows": len(rows)}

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
    for label_name, label in (("x_label", x_label), ("y_label", y_label),
                              ("title", spec.get("title", ""))):
        if len(str(label)) > 40:
            warnings.append(f"long_labels: {label_name} exceeds 40 characters; "
                            f"inspect the exported result and shorten or wrap if needed")

    if chart in ("bar", "grouped_bar"):
        n_g, n_s = len(cats), len(series_names)
        width = 0.8 / n_s
        for si, s in enumerate(series_names):
            ys, xs = [], []
            for ci, c in enumerate(cats):
                if (s, c) not in values:
                    continue
                xs.append(ci + (si - (n_s - 1) / 2.0) * width)
                ys.append(values[(s, c)])
            ax.bar(xs, ys, width=width * 0.92, label=s, color=colors[s],
                   edgecolor="black", linewidth=0.5)
            mapping["series"].append({"legend": s, "data_columns": [xcol, ycols[0]],
                                      "color": colors[s], "n_points": len(ys)})
        ax.set_xticks(range(n_g))
        ax.set_xticklabels(cats)
    elif chart in ("line", "scatter"):
        for s in series_names:
            pts = [(to_float(xv, f"{s}/x"), val) for (ss, xv), val in values.items() if ss == s]
            pts.sort(key=lambda p: p[0])
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            if chart == "line":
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
    check_text_canvas(fig, warnings)

    stem = args.out_prefix
    dpi = int(spec.get("dpi", 600))
    # Omit wall-clock SVG metadata and fix Matplotlib's id salt for byte reproducibility.
    fig.savefig(stem + ".svg", metadata={"Date": None})
    fig.savefig(stem + ".pdf")                      # TrueType embedded
    fig.savefig(stem + ".png", dpi=dpi)

    mapping["axes"] = {"x_label": x_label, "y_label": y_label}
    if spec.get("source"):
        mapping["source"] = spec["source"]
    layout = {"figsize": list(figsize), "dpi": dpi}
    renderer = {"name": "matplotlib", "version": matplotlib.__version__,
                "version_source": "matplotlib.__version__"}
    fp = build_fingerprint(spec, args.spec, args.data, stem + ".fingerprint.json",
                           ledger, args.ledger, args.asset, requested_font, rc,
                           layout, renderer)
    mapping["fingerprint"] = fp["fingerprint"]
    mapping.update(delivery_fields(warnings))
    with open(stem + ".mapping.json", "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, ensure_ascii=False, indent=2)
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    if args.strict_layout and mapping["delivery_errors"]:
        print(f"DELIVERY_BLOCKED: {len(mapping['delivery_errors'])} layout error(s); "
              f"see {stem}.mapping.json", file=sys.stderr)
        raise SystemExit(2)
    print(f"OK: wrote {stem}.svg/.pdf/.png + mapping.json "
          f"({len(series_names)} series, legend from data only)")


if __name__ == "__main__":
    main()
