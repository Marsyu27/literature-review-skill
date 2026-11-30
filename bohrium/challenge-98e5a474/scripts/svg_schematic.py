#!/usr/bin/env python3
"""svg_schematic.py -- build a layered, editable SVG schematic from a figure spec JSON.

Part of the sci-schematic-studio skill. Pure Python 3 stdlib, no third-party deps.

The spec JSON drives everything; every node/edge may carry "source_id" pointing at a
ledger entry, which is embedded as a data-source attribute for traceability.

Spec schema (see references/figure-spec-schema.md for the full contract):
{
  "canvas":  {"width": 800, "height": 600, "background": "#ffffff"},
  "title":   "optional title drawn at top-left",
  "panels":  [{"label": "A", "x": 12, "y": 24, "font_size": 16}],
  "lanes":   [{"id": "cytosol", "label": "Cytosol", "x":..,"y":..,"w":..,"h":..,
               "fill": "#eef4fb", "stroke": "#7a9cc6", "dash": true}],
  "nodes":   [{"id": "egfr", "shape": "round|box|ellipse|diamond|cylinder",
               "label": "EGFR", "sublabel": "receptor", "x":..,"y":..,"w":..,"h":..,
               "fill": "#...", "stroke": "#...", "text_color": "#1a1a1a",
               "font_size": 13, "source_id": "E1"}],
  "edges":   [{"from": "egfr", "to": "ras", "kind": "activate|inhibit|bind|
               translocate|indirect|flow|contains", "label": "...", "route":
               "straight|elbow", "source_id": "R1"}],
  "legend":  {"x":..,"y":..,"title": "Legend",
               "items": [{"kind": "activate", "label": "activation"},
                          {"kind": "node", "fill": "#cde", "stroke": "#369",
                           "label": "kinase"}]}
}
Coordinates are SVG user units (px). Output is layered:
layer-panels / layer-lanes / layer-nodes / layer-edges / layer-legend, real <text>.
"""
import argparse
import json
import math
import sys
import xml.sax.saxutils as su

NODE_SHAPES = {"box", "round", "ellipse", "diamond", "cylinder"}

# kind -> (dash array or None, marker id, default stroke width)
EDGE_KINDS = {
    "activate":    (None,   "mk-arrow",  1.8),
    "inhibit":     (None,   "mk-tbar",   1.8),
    "bind":        (None,   "mk-dot",    1.6),
    "translocate": ("7 5",  "mk-open",   1.8),
    "indirect":    ("4 4",  "mk-arrow",  1.6),
    "flow":        (None,   "mk-arrow",  3.0),
    "contains":    (None,   None,        1.2),
}

DEFAULTS = {
    "node_fill": "#ffffff", "node_stroke": "#333333", "text_color": "#1a1a1a",
    "edge_stroke": "#444444", "lane_fill": "#f4f7fb", "lane_stroke": "#9db3c8",
    "font_size": 13,
}


def esc(s):
    return su.escape(str(s), {'"': "&quot;"})


def est_text_width(text, font_size):
    """Rough advance-width estimate: CJK ~1.0em, latin/digit ~0.56em, space ~0.3em."""
    w = 0.0
    for ch in str(text):
        if ord(ch) > 0x2E7F:
            w += 1.0
        elif ch == " ":
            w += 0.32
        else:
            w += 0.56
    return w * font_size


def wrap_label(text, font_size, max_w):
    """Split explicit newlines; greedily wrap long lines to fit max_w."""
    out = []
    for raw in str(text).split("\n"):
        if est_text_width(raw, font_size) <= max_w:
            out.append(raw)
            continue
        line = ""
        for tok in raw.split(" "):
            trial = (line + " " + tok).strip()
            if line and est_text_width(trial, font_size) > max_w:
                out.append(line)
                line = tok
            else:
                line = trial
        out.append(line)
    return out or [""]


class Svg:
    def __init__(self):
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def text(self):
        return "\n".join(self.parts)


def node_center(n):
    return n["x"] + n["w"] / 2.0, n["y"] + n["h"] / 2.0


def border_point(n, tx, ty):
    """Intersection of segment center->(tx,ty) with the node border."""
    cx, cy = node_center(n)
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    shape = n.get("shape", "box")
    if shape == "ellipse":
        rx, ry = n["w"] / 2.0, n["h"] / 2.0
        t = 1.0 / math.hypot(dx / rx, dy / ry)
        return cx + dx * t, cy + dy * t
    # rectangle-like shapes (box/round/cylinder/diamond approximated by bbox)
    hw, hh = n["w"] / 2.0, n["h"] / 2.0
    ts = []
    if dx:
        ts.append(hw / abs(dx))
    if dy:
        ts.append(hh / abs(dy))
    t = min(ts) if ts else 0.0
    if shape == "diamond":
        # shrink to approx diamond border: point on bbox scaled by factor so that |x|/hw+|y|/hh=1
        k = abs(dx * t) / hw + abs(dy * t) / hh
        if k > 0:
            t = t / k
    return cx + dx * t, cy + dy * t


def draw_node(svg, n, warnings):
    fill = n.get("fill", DEFAULTS["node_fill"])
    stroke = n.get("stroke", DEFAULTS["node_stroke"])
    tcol = n.get("text_color", DEFAULTS["text_color"])
    fs = float(n.get("font_size", DEFAULTS["font_size"]))
    shape = n.get("shape", "box")
    if shape not in NODE_SHAPES:
        warnings.append(f"node {n.get('id')}: unknown shape '{shape}', fell back to box")
        shape = "box"
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    sw = float(n.get("stroke_width", 1.5))
    src = f' data-source="{esc(n["source_id"])}"' if n.get("source_id") else ""
    grp = f' data-group="{esc(n["group"])}"' if n.get("group") else ""
    svg.add(f'<g id="node-{esc(n["id"])}" class="node"{src}{grp}>')
    if shape in ("box", "round"):
        rx = 0 if shape == "box" else min(10.0, h / 4.0)
        svg.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    elif shape == "ellipse":
        svg.add(f'<ellipse cx="{x + w / 2}" cy="{y + h / 2}" rx="{w / 2}" ry="{h / 2}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    elif shape == "diamond":
        pts = f"{x + w / 2},{y} {x + w},{y + h / 2} {x + w / 2},{y + h} {x},{y + h / 2}"
        svg.add(f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    elif shape == "cylinder":
        ry = min(9.0, h / 5.0)
        svg.add(f'<path d="M {x} {y + ry} A {w / 2} {ry} 0 0 1 {x + w} {y + ry} '
                f'L {x + w} {y + h - ry} A {w / 2} {ry} 0 0 1 {x} {y + h - ry} Z" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
        svg.add(f'<path d="M {x} {y + ry} A {w / 2} {ry} 0 0 0 {x + w} {y + ry}" '
                f'fill="none" stroke="{stroke}" stroke-width="{sw}"/>')
    # label lines, vertically centered as a block
    lines = wrap_label(n.get("label", n.get("id", "")), fs, max(w - 10, 12))
    if n.get("sublabel"):
        lines += wrap_label(n["sublabel"], fs * 0.82, max(w - 10, 12))
    block_h = len(lines) * fs * 1.22
    ty = y + h / 2 - block_h / 2 + fs * 0.92
    for i, ln in enumerate(lines):
        sub = n.get("sublabel") and i >= len(wrap_label(n.get("label", ""), fs, max(w - 10, 12)))
        size = fs * (0.82 if sub else 1.0)
        width_est = est_text_width(ln, size)
        if width_est > w - 6:
            warnings.append(f"node {n.get('id')}: label line '{ln}' may overflow "
                            f"(~{width_est:.0f}px > {w - 6:.0f}px)")
        svg.add(f'<text x="{x + w / 2}" y="{ty + i * fs * 1.22:.1f}" text-anchor="middle" '
                f'font-size="{size:.1f}" fill="{tcol}">{esc(ln)}</text>')
    svg.add("</g>")


def draw_edge(svg, e, nodes_by_id, warnings):
    kind = e.get("kind", "activate")
    if kind not in EDGE_KINDS:
        raise SystemExit(f"ERROR: edge {e.get('from')}->{e.get('to')}: unknown kind '{kind}'. "
                         f"Allowed: {sorted(EDGE_KINDS)}")
    a = nodes_by_id.get(e.get("from"))
    b = nodes_by_id.get(e.get("to"))
    if a is None or b is None:
        raise SystemExit(f"ERROR: edge references missing node: {e.get('from')} -> {e.get('to')}")
    ax, ay = node_center(a)
    bx, by = node_center(b)
    x1, y1 = border_point(a, bx, by)
    x2, y2 = border_point(b, ax, ay)
    dash, marker, sw = EDGE_KINDS[kind]
    sw = float(e.get("stroke_width", sw))
    color = e.get("stroke", DEFAULTS["edge_stroke"])
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    mk_attr = f' marker-end="url(#{marker})"' if marker else ""
    src = f' data-source="{esc(e["source_id"])}"' if e.get("source_id") else ""
    svg.add(f'<g id="edge-{esc(e.get("from"))}-{esc(e.get("to"))}" class="edge edge-{kind}"{src}>')
    if e.get("route") == "elbow":
        mx = (x1 + x2) / 2.0
        svg.add(f'<path d="M {x1:.1f} {y1:.1f} L {mx:.1f} {y1:.1f} L {mx:.1f} {y2:.1f} '
                f'L {x2:.1f} {y2:.1f}" fill="none" stroke="{color}" '
                f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = mx, (y1 + y2) / 2.0
    else:
        svg.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                f'stroke="{color}" stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    if e.get("label"):
        fs = float(e.get("font_size", 11))
        svg.add(f'<text x="{lx:.1f}" y="{ly - 4:.1f}" text-anchor="middle" '
                f'font-size="{fs}" fill="{color}">{esc(e["label"])}</text>')
    svg.add("</g>")


def defs_markers(color="#444444"):
    return f"""<defs>
<marker id="mk-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10 z" fill="{color}"/>
</marker>
<marker id="mk-open" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10" fill="none" stroke="{color}" stroke-width="1.6"/>
</marker>
<marker id="mk-tbar" viewBox="0 0 10 12" refX="8" refY="6" markerWidth="7" markerHeight="9" orient="auto">
  <line x1="8" y1="0" x2="8" y2="12" stroke="{color}" stroke-width="2.2"/>
</marker>
<marker id="mk-dot" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
  <circle cx="5" cy="5" r="3.4" fill="{color}"/>
</marker>
</defs>"""


def draw_legend(svg, legend, warnings):
    x, y = legend.get("x", 20), legend.get("y", 20)
    fs = float(legend.get("font_size", 12))
    items = legend.get("items", [])
    row_h = fs * 1.9
    pad = 9.0
    title_h = fs * 1.7 if legend.get("title") else 0.0
    w_est = max([est_text_width(it.get("label", ""), fs) for it in items] +
                [est_text_width(legend.get("title", ""), fs), 60.0]) + 64 + 2 * pad
    h_est = title_h + len(items) * row_h + 2 * pad
    svg.add('<g id="legend" class="legend">')
    svg.add(f'<rect x="{x}" y="{y}" width="{w_est:.0f}" height="{h_est:.0f}" rx="6" '
            f'fill="#ffffff" stroke="#999999" stroke-width="1" fill-opacity="0.92"/>')
    cy = y + pad + fs * 0.4
    if legend.get("title"):
        svg.add(f'<text x="{x + pad}" y="{cy + fs * 0.5:.1f}" font-size="{fs + 1}" '
                f'font-weight="bold" fill="#222222">{esc(legend["title"])}</text>')
        cy += title_h
    for it in items:
        cy += row_h
        lx1, lx2, ly = x + pad, x + pad + 46, cy - fs * 0.35
        kind = it.get("kind")
        if kind in EDGE_KINDS:
            dash, marker, sw = EDGE_KINDS[kind]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            mk_attr = f' marker-end="url(#{marker})"' if marker else ""
            svg.add(f'<line x1="{lx1}" y1="{ly}" x2="{lx2}" y2="{ly}" stroke="#444444" '
                    f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        else:  # node swatch
            svg.add(f'<rect x="{lx1}" y="{ly - 8}" width="18" height="13" rx="3" '
                    f'fill="{it.get("fill", "#ffffff")}" stroke="{it.get("stroke", "#333333")}" '
                    f'stroke-width="1.2"/>')
        svg.add(f'<text x="{lx2 + 8}" y="{cy - 2:.1f}" font-size="{fs}" '
                f'fill="#1a1a1a">{esc(it.get("label", ""))}</text>')
    svg.add("</g>")


def build_svg(spec, font_family):
    warnings = []
    canvas = spec.get("canvas", {})
    W = float(canvas.get("width", 800))
    H = float(canvas.get("height", 600))
    bg = canvas.get("background", "#ffffff")
    svg = Svg()
    svg.add('<?xml version="1.0" encoding="UTF-8"?>')
    svg.add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
            f'viewBox="0 0 {W:.0f} {H:.0f}" font-family="{esc(font_family)}">')
    svg.add(defs_markers())
    svg.add(f'<rect id="canvas-bg" x="0" y="0" width="{W:.0f}" height="{H:.0f}" fill="{bg}"/>')

    nodes = spec.get("nodes", [])
    ids = [n.get("id") for n in nodes]
    if len(ids) != len(set(ids)):
        raise SystemExit("ERROR: duplicate node id in spec")
    if any(not i for i in ids):
        raise SystemExit("ERROR: every node needs a non-empty 'id'")
    nodes_by_id = {n["id"]: n for n in nodes}

    svg.add('<g id="layer-panels">')
    for p in spec.get("panels", []):
        fs = float(p.get("font_size", 16))
        svg.add(f'<text x="{p.get("x", 12)}" y="{p.get("y", 24)}" font-size="{fs}" '
                f'font-weight="bold" fill="#111111">{esc(p.get("label", ""))}</text>')
    if spec.get("title"):
        svg.add(f'<text x="12" y="{H - 12:.0f}" font-size="13" fill="#333333">'
                f'{esc(spec["title"])}</text>')
    svg.add("</g>")

    svg.add('<g id="layer-lanes">')
    for ln in spec.get("lanes", []):
        dash = ' stroke-dasharray="8 5"' if ln.get("dash") else ""
        svg.add(f'<g id="lane-{esc(ln.get("id", "lane"))}" class="lane">')
        svg.add(f'<rect x="{ln["x"]}" y="{ln["y"]}" width="{ln["w"]}" height="{ln["h"]}" rx="8" '
                f'fill="{ln.get("fill", DEFAULTS["lane_fill"])}" '
                f'stroke="{ln.get("stroke", DEFAULTS["lane_stroke"])}" stroke-width="1.2"{dash}/>')
        if ln.get("label"):
            svg.add(f'<text x="{ln["x"] + 10}" y="{ln["y"] + 18}" font-size="12" '
                    f'font-style="italic" fill="#4a5a6a">{esc(ln["label"])}</text>')
        svg.add("</g>")
    svg.add("</g>")

    # overlap QA among nodes
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            if (a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and
                    a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]):
                warnings.append(f"nodes '{a['id']}' and '{b['id']}' bounding boxes overlap")

    svg.add('<g id="layer-nodes">')
    for n in nodes:
        for key in ("x", "y", "w", "h"):
            if key not in n:
                raise SystemExit(f"ERROR: node {n.get('id')} missing '{key}'")
        draw_node(svg, n, warnings)
    svg.add("</g>")

    svg.add('<g id="layer-edges">')
    for e in spec.get("edges", []):
        draw_edge(svg, e, nodes_by_id, warnings)
    svg.add("</g>")

    if spec.get("legend"):
        draw_legend(svg, spec["legend"], warnings)

    svg.add("</svg>")
    return svg.text(), warnings


def main():
    ap = argparse.ArgumentParser(description="Build layered editable SVG schematic from spec JSON.")
    ap.add_argument("--spec", required=True, help="figure spec JSON path")
    ap.add_argument("--out", required=True, help="output SVG path")
    ap.add_argument("--font", default="Arial, Helvetica, sans-serif",
                    help="font-family declaration kept in the SVG")
    ap.add_argument("--warnings-out", default=None, help="optional JSON file for warnings")
    args = ap.parse_args()
    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    text, warnings = build_svg(spec, args.font)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    if args.warnings_out:
        with open(args.warnings_out, "w", encoding="utf-8") as fh:
            json.dump({"warnings": warnings}, fh, ensure_ascii=False, indent=2)
    print(f"OK: wrote {args.out} ({len(warnings)} warning(s))")


if __name__ == "__main__":
    main()
