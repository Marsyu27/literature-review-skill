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
import sys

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
    n_s = len(names)
    width = 0.8 / n_s
    for si, s in enumerate(names):
        xs, ys, es, rownos = [], [], [], []
        for ci, c in enumerate(cats):
            hit = [(rn, r) for rn, r in groups[s] if r[xcol] == c]
            if not hit:
                continue
            rn, row = hit[0]
            v = fnum(row[ycol], f"{s}/{c}", skipped, rn)
            if v is None:
                continue
            xs.append(ci + (si - (n_s - 1) / 2.0) * width)
            ys.append(v)
            rownos.append(rn)
            if ecol:
                e = fnum(row[ecol], f"error {s}/{c}", skipped, rn)
                es.append(e if e is not None else 0.0)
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
    return skipped, colors


def draw_xy(ax, panel, rows, cols, mapping, kind):
    xcol, ycol = panel["x"], panel["y"]
    for c, w in ((xcol, "x"), (ycol, "y"), (panel.get("series"), "series")):
        need_col(cols, c, w)
    names, groups = series_of(rows, panel, ycol)
    colors = resolve_colors(names, panel)
    skipped = []
    for s in names:
        xs, ys, rownos = [], [], []
        for rn, r in groups[s]:
            x = fnum(r[xcol], f"{s}/x", skipped, rn)
            y = fnum(r[ycol], f"{s}/y", skipped, rn)
            if x is None or y is None:
                continue
            xs.append(x)
            ys.append(y)
            rownos.append(rn)
        if kind == "line":
            order = sorted(range(len(xs)), key=lambda i: xs[i])
            xs = [xs[i] for i in order]
            ys = [ys[i] for i in order]
            rownos = [rownos[i] for i in order]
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
    for i, r in enumerate(rows, start=1):
        v = fnum(r[vcol], f"{r[rcol]}/{r[ccol]}", skipped, i)
        ri, ci = rn_order.index(r[rcol]), cn_order.index(r[ccol])
        grid[ri][ci] = v
        cell_rows[f"{r[rcol]}|{r[ccol]}"] = i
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


def main():
    ap = argparse.ArgumentParser(description="Build charts from source data with row-level mapping.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--data-dir", default=".", help="directory holding the source tables")
    ap.add_argument("--out-prefix", required=True)
    args = ap.parse_args()

    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    figspec = spec.get("figure", {})
    panels = spec.get("panels") or [spec.get("panel", {})]
    if not panels or not panels[0]:
        raise SystemExit("ERROR: spec needs at least one panel")

    style = load_style(figspec.get("style", "default"))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    warnings = []
    font = figspec.get("font", style.get("font", "Arial"))
    available = {f.name for f in font_manager.fontManager.ttflist}
    if font not in available:
        fallback = "DejaVu Sans"
        warnings.append(f"font '{font}' not installed; fell back to '{fallback}' (recorded)")
        font = fallback
    rc = {"font.family": font, "svg.fonttype": "none", "pdf.fonttype": 42}
    rc.update(style.get("rcparams", {}))
    matplotlib.rcParams.update(rc)

    n = len(panels)
    size = tuple(figspec.get("size") or style.get("size") or [3.5, 2.6])
    if n > 1 and "size" not in figspec and "size" not in style:
        size = [size[0], size[1] * n]
    fig, axes = plt.subplots(1, n, figsize=(size[0], size[1]), squeeze=False)
    axes = axes[0]

    mapping = {"spec": args.spec, "panels": [], "warnings": warnings}
    for ax, panel in zip(axes, panels):
        kind = panel.get("chart", "bar")
        data_path = os.path.join(args.data_dir, panel.get("data", ""))
        if not os.path.exists(data_path):
            raise SystemExit(f"ERROR: panel '{panel.get('label', '?')}' data file not found: {data_path}")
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
    fig.tight_layout()

    stem = args.out_prefix
    dpi = int(figspec.get("dpi", style.get("dpi", 600)))
    fig.savefig(stem + ".svg")
    fig.savefig(stem + ".pdf")
    fig.savefig(stem + ".png", dpi=dpi)
    mapping["exports"] = {"svg": stem + ".svg", "pdf": stem + ".pdf",
                          "png": stem + ".png", "dpi": dpi, "font": font}
    with open(stem + ".mapping.json", "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, ensure_ascii=False, indent=2)
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    print(f"OK: wrote {stem}.svg/.pdf/.png + mapping.json ({n} panel(s), legend from data only)")


if __name__ == "__main__":
    main()
