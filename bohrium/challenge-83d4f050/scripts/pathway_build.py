#!/usr/bin/env python3
"""pathway_build.py -- build a layered, editable SVG biological pathway/mechanism diagram.

Part of the bio-pathway-studio skill. Pure Python 3 stdlib, no third-party deps.

Biology-specific features (see references/interaction-grammar.md / pathway-layout.md):
  * interaction semantics: activate / inhibit / bind / modify (P/Ub/Ac/Me badge) /
    translocate / recruit / indirect / flow / contains -- each with a distinct glyph
  * evidence strength: strong = solid, putative = long dash, uncertain = dotted + '?'
  * compartments as lanes; "membrane" style renders a bilayer band; transmembrane
    nodes are validated to straddle a membrane band
  * gene labels are italicised automatically when entity_class == "gene"
  * data encoding: node fill from a value scale (gradient legend), node border width
    from a significance scale; every encoding carries source_id back to the ledger
  * feedback loops: route "arc" with a curvature parameter

Spec schema: references/spec-schema.md. Every node/edge/encoding should carry
"source_id" pointing at pathway_ledger.json; it is embedded as data-source.

Safe auto-fix (v1.8, opt-in --auto-fix): before the usual layout/delivery checks,
geometry-only repairs are applied and recorded as auto_fix entries (with before/after
coordinates) in the warnings report: nodes/panels/legend are clamped into the canvas
(or their declared compartment lane) with a margin, colliding edge labels are moved,
and edges passing through unrelated nodes are rerouted around them. Entity/relation/
source/data fields and scientific text are never touched. All layout/delivery checks
then rerun on the repaired geometry, so anything left over still blocks delivery
under --strict-layout. Default behavior without --auto-fix is unchanged.
"""
import argparse
import json
import math
import sys
import xml.sax.saxutils as su

from delivery_policy import cjk_font_warning, delivery_fields
from reproducibility import (file_record, make_fingerprint, stable_id,
                             stdlib_renderer, write_fingerprint)

BUILDER_VERSION = "1.8.0"

NODE_SHAPES = {"box", "round", "ellipse", "diamond", "cylinder"}

# kind -> dash, marker, default width, has modification badge
EDGE_KINDS = {
    "activate":    (None,  "mk-arrow", 1.8, False),
    "inhibit":     (None,  "mk-tbar",  1.8, False),
    "bind":        (None,  "mk-dot",   1.6, False),
    "modify":      (None,  "mk-arrow", 1.8, True),
    "translocate": ("7 5", "mk-open",  1.8, False),
    "recruit":     (None,  "mk-open",  1.8, False),
    "indirect":    ("2 4", "mk-arrow", 1.6, False),
    "flow":        (None,  "mk-arrow", 3.0, False),
    "contains":    (None,  None,       1.2, False),
}
EVIDENCE_DASH = {"strong": None, "putative": "8 5", "uncertain": "2 3"}

DEFAULTS = {"node_fill": "#ffffff", "node_stroke": "#333333", "text_color": "#1a1a1a",
            "edge_stroke": "#444444", "lane_fill": "#f4f7fb", "lane_stroke": "#9db3c8",
            "membrane_fill": "#f6ead2", "membrane_stroke": "#b08d4f", "font_size": 13}


def esc(s):
    return su.escape(str(s), {'"': "&quot;"})


def est_text_width(text, font_size):
    w = 0.0
    for ch in str(text):
        w += 1.0 if ord(ch) > 0x2E7F else (0.32 if ch == " " else 0.56)
    return w * font_size


def wrap_label(text, font_size, max_w):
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


def lerp_color(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    t = max(0.0, min(1.0, t))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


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
    cx, cy = node_center(n)
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    if n.get("shape", "box") == "ellipse":
        rx, ry = n["w"] / 2.0, n["h"] / 2.0
        t = 1.0 / math.hypot(dx / rx, dy / ry)
        return cx + dx * t, cy + dy * t
    hw, hh = n["w"] / 2.0, n["h"] / 2.0
    ts = [hw / abs(dx)] if dx else []
    if dy:
        ts.append(hh / abs(dy))
    t = min(ts) if ts else 0.0
    return cx + dx * t, cy + dy * t


def apply_encodings(spec, warnings):
    """Compute node fill / stroke-width from declared encodings; mutate a copy of nodes."""
    enc = spec.get("encoding", {})
    nodes = [dict(n) for n in spec.get("nodes", [])]
    fs = enc.get("fill_scale")
    if fs:
        vals = [n.get("value") for n in nodes if n.get("value") is not None]
        lo, hi = fs.get("domain") or (min(vals, default=0.0), max(vals, default=1.0))
        c_lo, c_hi = fs.get("colors", ["#f7fbff", "#08306b"])
        for n in nodes:
            if n.get("value") is not None and hi > lo:
                n["fill"] = lerp_color(c_lo, c_hi, (n["value"] - lo) / (hi - lo))
                n.setdefault("_encoded", True)
        missing = [n["id"] for n in nodes if n.get("_encoded") is None and fs.get("strict")]
        if missing:
            warnings.append(f"fill_scale strict but nodes lack value: {missing}")
    sw = enc.get("border_scale")
    if sw:
        vals = [n.get("significance") for n in nodes if n.get("significance") is not None]
        lo, hi = sw.get("domain") or (min(vals, default=0.0), max(vals, default=1.0))
        w_lo, w_hi = sw.get("range", [1.0, 4.0])
        for n in nodes:
            if n.get("significance") is not None and hi > lo:
                n["stroke_width"] = round(w_lo + (w_hi - w_lo) *
                                          (n["significance"] - lo) / (hi - lo), 2)
    return nodes, enc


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
    cls = f' entity-{esc(n["entity_class"])}' if n.get("entity_class") else ""
    svg.add(f'<g id="node-{esc(n["id"])}" class="node{cls}"{src}>')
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
    italic = n.get("entity_class") == "gene" or n.get("italic")
    style = ' font-style="italic"' if italic else ""
    label_lines = wrap_label(n.get("label", n.get("id", "")), fs, max(w - 10, 12))
    lines = list(label_lines)
    if n.get("sublabel"):
        lines += wrap_label(n["sublabel"], fs * 0.82, max(w - 10, 12))
    block_h = len(lines) * fs * 1.22
    if block_h > h - 6:
        warnings.append(f"node {n.get('id')}: label text overflow risk; "
                        f"text block {block_h:.0f}px high in {h}px node")
    ty = y + h / 2 - block_h / 2 + fs * 0.92
    for i, ln in enumerate(lines):
        sub = bool(n.get("sublabel")) and i >= len(label_lines)
        size = fs * (0.82 if sub else 1.0)
        if est_text_width(ln, size) > w - 6:
            warnings.append(f"node {n.get('id')}: label '{ln}' may overflow")
        svg.add(f'<text x="{x + w / 2}" y="{ty + i * fs * 1.22:.1f}" text-anchor="middle" '
                f'font-size="{size:.1f}" fill="{tcol}"{style}>{esc(ln)}</text>')
    if n.get("badge"):  # state marker, e.g. phosphorylated form
        bx, by, br = x + w - 6, y + 6, 8.5
        svg.add(f'<circle cx="{bx}" cy="{by}" r="{br}" fill="#fff3c2" stroke="#8a6d1d" '
                f'stroke-width="0.9"/>')
        svg.add(f'<text x="{bx}" y="{by + 3:.1f}" text-anchor="middle" font-size="8.5" '
                f'fill="#5c4a10">{esc(n["badge"])}</text>')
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
    dash0, marker, sw, has_badge = EDGE_KINDS[kind]
    evidence = e.get("evidence", "strong")
    if evidence not in EVIDENCE_DASH:
        warnings.append(f"edge {e.get('from')}->{e.get('to')}: unknown evidence "
                        f"'{evidence}', treated as strong")
        evidence = "strong"
    dash = EVIDENCE_DASH[evidence] if kind not in ("contains", "flow") else dash0
    if kind in ("translocate", "indirect") and evidence == "strong":
        dash = dash0  # keep the kind's own dash
    sw = float(e.get("stroke_width", sw))
    color = e.get("stroke", DEFAULTS["edge_stroke"])
    ax, ay = node_center(a)
    bx, by = node_center(b)
    x1, y1 = border_point(a, bx, by)
    x2, y2 = border_point(b, ax, ay)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    mk_attr = f' marker-end="url(#{marker})"' if marker else ""
    src = f' data-source="{esc(e["source_id"])}"' if e.get("source_id") else ""
    svg.add(f'<g id="edge-{esc(e.get("from"))}-{esc(e.get("to"))}" '
            f'class="edge edge-{kind} evidence-{evidence}"{src}>')
    reroute = e.get("_route_points")  # set only by --auto-fix
    if reroute:
        path_d = f"M {reroute[0][0]:.1f} {reroute[0][1]:.1f} " + \
                 " ".join(f"L {px:.1f} {py:.1f}" for px, py in reroute[1:])
        svg.add(f'<path d="{path_d}" fill="none" stroke="{color}" '
                f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = reroute[0]
        best_d = 0.0
        for p, q in zip(reroute, reroute[1:]):
            d = math.hypot(q[0] - p[0], q[1] - p[1])
            if d > best_d:
                best_d = d
                lx, ly = (p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0
    elif e.get("route") == "arc":
        curv = float(e.get("arc", 60))
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        nx, ny = -(y2 - y1), (x2 - x1)
        ln = math.hypot(nx, ny) or 1.0
        cxp, cyp = mx + nx / ln * curv, my + ny / ln * curv
        svg.add(f'<path d="M {x1:.1f} {y1:.1f} Q {cxp:.1f} {cyp:.1f} {x2:.1f} {y2:.1f}" '
                f'fill="none" stroke="{color}" stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = (mx + cxp) / 2.0, (my + cyp) / 2.0
    elif e.get("route") == "elbow":
        mx = (x1 + x2) / 2.0
        svg.add(f'<path d="M {x1:.1f} {y1:.1f} L {mx:.1f} {y1:.1f} L {mx:.1f} {y2:.1f} '
                f'L {x2:.1f} {y2:.1f}" fill="none" stroke="{color}" '
                f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = mx, (y1 + y2) / 2.0
    else:
        svg.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                f'stroke="{color}" stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    label = e.get("label", "")
    if evidence == "uncertain":
        label = (label + " ?").strip()
    if label:
        ltx, lty = e.get("_label_xy", (lx, ly - 5))  # override only from --auto-fix
        svg.add(f'<text x="{ltx:.1f}" y="{lty:.1f}" text-anchor="middle" '
                f'font-size="{float(e.get("font_size", 11))}" fill="{color}">{esc(label)}</text>')
    if has_badge:  # modification badge, e.g. P / Ub / Ac / Me
        mod = e.get("mod", "?")
        svg.add(f'<circle cx="{lx:.1f}" cy="{ly + 12:.1f}" r="8" fill="#e8f0e4" '
                f'stroke="#3d8a46" stroke-width="0.9"/>')
        svg.add(f'<text x="{lx:.1f}" y="{ly + 15:.1f}" text-anchor="middle" font-size="8.5" '
                f'fill="#2c6333">{esc(mod)}</text>')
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
<linearGradient id="grad-scale" x1="0" y1="0" x2="1" y2="0">
  <stop offset="0" stop-color="__C_LO__"/><stop offset="1" stop-color="__C_HI__"/>
</linearGradient>
</defs>"""


def draw_lane(svg, ln):
    style = ln.get("style", "compartment")
    dash = ' stroke-dasharray="8 5"' if ln.get("dash") else ""
    svg.add(f'<g id="lane-{esc(ln.get("id", "lane"))}" class="lane lane-{style}">')
    if style == "membrane":
        # bilayer band: two parallel lines with light fill
        svg.add(f'<rect x="{ln["x"]}" y="{ln["y"]}" width="{ln["w"]}" height="{ln["h"]}" '
                f'fill="{ln.get("fill", DEFAULTS["membrane_fill"])}" stroke="none"/>')
        for frac in (0.28, 0.72):
            yy = ln["y"] + ln["h"] * frac
            svg.add(f'<line x1="{ln["x"]}" y1="{yy:.1f}" x2="{ln["x"] + ln["w"]}" y2="{yy:.1f}" '
                    f'stroke="{ln.get("stroke", DEFAULTS["membrane_stroke"])}" stroke-width="1.6"/>')
    else:
        svg.add(f'<rect x="{ln["x"]}" y="{ln["y"]}" width="{ln["w"]}" height="{ln["h"]}" rx="8" '
                f'fill="{ln.get("fill", DEFAULTS["lane_fill"])}" '
                f'stroke="{ln.get("stroke", DEFAULTS["lane_stroke"])}" stroke-width="1.2"{dash}/>')
    if ln.get("label"):
        svg.add(f'<text x="{ln["x"] + 10}" y="{ln["y"] + 17}" font-size="12" '
                f'font-style="italic" fill="#4a5a6a">{esc(ln["label"])}</text>')
    svg.add("</g>")


def draw_legend(svg, legend, enc):
    x, y = legend.get("x", 20), legend.get("y", 20)
    fs = float(legend.get("font_size", 11))
    items = list(legend.get("items", []))
    row_h = fs * 1.9
    pad = 9.0
    # auto-append encoding scales
    scales = []
    fs_enc = enc.get("fill_scale")
    if fs_enc:
        scales.append({"type": "fill_scale", "label": fs_enc.get("label", "value"),
                       "domain": fs_enc.get("domain"),
                       "colors": fs_enc.get("colors", ["#f7fbff", "#08306b"])})
    sw_enc = enc.get("border_scale")
    if sw_enc:
        scales.append({"type": "border_scale", "label": sw_enc.get("label", "significance"),
                       "range": sw_enc.get("range", [1.0, 4.0])})
    title_h = fs * 1.7 if legend.get("title") else 0.0
    labels = [it.get("label", "") for it in items] + [s["label"] for s in scales]
    if legend.get("title"):
        labels.append(legend["title"])
    w_est = max([est_text_width(t, fs) for t in labels] + [60.0]) + 64 + 2 * pad
    h_est = title_h + (len(items) + len(scales)) * row_h + 2 * pad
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
            dash0, marker, sw, _ = EDGE_KINDS[kind]
            ev = it.get("evidence")
            dash = EVIDENCE_DASH.get(ev) if ev else dash0
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            mk_attr = f' marker-end="url(#{marker})"' if marker else ""
            svg.add(f'<line x1="{lx1}" y1="{ly}" x2="{lx2}" y2="{ly}" stroke="#444444" '
                    f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
            if it.get("mod"):
                svg.add(f'<circle cx="{(lx1 + lx2) / 2:.1f}" cy="{ly - 9:.1f}" r="7" '
                        f'fill="#e8f0e4" stroke="#3d8a46" stroke-width="0.9"/>')
                svg.add(f'<text x="{(lx1 + lx2) / 2:.1f}" y="{ly - 6:.1f}" text-anchor="middle" '
                        f'font-size="8" fill="#2c6333">{esc(it["mod"])}</text>')
        else:
            svg.add(f'<rect x="{lx1}" y="{ly - 8}" width="18" height="13" rx="3" '
                    f'fill="{it.get("fill", "#ffffff")}" stroke="{it.get("stroke", "#333333")}" '
                    f'stroke-width="1.2"/>')
        svg.add(f'<text x="{lx2 + 8}" y="{cy - 2:.1f}" font-size="{fs}" '
                f'fill="#1a1a1a">{esc(it.get("label", ""))}</text>')
    for s in scales:
        cy += row_h
        ly = cy - fs * 0.35
        if s["type"] == "fill_scale":
            lo, hi = s["colors"]
            gid = stable_id({"label": s["label"], "domain": s.get("domain"),
                             "colors": s["colors"]}, prefix="grad")
            svg.add(f'<defs><linearGradient id="{gid}" '
                    f'x1="0" y1="0" x2="1" y2="0">'
                    f'<stop offset="0" stop-color="{lo}"/><stop offset="1" stop-color="{hi}"/>'
                    f'</linearGradient></defs>')
            svg.add(f'<rect x="{x + pad}" y="{ly - 8}" width="46" height="11" '
                    f'fill="url(#{gid})" stroke="#666666" stroke-width="0.6"/>')
            if s.get("domain"):
                svg.add(f'<text x="{x + pad}" y="{ly + 11:.1f}" font-size="{fs - 2.5}" '
                        f'fill="#555555">{esc(s["domain"][0])}</text>')
                svg.add(f'<text x="{x + pad + 46}" y="{ly + 11:.1f}" text-anchor="end" '
                        f'font-size="{fs - 2.5}" fill="#555555">{esc(s["domain"][1])}</text>')
        else:
            r_lo, r_hi = s["range"]
            for i, wv in enumerate((r_lo, (r_lo + r_hi) / 2, r_hi)):
                svg.add(f'<rect x="{x + pad + i * 17}" y="{ly - 8}" width="13" height="11" '
                        f'fill="#ffffff" stroke="#333333" stroke-width="{wv}"/>')
        svg.add(f'<text x="{x + pad + 54}" y="{cy - 2:.1f}" font-size="{fs}" '
                f'fill="#1a1a1a">{esc(s["label"])}</text>')
    svg.add("</g>")


def validate_topology(nodes, lanes, warnings):
    membranes = [ln for ln in lanes if ln.get("style") == "membrane"]
    lanes_by_id = {ln.get("id"): ln for ln in lanes}
    for n in nodes:
        if n.get("transmembrane"):
            ok = False
            for m in membranes:
                horiz = n["x"] < m["x"] + m["w"] and m["x"] < n["x"] + n["w"]
                band = 14.0
                top = abs((n["y"] + n["h"] / 2) - m["y"]) <= band + n["h"] / 2
                bot = abs((n["y"] + n["h"] / 2) - (m["y"] + m["h"])) <= band + n["h"] / 2
                spans = n["y"] < m["y"] + m["h"] and n["y"] + n["h"] > m["y"]
                if horiz and (top or bot or spans):
                    ok = True
            if not ok:
                warnings.append(f"node '{n.get('id')}' is declared transmembrane but does not "
                                f"straddle any membrane lane band")
        grp = n.get("group")
        if grp and grp in lanes_by_id:
            ln = lanes_by_id[grp]
            inside = (n["x"] >= ln["x"] and n["y"] >= ln["y"] and
                      n["x"] + n["w"] <= ln["x"] + ln["w"] and n["y"] + n["h"] <= ln["y"] + ln["h"])
            if not inside and not n.get("transmembrane"):
                warnings.append(f"node '{n.get('id')}' declared in compartment '{grp}' "
                                f"but its box is not fully inside that lane")
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            if (a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and
                    a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]):
                warnings.append(f"nodes '{a['id']}' and '{b['id']}' bounding boxes overlap")


def legend_geometry(legend, enc):
    """Estimate the full legend box, including automatically appended scales."""
    x, y = legend.get("x", 20), legend.get("y", 20)
    fs = float(legend.get("font_size", 11))
    items = list(legend.get("items", []))
    scales = int(bool(enc.get("fill_scale"))) + int(bool(enc.get("border_scale")))
    row_h, pad = fs * 1.9, 9.0
    title_h = fs * 1.7 if legend.get("title") else 0.0
    labels = [it.get("label", "") for it in items]
    if enc.get("fill_scale"):
        labels.append(enc["fill_scale"].get("label", "value"))
    if enc.get("border_scale"):
        labels.append(enc["border_scale"].get("label", "significance"))
    if legend.get("title"):
        labels.append(legend["title"])
    w_est = max([est_text_width(t, fs) for t in labels] + [60.0]) + 64 + 2 * pad
    h_est = title_h + (len(items) + scales) * row_h + 2 * pad
    return x, y, w_est, h_est


# ---------------- safe layout auto-fix (opt-in --auto-fix) ----------------

AUTOFIX_MARGIN = 12.0


def _node_rect(n):
    return (n["x"], n["y"], n["x"] + n["w"], n["y"] + n["h"])


def _rects_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _seg_rect_hit(p, q, r):
    """Liang-Barsky clip: True when segment p->q crosses the rect interior."""
    x0, y0 = p
    x1, y1 = q
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, x0 - r[0]), (dx, r[2] - x0),
                   (-dy, y0 - r[1]), (dy, r[3] - y0)):
        if pp == 0:
            if qq < 0:
                return False
            continue
        t = qq / pp
        if pp < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return t1 > t0


def _path_hits(points, nodes_by_id, exclude_ids):
    """Ids of nodes whose bbox interior is crossed by the polyline."""
    hits = []
    for nid, n in nodes_by_id.items():
        if nid in exclude_ids:
            continue
        r = _node_rect(n)
        for p, q in zip(points, points[1:]):
            if _seg_rect_hit(p, q, r):
                hits.append(nid)
                break
    return hits


def _label_bbox(cx, cy, text, fs):
    w = est_text_width(text, fs)
    return (cx - w / 2.0, cy - fs * 1.15, cx + w / 2.0, cy + fs * 0.35)


def _bbox_hits_nodes(bbox, nodes_by_id):
    return [nid for nid, n in nodes_by_id.items()
            if _rects_overlap(bbox, _node_rect(n))]


def _longest_seg(points):
    """(unit dx, unit dy, p, q) of the longest polyline segment."""
    best = (0.0, 1.0, 0.0, points[0], points[-1])
    for p, q in zip(points, points[1:]):
        d = math.hypot(q[0] - p[0], q[1] - p[1])
        if d > best[0]:
            best = (d, (q[0] - p[0]) / d, (q[1] - p[1]) / d, p, q)
    return best[1], best[2], best[3], best[4]


def _candidate_routes(x1, y1, x2, y2, blockers):
    """Candidate polylines around blocking nodes; scored best-first later."""
    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    routes = {
        "straight": [(x1, y1), (x2, y2)],
        "elbow_h": [(x1, y1), (mx, y1), (mx, y2), (x2, y2)],
        "elbow_v": [(x1, y1), (x1, my), (x2, my), (x2, y2)],
    }
    if blockers:
        top = min(r[1] for r in blockers) - 14.0
        bottom = max(r[3] for r in blockers) + 14.0
        left = min(r[0] for r in blockers) - 14.0
        right = max(r[2] for r in blockers) + 14.0
        routes.update({
            "detour_top": [(x1, y1), (mx, top), (x2, y2)],
            "detour_bottom": [(x1, y1), (mx, bottom), (x2, y2)],
            "detour_left": [(x1, y1), (left, my), (x2, y2)],
            "detour_right": [(x1, y1), (right, my), (x2, y2)],
            "u_top": [(x1, y1), (x1, top), (x2, top), (x2, y2)],
            "u_bottom": [(x1, y1), (x1, bottom), (x2, bottom), (x2, y2)],
            "u_left": [(x1, y1), (left, y1), (left, y2), (x2, y2)],
            "u_right": [(x1, y1), (right, y1), (right, y2), (x2, y2)],
        })
    return routes


def _route_score(points, nodes_by_id, exclude_ids, canvas):
    hits = _path_hits(points, nodes_by_id, exclude_ids)
    length = sum(math.hypot(q[0] - p[0], q[1] - p[1])
                 for p, q in zip(points, points[1:]))
    W, H = canvas
    outside = sum(1 for x, y in points if x < 0 or y < 0 or x > W or y > H)
    return (len(hits) + 10 * outside, length)


def _record_fix(warnings, action, target, before, after, note=None):
    """Log one applied repair; phrasing stays advisory (never delivery-blocking)."""
    msg = f"auto_fix {action}: {target} moved from {before} to {after}"
    if note:
        msg += f" ({note})"
    warnings.append({"auto_fix": action, "target": target,
                     "before": before, "after": after, "message": msg})


def _edge_points(e, a, b):
    """Polyline approximation of the edge as drawn, plus the label anchor (lx, ly)."""
    ax, ay = node_center(a)
    bx, by = node_center(b)
    x1, y1 = border_point(a, bx, by)
    x2, y2 = border_point(b, ax, ay)
    if e.get("route") == "arc":
        curv = float(e.get("arc", 60))
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        nx, ny = -(y2 - y1), (x2 - x1)
        ln = math.hypot(nx, ny) or 1.0
        cxp, cyp = mx + nx / ln * curv, my + ny / ln * curv
        pts = [((1 - t) ** 2 * x1 + 2 * (1 - t) * t * cxp + t * t * x2,
                (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cyp + t * t * y2)
               for t in [i / 12.0 for i in range(13)]]
        return pts, (mx + cxp) / 2.0, (my + cyp) / 2.0
    if e.get("route") == "elbow":
        mx = (x1 + x2) / 2.0
        return [(x1, y1), (mx, y1), (mx, y2), (x2, y2)], mx, (y1 + y2) / 2.0
    return [(x1, y1), (x2, y2)], (x1 + x2) / 2.0, (y1 + y2) / 2.0


def _free_label_pos(default_xy, points, text, fs, nodes_by_id, placed_boxes):
    """Nearest collision-free label position (perpendicular, then along the
    longest segment); None when every candidate still collides."""
    ux, uy, _, _ = _longest_seg(points)
    nx, ny = -uy, ux
    cx, cy = default_xy
    candidates = [(cx, cy)]
    for k in (8, 12, 16, 22, 30, 40, 52):
        for sign in (1.0, -1.0):
            candidates.append((cx + sign * nx * k, cy + sign * ny * k))
    for k in (10, 18, 28, 40):
        for sign in (1.0, -1.0):
            candidates.append((cx + sign * ux * k, cy + sign * uy * k))
    for px, py in candidates:
        bb = _label_bbox(px, py, text, fs)
        if _bbox_hits_nodes(bb, nodes_by_id):
            continue
        if any(_rects_overlap(bb, other) for other in placed_boxes):
            continue
        return (px, py), bb
    return None, _label_bbox(cx, cy, text, fs)


def _auto_fix_edges(spec, nodes_by_id, W, H, warnings):
    """Reroute edges passing through unrelated nodes and move colliding edge
    labels. Only geometry is touched; kind/evidence/source/label text never change.
    Irreparable cases are re-reported as blocking warnings."""
    placed_boxes = []
    for e in spec.get("edges", []):
        a = nodes_by_id.get(e.get("from"))
        b = nodes_by_id.get(e.get("to"))
        if a is None or b is None or e.get("from") == e.get("to"):
            continue
        exclude = {e.get("from"), e.get("to")}
        points, lx, ly = _edge_points(e, a, b)
        hits = _path_hits(points, nodes_by_id, exclude)
        if hits:
            blockers = [_node_rect(nodes_by_id[nid]) for nid in hits]
            routes = _candidate_routes(points[0][0], points[0][1],
                                       points[-1][0], points[-1][1], blockers)
            name, best = min(routes.items(),
                             key=lambda kv: _route_score(kv[1], nodes_by_id,
                                                         exclude, (W, H)))
            leftover = _path_hits(best, nodes_by_id, exclude)
            if not leftover:
                e["_route_points"] = best
                _record_fix(warnings, "reroute_edge",
                            f"edge {e.get('from')}->{e.get('to')}",
                            [[round(px, 1), round(py, 1)] for px, py in points],
                            [[round(px, 1), round(py, 1)] for px, py in best],
                            f"via {name}; was passing through node(s) {hits}")
                points = best
                ux, uy, p, q = _longest_seg(points)
                lx, ly = (p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0
            else:
                warnings.append(f"edge {e.get('from')}->{e.get('to')} crosses node(s) "
                                f"{hits}; auto_fix could not find a clear route "
                                f"(best candidate '{name}' still crosses {leftover})")
        label = e.get("label", "")
        evidence = e.get("evidence", "strong")
        if evidence not in EVIDENCE_DASH:
            evidence = "strong"
        if evidence == "uncertain":
            label = (label + " ?").strip()
        if not label:
            continue
        fs = float(e.get("font_size", 11))
        bb = _label_bbox(lx, ly - 5, label, fs)
        nhits = _bbox_hits_nodes(bb, nodes_by_id)
        lhit = any(_rects_overlap(bb, other) for other in placed_boxes)
        if nhits or lhit:
            pos, bb2 = _free_label_pos((lx, ly - 5), points, label, fs,
                                       nodes_by_id, placed_boxes)
            if pos is not None:
                e["_label_xy"] = pos
                _record_fix(warnings, "move_label",
                            f"edge label '{label}' on {e.get('from')}->{e.get('to')}",
                            {"x": round(lx, 1), "y": round(ly - 5, 1)},
                            {"x": round(pos[0], 1), "y": round(pos[1], 1)},
                            "repositioned to clear node(s)/label(s)")
                bb = bb2
            elif nhits:
                warnings.append(f"edge label '{label}' on {e.get('from')}->{e.get('to')} "
                                f"collides with node(s) {nhits}; auto_fix could not "
                                f"find a clear position")
            else:
                warnings.append(f"edge label '{label}' on {e.get('from')}->{e.get('to')} "
                                f"overlaps another edge label; auto_fix could not "
                                f"find a clear position")
        placed_boxes.append(bb)


def auto_fix_layout(spec, W, H, warnings):
    """Opt-in geometry-only repairs, applied before the standard layout/delivery
    checks rerun: clamp nodes into the canvas (and their declared compartment lane,
    unless transmembrane), clamp panel labels and the legend into the canvas,
    reroute edges around unrelated nodes and move colliding edge labels. Every
    repair is recorded as an auto_fix entry with before/after coordinates.
    Entity/relation/source/data fields and scientific text are never modified."""
    margin = AUTOFIX_MARGIN
    nodes = spec.get("nodes", [])
    lanes = {ln.get("id"): ln for ln in spec.get("lanes", [])}
    for n in nodes:
        x0, y0 = n["x"], n["y"]
        grp = n.get("group")
        if grp and grp in lanes and not n.get("transmembrane"):
            ln = lanes[grp]
            if not (ln["x"] <= n["x"] and ln["y"] <= n["y"] and
                    n["x"] + n["w"] <= ln["x"] + ln["w"] and
                    n["y"] + n["h"] <= ln["y"] + ln["h"]):
                lm = 4.0
                n["x"] = min(max(n["x"], ln["x"] + lm),
                             max(ln["x"] + ln["w"] - n["w"] - lm, ln["x"] + lm))
                n["y"] = min(max(n["y"], ln["y"] + lm),
                             max(ln["y"] + ln["h"] - n["h"] - lm, ln["y"] + lm))
        r = _node_rect(n)
        if r[0] < 0 or r[1] < 0 or r[2] > W or r[3] > H:
            n["x"] = min(max(n["x"], margin), max(W - n["w"] - margin, margin))
            n["y"] = min(max(n["y"], margin), max(H - n["h"] - margin, margin))
        if (n["x"], n["y"]) != (x0, y0):
            _record_fix(warnings, "clamp_node", f"node '{n.get('id')}'",
                        {"x": x0, "y": y0}, {"x": n["x"], "y": n["y"]},
                        "repositioned into canvas/lane bounds")
    for p in spec.get("panels", []):
        px, py = p.get("x", 12), p.get("y", 24)
        if px < 0 or py < 0 or px > W or py > H:
            nx = min(max(px, margin), W - margin)
            ny = min(max(py, margin), H - margin)
            p["x"], p["y"] = nx, ny
            _record_fix(warnings, "clamp_panel", f"panel '{p.get('label', '')}'",
                        {"x": px, "y": py}, {"x": nx, "y": ny},
                        "repositioned into canvas")
    legend = spec.get("legend")
    if legend:
        lx, ly, lw, lh = legend_geometry(legend, spec.get("encoding", {}))
        if lx < 0 or ly < 0 or lx + lw > W or ly + lh > H:
            sx = min(max(lx, margin), max(W - lw - margin, margin))
            sy = min(max(ly, margin), max(H - lh - margin, margin))
            legend["x"], legend["y"] = sx, sy
            _record_fix(warnings, "clamp_legend", "legend",
                        {"x": lx, "y": ly}, {"x": sx, "y": sy},
                        "repositioned into canvas")
    nodes_by_id = {n["id"]: n for n in nodes if n.get("id")}
    _auto_fix_edges(spec, nodes_by_id, W, H, warnings)
    return warnings


def validate_layout(spec, nodes, lanes, enc, W, H, warnings):
    for n in nodes:
        if n["x"] < 0 or n["y"] < 0 or n["x"] + n["w"] > W or n["y"] + n["h"] > H:
            warnings.append(f"node '{n.get('id')}' extends outside the canvas")
    for ln in lanes:
        if ln["x"] < 0 or ln["y"] < 0 or ln["x"] + ln["w"] > W or ln["y"] + ln["h"] > H:
            warnings.append(f"lane '{ln.get('id')}' extends outside the canvas")
    legend = spec.get("legend")
    if legend or enc.get("fill_scale") or enc.get("border_scale"):
        lx, ly, lw, lh = legend_geometry(legend or {}, enc)
        if lx < 0 or ly < 0 or lx + lw > W or ly + lh > H:
            warnings.append(f"legend extends outside the canvas "
                            f"(bbox x={lx}..{lx + lw:.0f}, y={ly}..{ly + lh:.0f})")
    # Plain flow arrows are self-explanatory in this family; all other used
    # interaction kinds must be explained when a legend is present or absent.
    used = {e.get("kind", "activate") for e in spec.get("edges", [])} - {"flow"}
    explained = {it.get("kind") for it in (legend or {}).get("items", [])
                 if it.get("kind") in EDGE_KINDS}
    missing = sorted(used - explained)
    redundant = sorted(explained - {e.get("kind", "activate")
                                    for e in spec.get("edges", [])})
    if missing:
        warnings.append(f"legend_missing: interaction kinds absent from legend: {missing}")
    if redundant:
        warnings.append(f"legend_redundant: legend interaction kinds not used on canvas: "
                        f"{redundant}")


def build_svg(spec, font_family, auto_fix=False):
    warnings = []
    font_warning = cjk_font_warning(json.dumps(spec, ensure_ascii=False))
    if font_warning:
        warnings.append(font_warning)
    canvas = spec.get("canvas", {})
    W = float(canvas.get("width", 800))
    H = float(canvas.get("height", 600))
    if auto_fix:
        # geometry-only repairs; the standard checks below rerun on the result
        auto_fix_layout(spec, W, H, warnings)
    nodes, enc = apply_encodings(spec, warnings)
    ids = [n.get("id") for n in nodes]
    if len(ids) != len(set(ids)) or any(not i for i in ids):
        raise SystemExit("ERROR: node ids must be unique and non-empty")
    if len(nodes) > 15:
        warnings.append(f"{len(nodes)} nodes: figure may be unreadable; "
                        f"consider splitting into sub-figures by compartment/branch")
    nodes_by_id = {n["id"]: n for n in nodes}

    svg = Svg()
    svg.add('<?xml version="1.0" encoding="UTF-8"?>')
    svg.add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
            f'viewBox="0 0 {W:.0f} {H:.0f}" font-family="{esc(font_family)}">')
    svg.add(defs_markers())
    svg.add(f'<rect id="canvas-bg" x="0" y="0" width="{W:.0f}" height="{H:.0f}" '
            f'fill="{canvas.get("background", "#ffffff")}"/>')

    svg.add('<g id="layer-panels">')
    for p in spec.get("panels", []):
        svg.add(f'<text x="{p.get("x", 12)}" y="{p.get("y", 24)}" '
                f'font-size="{float(p.get("font_size", 16))}" font-weight="bold" '
                f'fill="#111111">{esc(p.get("label", ""))}</text>')
    if spec.get("title"):
        svg.add(f'<text x="12" y="{H - 12:.0f}" font-size="13" fill="#333333">'
                f'{esc(spec["title"])}</text>')
    svg.add("</g>")

    lanes = spec.get("lanes", [])
    svg.add('<g id="layer-compartments">')
    for ln in lanes:
        draw_lane(svg, ln)
    svg.add("</g>")

    validate_layout(spec, nodes, lanes, enc, W, H, warnings)
    validate_topology(nodes, lanes, warnings)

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

    if spec.get("legend") or enc.get("fill_scale") or enc.get("border_scale"):
        draw_legend(svg, spec.get("legend", {}), enc)

    svg.add("</svg>")
    return svg.text(), warnings


def build_fingerprint(spec, spec_path, out_path, font_family, ledger, ledger_path,
                      data_paths, asset_paths, auto_fix=False):
    inputs = [file_record(spec_path, "spec", spec)]
    if ledger_path:
        inputs.append(file_record(ledger_path, "ledger", ledger))
    inputs.extend(file_record(path, "data") for path in data_paths)
    inputs.extend(file_record(path, "asset") for path in asset_paths)
    layout = {"canvas": spec.get("canvas", {}), "lanes": spec.get("lanes", [])}
    style = {"defaults": DEFAULTS, "edge_kinds": EDGE_KINDS,
             "evidence_dash": EVIDENCE_DASH}
    font = {"requested_family": font_family, "actual_family": font_family,
            "parameters": {"default_font_size": DEFAULTS["font_size"],
                           "sublabel_scale": 0.82, "line_height": 1.22}}
    payload = make_fingerprint(
        "pathway_build.py", BUILDER_VERSION, stdlib_renderer("pathway_build.py"),
        {"spec": spec, "ledger": ledger, "layout": layout, "style": style},
        inputs, font, {"auto_fix": bool(auto_fix),
                       "text_width_model": "CJK=1em, space=.32em, other=.56em"})
    return write_fingerprint(out_path, payload)


def main():
    ap = argparse.ArgumentParser(description="Build layered editable SVG pathway diagram from spec JSON.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--font", default="Arial, Helvetica, sans-serif")
    ap.add_argument("--ledger", default=None,
                    help="optional ledger JSON to bind into the reproducibility fingerprint")
    ap.add_argument("--data", action="append", default=[],
                    help="optional source data path; repeat to hash each exact file")
    ap.add_argument("--asset", action="append", default=[],
                    help="optional source image/asset path; repeat to hash each exact file")
    ap.add_argument("--warnings-out", default=None)
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 after writing outputs if delivery-blocking layout issues exist")
    ap.add_argument("--auto-fix", action="store_true",
                    help="apply safe geometry-only repairs before the layout/delivery "
                         "checks rerun: clamp nodes/panels/legend into canvas or lane "
                         "bounds, move colliding edge labels, reroute edges around "
                         "unrelated nodes; every repair is recorded as an auto_fix "
                         "entry in the warnings report")
    args = ap.parse_args()
    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    ledger = None
    if args.ledger:
        with open(args.ledger, encoding="utf-8") as fh:
            ledger = json.load(fh)
    text, warnings = build_svg(spec, args.font, auto_fix=args.auto_fix)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    policy = delivery_fields(warnings)
    if args.warnings_out:
        with open(args.warnings_out, "w", encoding="utf-8") as fh:
            json.dump({"warnings": warnings, **policy}, fh, ensure_ascii=False, indent=2)
    build_fingerprint(spec, args.spec, args.out + ".fingerprint.json", args.font,
                      ledger, args.ledger, args.data, args.asset, args.auto_fix)
    if args.strict_layout and policy["delivery_errors"]:
        print(f"DELIVERY_BLOCKED: {len(policy['delivery_errors'])} layout error(s); "
              f"see warnings report or stderr", file=sys.stderr)
        raise SystemExit(2)
    print(f"OK: wrote {args.out} ({len(warnings)} warning(s))")


if __name__ == "__main__":
    main()
