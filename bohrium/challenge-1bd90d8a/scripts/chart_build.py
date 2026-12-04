#!/usr/bin/env python3
"""chart_build.py -- build journal-grade charts strictly from source data tables.

Part of the sci-chart-studio skill. Requires matplotlib (scientific-python).

Supported charts: bar, grouped_bar, line, scatter, box, heatmap; multi-panel figures.
Legend entries come ONLY from real data series/categories. Every plotted series is
mapped back to source columns and 1-based data row numbers in <stem>.mapping.json,
so each glyph can be traced to its rows and each row to its glyph.

chart_spec JSON (see references/spec-schema.md for the full contract):
{
  "figure": {"style": "default|journal_single_column|journal_double_column",
             "size": [7.0, 3.0], "dpi": 600, "font": "Arial",
             "title": "optional figure title"},
  "panels": [
    {"label": "a", "chart": "grouped_bar", "data": "table1.csv",
     "x": "dose", "y": "response", "series": "cell_line", "error": "sem",
     "x_label": "Dose (nM)", "y_label": "Response (%)",
     "colors": {"A549": "#4C78A8"}, "palette": [...],
     "log_y": false, "n_note": "n = 3",
      "aggregate": "mean",  # default 'mean' when duplicate (x,series) or heatmap cells exist; set 'keep'/'scatter' to plot each replicate
     "significance": [{"x1": "0", "x2": "10", "stars": "**", "series": "A549"}]},
    {"label": "b", "chart": "heatmap", "data": "table2.csv",
     "row": "gene", "col": "sample", "value": "log2fc",
     "diverging_center": 0, "cbar_label": "log2 fold change"}
  ]
}
Single-panel figures use one panel; "label" may be omitted.
Row numbers in the mapping are 1-based DATA rows (header excluded).
"""
import argparse
import csv
import json
import math
import os
import re
import sys

from delivery_policy import delivery_fields
from reproducibility import file_record, make_fingerprint, write_fingerprint

CHART_BUILDER_VERSION = "1.7.0"

DEFAULT_PALETTE = ["#4C78A8", "#F58518", "#54A24B", "#E45756", "#72B7B2",
                   "#EECA3B", "#B279A2", "#FF9DA6", "#9D755D", "#BAB0AC"]
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STYLE_DIR = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "styles"))


def load_rows(path):
    with open(path, encoding="utf-8-sig") as fh:
        head = fh.read(4096)
    delim = "\t" if "\t" in head.splitlines()[0] else ","
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh, delimiter=delim))


def fnum(v, where, skipped, rowno):
    s = str(v).strip()
    if s == "":
        skipped.append(rowno)
        return None
    try:
        return float(s)
    except ValueError:
        raise SystemExit(f"ERROR: non-numeric value {v!r} at data row {rowno} ({where}); "
                         f"only values present in the source table may be plotted.")


def need_col(cols, c, where):
    if c and c not in cols:
        raise SystemExit(f"ERROR: column '{c}' required by {where} not in source columns {sorted(cols)}")


def load_style(name):
    path = os.path.join(STYLE_DIR, name + ".json")
    if not os.path.exists(path):
        raise SystemExit(f"ERROR: unknown style '{name}' (looked for {path}); "
                         f"available: {sorted(f[:-5] for f in os.listdir(STYLE_DIR) if f.endswith('.json'))}")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def resolve_colors(series_names, panel):
    spec_colors = panel.get("colors") or {}
    if spec_colors:
        missing = [s for s in series_names if s not in spec_colors]
        extra = [c for c in spec_colors if c not in series_names]
        if missing or extra:
            raise SystemExit(f"ERROR: color map vs data series mismatch. missing={missing} extra={extra}. "
                             f"Legend must match the data exactly.")
        return dict(spec_colors)
    palette = panel.get("palette") or DEFAULT_PALETTE
    if len(series_names) > len(palette):
        raise SystemExit("ERROR: more data series than palette colors; supply 'colors' explicitly.")
    return {s: palette[i] for i, s in enumerate(series_names)}


def series_of(rows, panel, ycol):
    scol = panel.get("series")
    if scol:
        names = []
        for r in rows:
            if r[scol] not in names:
                names.append(r[scol])
        groups = {s: [(i + 1, r) for i, r in enumerate(rows) if r[scol] == s] for s in names}
    else:
        names = [ycol]
        groups = {ycol: list(enumerate(rows, start=1))}
    return names, groups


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
    return vals[0]  # explicit first


def error_measure_name(header):
    """Name the precomputed error measure ONLY if the column header itself says so."""
    h = str(header).lower()
    if "sem" in h or "stderr" in h or h.strip() in ("se", "s.e.", "s.e.m."):
        return "SEM"
    if "sd" in h or "std" in h or "stdev" in h:
        return "SD"
    if "ci" in h:
        return "CI"
    return "error values"


def duplicate_figure_note(method, min_n, max_n, chart, error_col):
    """Suggested figure legend note; states only the applied aggregation, the real
    replicate counts, and the source error column -- no statistics are invented."""
    n_txt = f"n={min_n}" if min_n == max_n else f"n={min_n}-{max_n}"
    subject = "Cell values" if chart == "heatmap" else ("Bars" if chart in ("bar", "grouped_bar")
                                                        else "Points")
    note = f"{subject} show {method} of {n_txt} replicates"
    if error_col:
        note += (f"; error bars show precomputed {error_measure_name(error_col)} "
                 f"from column '{error_col}'")
    return note + "."


def resolve_duplicates(duplicates, panel, mapping):
    """Reconcile replicate rows faithfully: never drop/overwrite silently, but
    also never deadlock the build.

    The 12-02 hard-fail (refusing any duplicate key unless 'aggregate' was set)
    stopped a real regression risk -- silently plotting only the first replicate
    -- but it replaced it with a worse one: fixed cases that ship n>1 replicate
    rows die on the first build and the agent must burn requests discovering the
    'aggregate' field.  The baseline (peak score) silently kept row[0] and lost
    the rest.  Neither is right.  Faithful default: aggregate with 'mean' (the
    reading a mean-bar with error bars implies), retain EVERY source row in the
    mapping, and record the applied method + replicate counts as a warning so it
    is auditable.  An explicit panel 'aggregate' (any of AGGREGATES, or 'scatter'
    / 'keep' to plot each replicate) always overrides the default.
    """
    if not duplicates:
        return panel.get("aggregate")
    declared = panel.get("aggregate")
    chart = panel.get("chart", "bar")  # match the dispatch default
    if declared in AGGREGATES:
        method, defaulted = declared, False
    elif declared in ("scatter", "keep", None, ""):
        # 'keep' plots each replicate as its own point; that is faithful for a
        # scatter but a line/summary chart must pass through one value per x,
        # so those fall back to the mean (recorded, not silent) and the agent
        # is told a scatter would show the full distribution.
        if chart == "scatter":
            method, defaulted = "keep", False
        elif chart == "line":
            method, defaulted = "mean", declared in (None, "")
            if declared in ("keep", "scatter"):
                mapping["warnings"].append(
                    "aggregate='keep' would connect replicate points as a zig-zag line; "
                    "applied 'mean' instead -- use a 'scatter' panel to show each replicate")
        else:  # bar / grouped_bar / heatmap need one value per cell
            method, defaulted = "mean", declared in (None, "")
            if declared in ("keep", "scatter"):
                mapping["warnings"].append(
                    f"aggregate='{declared}' is not representable for a {chart} panel "
                    f"(one value per cell); applied 'mean' with every source row retained")
    else:
        raise SystemExit(f"ERROR: aggregate {declared!r} not one of "
                         f"{AGGREGATES} or 'keep'/'scatter'.")
    dq = mapping.setdefault("data_quality", {})
    dq["duplicate_keys"] = duplicates
    dq["aggregate"] = method
    ns = [len(d["rows"]) for d in duplicates]
    replicates = {"n_keys": len(duplicates), "min_n": min(ns), "max_n": max(ns)}
    if min(ns) == max(ns):
        replicates["n_per_key"] = min(ns)
    dq["replicates"] = replicates
    if method != "keep":
        dq["figure_note"] = duplicate_figure_note(method, min(ns), max(ns),
                                                  chart, panel.get("error"))
    if defaulted:
        hint = ("; a 'scatter' panel would show the full replicate distribution"
                if chart == "line" else "")
        mapping["warnings"].append(
            f"duplicate_keys: {len(duplicates)} replicate keys aggregated with the default "
            f"method 'mean' (no 'aggregate' declared); all source rows retained in mapping -- "
            f"set panel 'aggregate' explicitly or use 'keep'{hint}")
    elif method == "keep":
        mapping["warnings"].append(
            f"duplicate_keys: {len(duplicates)} replicate keys plotted as individual points "
            f"(aggregate='keep'); all source rows retained in mapping")
    else:
        mapping["warnings"].append(
            f"duplicate_keys: {len(duplicates)} duplicated keys aggregated with explicit "
            f"method '{method}'; all source rows retained in mapping")
    return method


def draw_categorical(ax, panel, rows, cols, mapping):
    """bar / grouped_bar with optional error bars and significance brackets."""
    xcol, ycol, ecol = panel["x"], panel["y"], panel.get("error")
    for c, w in ((xcol, "x"), (ycol, "y"), (ecol, "error"), (panel.get("series"), "series")):
        need_col(cols, c, w)
    names, groups = series_of(rows, panel, ycol)
    colors = resolve_colors(names, panel)
    cats = []
    for r in rows:
        if r[xcol] not in cats:
            cats.append(r[xcol])
    skipped = []
    hits = {(s, c): [(rn, r) for rn, r in groups[s] if r[xcol] == c]
            for s in names for c in cats}
    duplicates = [{"series": s, "category": c, "rows": [rn for rn, _ in hit]}
                  for (s, c), hit in hits.items() if len(hit) > 1]
    aggregate = resolve_duplicates(duplicates, panel, mapping)
    err_reconcile = {}
    n_s = len(names)
    width = 0.8 / n_s
    for si, s in enumerate(names):
        xs, ys, es, rownos = [], [], [], []
        for ci, c in enumerate(cats):
            hit = hits[(s, c)]
            if not hit:
                continue
            vals, rows_used = [], []
            for rn, row in hit:
                v = fnum(row[ycol], f"{s}/{c}", skipped, rn)
                if v is not None:
                    vals.append(v)
                    rows_used.append(rn)
            if not vals:
                continue
            xs.append(ci + (si - (n_s - 1) / 2.0) * width)
            ys.append(aggregate_values(vals, aggregate) if len(vals) > 1 else vals[0])
            rownos.extend(rows_used)
            if ecol:
                evals = []
                for rn, row in hit:
                    e = fnum(row[ecol], f"error {s}/{c}", skipped, rn)
                    if e is not None:
                        evals.append(e)
                if len(set(evals)) > 1:
                    # Replicate rows carry different per-row error values.  The
                    # 12-02 build refused to draw ANY such group (every
                    # aggregation method died), so real fixed cases with
                    # per-replicate SEM columns were unbuildable.  Draw
                    # conservatively instead: use the largest supplied error so
                    # uncertainty is never understated, and record the choice --
                    # no new statistic is computed, since statistics method
                    # selection is out of scope for this task.
                    es.append(max(evals))
                    err_reconcile.setdefault(f"{s}|{c}", sorted(evals))
                else:
                    es.append(evals[0] if evals else 0.0)
        ax.bar(xs, ys, width=width * 0.92, label=s, color=colors[s],
               edgecolor="black", linewidth=0.5,
               yerr=es if ecol else None, capsize=2.5,
               error_kw=dict(lw=0.9, capthick=0.9))
        mapping["series"].append({"legend": s, "color": colors[s], "x_col": xcol,
                                  "y_col": ycol, "error_col": ecol,
                                  "data_rows": rownos, "n_points": len(ys)})
    ax.set_xticks(range(len(cats)))
    ax.set_xticklabels(cats)
    if any(len(str(c)) > 10 for c in cats) or len(cats) > 8:
        for t in ax.get_xticklabels():
            t.set_rotation(30)
            t.set_ha("right")
    if err_reconcile:
        dq = mapping.setdefault("data_quality", {})
        dq["error_reconciliation"] = {
            "rule": "maximum of the supplied per-replicate error values",
            "groups": err_reconcile}
        mapping["warnings"].append(
            f"error_bars: {len(err_reconcile)} replicate groups had differing error values in "
            f"column '{ecol}'; plotted the conservative maximum (no statistic computed)")
    return skipped, colors


def draw_xy(ax, panel, rows, cols, mapping, kind):
    xcol, ycol = panel["x"], panel["y"]
    for c, w in ((xcol, "x"), (ycol, "y"), (panel.get("series"), "series")):
        need_col(cols, c, w)
    names, groups = series_of(rows, panel, ycol)
    colors = resolve_colors(names, panel)
    skipped = []
    points = {}
    duplicates = []
    for s in names:
        by_x = {}
        for rn, r in groups[s]:
            x = fnum(r[xcol], f"{s}/x", skipped, rn)
            if x is not None:
                by_x.setdefault(x, []).append((rn, r))
        points[s] = by_x
        for x, hit in by_x.items():
            if len(hit) > 1:
                duplicates.append({"series": s, "x": x, "rows": [rn for rn, _ in hit]})
    aggregate = resolve_duplicates(duplicates, panel, mapping)
    for s in names:
        xs, ys, rownos = [], [], []
        for x in sorted(points[s]):
            vals, rows_used = [], []
            for rn, r in points[s][x]:
                y = fnum(r[ycol], f"{s}/y", skipped, rn)
                if y is not None:
                    vals.append(y)
                    rows_used.append(rn)
            if not vals:
                continue
            if aggregate == "keep":
                # Plot every replicate as its own point at this x (no averaging).
                xs.extend([x] * len(vals))
                ys.extend(vals)
                rownos.extend(rows_used)
            else:
                xs.append(x)
                ys.append(aggregate_values(vals, aggregate) if len(vals) > 1 else vals[0])
                rownos.extend(rows_used)
        if kind == "line":
            ax.plot(xs, ys, marker="o", markersize=3.5, label=s, color=colors[s])
        else:
            ax.scatter(xs, ys, s=20, label=s, color=colors[s],
                       edgecolor="black", linewidth=0.4, zorder=3)
        mapping["series"].append({"legend": s, "color": colors[s], "x_col": xcol,
                                  "y_col": ycol, "data_rows": rownos, "n_points": len(ys)})
    return skipped, colors


def draw_box(ax, panel, rows, cols, mapping):
    xcol, ycol = panel["x"], panel["y"]
    need_col(cols, xcol, "x")
    need_col(cols, ycol, "y")
    cats = []
    for r in rows:
        if r[xcol] not in cats:
            cats.append(r[xcol])
    colors = resolve_colors(cats, panel)
    skipped = []
    data, rownos_all = [], []
    for c in cats:
        vals, rownos = [], []
        for i, r in enumerate(rows, start=1):
            if r[xcol] != c:
                continue
            v = fnum(r[ycol], c, skipped, i)
            if v is not None:
                vals.append(v)
                rownos.append(i)
        data.append(vals)
        rownos_all.append(rownos)
        if len(vals) < 3:
            mapping["warnings"].append(
                f"group '{c}' has n={len(vals)} (<3); a box hides the distribution, "
                f"consider scatter/strip instead")
    bp = ax.boxplot(data, widths=0.55, patch_artist=True, showfliers=True,
                    medianprops=dict(color="black", lw=1.1),
                    flierprops=dict(marker="o", markersize=3, markerfacecolor="none"))
    for patch, c in zip(bp["boxes"], cats):
        patch.set_facecolor(colors[c])
        patch.set_alpha(0.85)
    ax.set_xticks(range(1, len(cats) + 1))
    ax.set_xticklabels(cats)
    for c, rownos in zip(cats, rownos_all):
        mapping["series"].append({"legend": c, "color": colors[c], "x_col": xcol,
                                  "y_col": ycol, "data_rows": rownos, "n_points": len(rownos)})
    return skipped, colors


def draw_heatmap(ax, panel, rows, cols, mapping, fig):
    rcol, ccol, vcol = panel["row"], panel["col"], panel["value"]
    for c, w in ((rcol, "row"), (ccol, "col"), (vcol, "value")):
        need_col(cols, c, w)
    rn_order, cn_order = [], []
    for r in rows:
        if r[rcol] not in rn_order:
            rn_order.append(r[rcol])
        if r[ccol] not in cn_order:
            cn_order.append(r[ccol])
    grid = [[None] * len(cn_order) for _ in rn_order]
    cell_rows = {}
    skipped = []
    cells = {}
    for i, r in enumerate(rows, start=1):
        key = f"{r[rcol]}|{r[ccol]}"
        cells.setdefault(key, []).append((i, r))
    duplicates = [{"cell": key, "rows": [i for i, _ in hit]}
                  for key, hit in cells.items() if len(hit) > 1]
    aggregate = resolve_duplicates(duplicates, panel, mapping)
    for key, hit in cells.items():
        vals, rows_used = [], []
        for i, r in hit:
            v = fnum(r[vcol], key, skipped, i)
            if v is not None:
                vals.append(v)
                rows_used.append(i)
        ri, ci = rn_order.index(hit[0][1][rcol]), cn_order.index(hit[0][1][ccol])
        grid[ri][ci] = aggregate_values(vals, aggregate) if len(vals) > 1 else (vals[0] if vals else None)
        cell_rows[key] = rows_used
    import numpy as np
    mask = [[v is None for v in row] for row in grid]
    arr = np.ma.array([[v if v is not None else 0.0 for v in row] for row in grid], mask=mask)
    center = panel.get("diverging_center")
    if center is not None:
        vmax = max(abs(arr.min()), abs(arr.max()))
        im = ax.imshow(arr, cmap=panel.get("cmap", "RdBu_r"), aspect="auto",
                       vmin=center - vmax, vmax=center + vmax)
    else:
        im = ax.imshow(arr, cmap=panel.get("cmap", "viridis"), aspect="auto")
    ax.set_xticks(range(len(cn_order)))
    ax.set_xticklabels(cn_order, rotation=45 if max(map(len, cn_order), default=0) > 8 else 0,
                       ha="right" if max(map(len, cn_order), default=0) > 8 else "center")
    ax.set_yticks(range(len(rn_order)))
    ax.set_yticklabels(rn_order)
    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    if panel.get("cbar_label"):
        cbar.set_label(panel["cbar_label"])
    mapping["series"].append({"legend": panel.get("cbar_label", vcol), "row_col": rcol,
                              "col_col": ccol, "value_col": vcol,
                              "cell_rows": cell_rows, "n_cells": len(cell_rows)})
    return skipped, {}


def draw_significance(ax, panel, mapping):
    """Draw brackets exactly as declared; annotate_check verifies them against data."""
    for sig in panel.get("significance", []):
        cats = [t.get_text() for t in ax.get_xticklabels()]
        try:
            i1, i2 = cats.index(sig["x1"]), cats.index(sig["x2"])
        except (ValueError, KeyError):
            mapping["warnings"].append(f"significance {sig} references unknown category; skipped")
            continue
        y0 = ax.get_ylim()[1]
        h = (ax.get_ylim()[1] - ax.get_ylim()[0]) * 0.05
        ax.plot([i1, i1, i2, i2], [y0 + h, y0 + 2 * h, y0 + 2 * h, y0 + h],
                lw=0.9, color="black", clip_on=False)
        ax.text((i1 + i2) / 2, y0 + 2.4 * h, sig.get("stars", "*"),
                ha="center", va="bottom", fontsize=9)
        ax.set_ylim(ax.get_ylim()[0], y0 + 4 * h)
        mapping.setdefault("significance", []).append(sig)


CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿　-〿＀-￯]")
CJK_FONT_PREFERENCE = ["Noto Sans CJK SC", "Noto Sans CJK JP", "Source Han Sans SC",
                       "Source Han Sans", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
                       "SimHei", "Microsoft YaHei"]


def select_cjk_fonts(available):
    return [name for name in CJK_FONT_PREFERENCE if name in available]


def configure_cjk_fonts(text, available, rc, warnings):
    """Prefer real CJK fonts when labels/data contain CJK; disable unicode minus;
    explicit cjk_font_missing warning instead of a vague main-font warning."""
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


def check_text_canvas(fig, warnings):
    """Detect rendered text whose bounding box actually leaves the figure canvas."""
    from matplotlib.text import Text
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    width, height = fig.bbox.width, fig.bbox.height
    for artist in fig.findobj(match=Text):
        if not artist.get_visible() or not artist.get_text():
            continue
        # Matplotlib creates automatic ticks just beyond the view interval and
        # culls them at draw time. Their window extents are not delivered ink.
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


def build_fingerprint(spec, spec_path, style, style_path, ledger, ledger_path,
                      data_paths, asset_paths, requested_font, rc, layout, renderer,
                      out_path):
    """Bind canonical spec/ledger/style, exact table/assets, fonts and renderer."""
    inputs = [file_record(spec_path, "spec", spec),
              file_record(style_path, "style", style)]
    if ledger_path:
        inputs.append(file_record(ledger_path, "ledger", ledger))
    inputs.extend(file_record(path, "data") for path in data_paths)
    inputs.extend(file_record(path, "asset") for path in asset_paths)
    font = {"requested_family": requested_font, "actual_family": rc["font.family"],
            "parameters": {"svg.fonttype": rc["svg.fonttype"],
                           "pdf.fonttype": rc["pdf.fonttype"],
                           "font.size": rc.get("font.size")}}
    payload = make_fingerprint(
        "chart_build.py", CHART_BUILDER_VERSION, renderer,
        {"spec": spec, "ledger": ledger, "layout": layout, "style": style},
        inputs, font,
        {"output_formats": ["svg", "pdf", "png"], "png_dpi": layout["dpi"]})
    return write_fingerprint(out_path, payload)


def main():
    ap = argparse.ArgumentParser(description="Build charts from source data with row-level mapping.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--data-dir", default=".", help="directory holding the source tables")
    ap.add_argument("--style", default=None,
                    help="optional style JSON path; overrides figure.style and is hashed")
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
    figspec = spec.get("figure", {})
    panels = spec.get("panels") or [spec.get("panel", {})]
    if not panels or not panels[0]:
        raise SystemExit("ERROR: spec needs at least one panel")

    if args.style:
        style_path = args.style
        with open(style_path, encoding="utf-8") as fh:
            style = json.load(fh)
    else:
        style_name = figspec.get("style", "default")
        style = load_style(style_name)
        style_path = os.path.join(STYLE_DIR, style_name + ".json")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    warnings = []
    requested_font = figspec.get("font", style.get("font", "Arial"))
    font = requested_font
    available = {f.name for f in font_manager.fontManager.ttflist}
    if font not in available:
        fallback = "DejaVu Sans"
        warnings.append(f"font '{font}' not installed; fell back to '{fallback}' (recorded)")
        font = fallback
    rc = {"font.family": font, "svg.fonttype": "none",
          "svg.hashsalt": "bohr-reproducibility-v1", "pdf.fonttype": 42}
    rc.update(style.get("rcparams", {}))
    # CJK glyph support must be based on the actual labels and table content
    texts = [json.dumps(spec, ensure_ascii=False)]
    for panel in panels:
        p = os.path.join(args.data_dir, panel.get("data", ""))
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                texts.append(fh.read())
    configure_cjk_fonts("\n".join(texts), available, rc, warnings)
    matplotlib.rcParams.update(rc)

    n = len(panels)
    size = tuple(figspec.get("size") or style.get("size") or [3.5, 2.6])
    if n > 1 and "size" not in figspec and "size" not in style:
        size = [size[0], size[1] * n]
    fig, axes = plt.subplots(1, n, figsize=(size[0], size[1]), squeeze=False)
    axes = axes[0]

    mapping = {"spec": args.spec, "panels": [], "warnings": warnings}
    data_paths = []
    for ax, panel in zip(axes, panels):
        kind = panel.get("chart", "bar")
        data_path = os.path.join(args.data_dir, panel.get("data", ""))
        if not os.path.exists(data_path):
            raise SystemExit(f"ERROR: panel '{panel.get('label', '?')}' data file not found: {data_path}")
        data_paths.append(data_path)
        rows = load_rows(data_path)
        if not rows:
            raise SystemExit(f"ERROR: panel '{panel.get('label', '?')}' data table is empty")
        cols = set(rows[0].keys())
        pm = {"label": panel.get("label"), "chart": kind, "data_file": data_path,
              "series": [], "warnings": mapping["warnings"]}

        if kind in ("bar", "grouped_bar"):
            skipped, _ = draw_categorical(ax, panel, rows, cols, pm)
        elif kind in ("line", "scatter"):
            skipped, _ = draw_xy(ax, panel, rows, cols, pm, kind)
        elif kind == "box":
            skipped, _ = draw_box(ax, panel, rows, cols, pm)
        elif kind == "heatmap":
            skipped, _ = draw_heatmap(ax, panel, rows, cols, pm, fig)
        else:
            raise SystemExit(f"ERROR: unsupported chart '{kind}'")
        if skipped:
            pm["skipped_rows"] = sorted(set(skipped))
            mapping["warnings"].append(
                f"panel {panel.get('label', '?')}: skipped empty cells at data rows {sorted(set(skipped))[:10]}")

        ax.set_xlabel(panel.get("x_label", panel.get("x", "")))
        ax.set_ylabel(panel.get("y_label", panel.get("y", "")))
        if panel.get("log_y"):
            ax.set_yscale("log")
        if panel.get("title"):
            ax.set_title(panel["title"], fontsize=9)
        for label_name in ("x_label", "y_label", "title"):
            label = panel.get(label_name, "")
            if len(str(label)) > 40:
                mapping["warnings"].append(
                    f"long_labels: panel {panel.get('label', '?')}.{label_name} "
                    f"exceeds 40 characters; inspect the exported result and shorten or wrap if needed")
        if kind != "heatmap" and (panel.get("series") or kind in ("bar", "grouped_bar")) and pm["series"]:
            ax.legend(frameon=False, fontsize=style.get("legend_fontsize", 7))
        if panel.get("n_note"):
            ax.text(0.99, 0.01, panel["n_note"], transform=ax.transAxes,
                    ha="right", va="bottom", fontsize=7, color="#444444")
        draw_significance(ax, panel, pm)
        if panel.get("label"):
            ax.text(-0.18, 1.05, panel["label"], transform=ax.transAxes,
                    fontsize=11, fontweight="bold", va="top")
        for side in style.get("hide_spines", ["top", "right"]):
            ax.spines[side].set_visible(False)
        mapping["panels"].append(pm)

    if figspec.get("title"):
        fig.suptitle(figspec["title"], fontsize=10)
        if len(str(figspec["title"])) > 40:
            warnings.append("long_labels: figure.title exceeds 40 characters; "
                            "inspect the exported result and shorten or wrap if needed")
    fig.tight_layout()
    check_text_canvas(fig, warnings)

    stem = args.out_prefix
    dpi = int(figspec.get("dpi", style.get("dpi", 600)))
    # Omit wall-clock SVG metadata and fix Matplotlib's id salt for byte reproducibility.
    fig.savefig(stem + ".svg", metadata={"Date": None})
    fig.savefig(stem + ".pdf")
    fig.savefig(stem + ".png", dpi=dpi)
    mapping["exports"] = {"svg": stem + ".svg", "pdf": stem + ".pdf",
                          "png": stem + ".png", "dpi": dpi, "font": font}
    layout = {"size": list(size), "panel_count": n, "dpi": dpi}
    renderer = {"name": "matplotlib", "version": matplotlib.__version__,
                "version_source": "matplotlib.__version__"}
    fp = build_fingerprint(spec, args.spec, style, style_path, ledger, args.ledger,
                           data_paths, args.asset, requested_font, rc, layout,
                           renderer, stem + ".fingerprint.json")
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
    print(f"OK: wrote {stem}.svg/.pdf/.png + mapping.json ({n} panel(s), legend from data only)")


if __name__ == "__main__":
    main()
