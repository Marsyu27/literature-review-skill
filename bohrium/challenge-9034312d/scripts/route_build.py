#!/usr/bin/env python3
"""route_build.py -- build a layered, editable SVG apparatus / process-flow / technical-route diagram.

Part of the apparatus-route-studio skill. Pure Python 3 stdlib.

Features (references/apparatus-grammar.md, technical-route.md):
  * parts with named ports: small squares on the node border (side N/E/S/W + offset)
  * port-to-port connections; medium-typed line styles:
      material    = thick dark solid arrow
      energy      = orange solid arrow
      information = blue dashed open arrow
  * step-number badges on nodes (circled numbers matching ledger step seq)
  * recycle / loop-back edges via route "arc"; orthogonal routing via "elbow"
  * stage lanes and milestone diamonds for technical roadmaps
  * every node/edge may carry "source_id" (embedded as data-source) for traceability

Spec schema: references/spec-schema.md.
"""
import argparse
import json
import math
import sys
import xml.sax.saxutils as su

NODE_SHAPES = {"box", "round", "ellipse", "diamond", "cylinder"}
MEDIA = {
    # medium -> (stroke, width, dash, marker)
    "material":    ("#3a3a3a", 3.0, None,  "mk-arrow"),
    "energy":      ("#c46a1b", 2.0, None,  "mk-arrow"),
    "information": ("#2f6f9f", 1.6, "6 4", "mk-open"),
}
ROLES = {"main", "split", "merge", "recycle", "waste", "utility"}
DEFAULTS = {"node_fill": "#ffffff", "node_stroke": "#333333", "text_color": "#1a1a1a",
            "lane_fill": "#f4f7fb", "lane_stroke": "#9db3c8", "font_size": 13}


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


class Svg:
    def __init__(self):
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def text(self):
        return "\n".join(self.parts)


def port_point(n, port):
    """Absolute position of a port on the node border."""
    side = port.get("side", "E")
    off = float(port.get("offset", 0.5))
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    if side == "N":
        return x + w * off, y
    if side == "S":
        return x + w * off, y + h
    if side == "W":
        return x, y + h * off
    return x + w, y + h * off  # E


def find_port(n, port_id):
    """port_id is 'NODE.PORT'; accept bare 'PORT' too."""
    local = port_id.split(".", 1)[1] if "." in port_id else port_id
    for p in n.get("ports", []):
        if p.get("id") == local or p.get("id") == port_id:
            return p
    return None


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
    svg.add(f'<g id="node-{esc(n["id"])}" class="node"{src}>')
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
        ry = min(10.0, h / 5.0)
        svg.add(f'<path d="M {x} {y + ry} A {w / 2} {ry} 0 0 1 {x + w} {y + ry} '
                f'L {x + w} {y + h - ry} A {w / 2} {ry} 0 0 1 {x} {y + h - ry} Z" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
        svg.add(f'<path d="M {x} {y + ry} A {w / 2} {ry} 0 0 0 {x + w} {y + ry}" '
                f'fill="none" stroke="{stroke}" stroke-width="{sw}"/>')
    label_lines = wrap_label(n.get("label", n.get("id", "")), fs, max(w - 12, 12))
    lines = list(label_lines)
    if n.get("sublabel"):
        lines += wrap_label(n["sublabel"], fs * 0.8, max(w - 12, 12))
    block_h = len(lines) * fs * 1.22
    ty = y + h / 2 - block_h / 2 + fs * 0.92
    for i, ln in enumerate(lines):
        sub = bool(n.get("sublabel")) and i >= len(label_lines)
        size = fs * (0.8 if sub else 1.0)
        if est_text_width(ln, size) > w - 6:
            warnings.append(f"node {n.get('id')}: label '{ln}' may overflow")
        svg.add(f'<text x="{x + w / 2}" y="{ty + i * fs * 1.22:.1f}" text-anchor="middle" '
                f'font-size="{size:.1f}" fill="{tcol}">{esc(ln)}</text>')
    # step-number badge (matches ledger step seq)
    if n.get("step") is not None:
        bx, by, br = x + 12, y + 12, 10
        svg.add(f'<circle cx="{bx}" cy="{by}" r="{br}" fill="#2f4f7f" stroke="#ffffff" '
                f'stroke-width="1.2"/>')
        svg.add(f'<text x="{bx}" y="{by + 3.6:.1f}" text-anchor="middle" font-size="11" '
                f'font-weight="bold" fill="#ffffff">{esc(n["step"])}</text>')
    # ports: small squares + names
    for p in n.get("ports", []):
        px, py = port_point(n, p)
        svg.add(f'<rect x="{px - 4}" y="{py - 4}" width="8" height="8" '
                f'fill="#ffffff" stroke="{stroke}" stroke-width="1.1"/>')
        if p.get("name"):
            anchor = "end" if p.get("side") == "W" else "start"
            dx = -7 if p.get("side") == "W" else (7 if p.get("side") == "E" else 0)
            dy = -6 if p.get("side") == "N" else (11 if p.get("side") == "S" else 3)
            svg.add(f'<text x="{px + dx}" y="{py + dy}" '
                    f'{"text-anchor=" + chr(34) + anchor + chr(34) if p.get("side") in ("W", "E") else "text-anchor=" + chr(34) + "middle" + chr(34)} '
                    f'font-size="8.5" fill="#555555">{esc(p["name"])}</text>')
    svg.add("</g>")


def draw_edge(svg, e, nodes_by_id, warnings):
    medium = e.get("medium", "material")
    if medium not in MEDIA:
        raise SystemExit(f"ERROR: edge {e.get('from')}->{e.get('to')}: unknown medium "
                         f"'{medium}'. Allowed: {sorted(MEDIA)}")
    role = e.get("role", "main")
    if role not in ROLES:
        warnings.append(f"edge {e.get('from')}->{e.get('to')}: unknown role '{role}'")
    a = nodes_by_id.get(e.get("from"))
    b = nodes_by_id.get(e.get("to"))
    if a is None or b is None:
        raise SystemExit(f"ERROR: edge references missing node: {e.get('from')} -> {e.get('to')}")
    color, sw, dash, marker = MEDIA[medium]
    sw = float(e.get("stroke_width", sw))
    # endpoints: prefer named ports, else node border toward the other center
    pa = find_port(a, e.get("from_port", "")) if e.get("from_port") else None
    pb = find_port(b, e.get("to_port", "")) if e.get("to_port") else None
    if e.get("from_port") and pa is None:
        warnings.append(f"edge {e.get('from')}->{e.get('to')}: from_port "
                        f"'{e['from_port']}' not found on node '{a['id']}', using border")
    if e.get("to_port") and pb is None:
        warnings.append(f"edge {e.get('from')}->{e.get('to')}: to_port "
                        f"'{e['to_port']}' not found on node '{b['id']}', using border")
    if pa:
        x1, y1 = port_point(a, pa)
    else:
        bx, by = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        x1, y1 = _border(a, bx, by)
    if pb:
        x2, y2 = port_point(b, pb)
    else:
        ax, ay = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
        x2, y2 = _border(b, ax, ay)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    mk_attr = f' marker-end="url(#{marker})"' if marker else ""
    src = f' data-source="{esc(e["source_id"])}"' if e.get("source_id") else ""
    svg.add(f'<g id="edge-{esc(e.get("from"))}-{esc(e.get("to"))}" '
            f'class="edge medium-{medium} role-{role}"{src}>')
    route = e.get("route", "elbow" if (pa or pb) else "straight")
    if route == "arc":
        curv = float(e.get("arc", 60))
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        nx, ny = -(y2 - y1), (x2 - x1)
        ln = math.hypot(nx, ny) or 1.0
        cxp, cyp = mx + nx / ln * curv, my + ny / ln * curv
        svg.add(f'<path d="M {x1:.1f} {y1:.1f} Q {cxp:.1f} {cyp:.1f} {x2:.1f} {y2:.1f}" '
                f'fill="none" stroke="{color}" stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = (mx + cxp) / 2.0, (my + cyp) / 2.0
    elif route == "elbow":
        if pa and pa.get("side") in ("N", "S") or (pb and pb.get("side") in ("N", "S")
                                                   and not pa):
            my = (y1 + y2) / 2.0
            d = f"M {x1:.1f} {y1:.1f} L {x1:.1f} {my:.1f} L {x2:.1f} {my:.1f} L {x2:.1f} {y2:.1f}"
        else:
            mx = (x1 + x2) / 2.0
            d = f"M {x1:.1f} {y1:.1f} L {mx:.1f} {y1:.1f} L {mx:.1f} {y2:.1f} L {x2:.1f} {y2:.1f}"
        svg.add(f'<path d="{d}" fill="none" stroke="{color}" '
                f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    else:
        svg.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                f'stroke="{color}" stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    if e.get("label"):
        svg.add(f'<text x="{lx:.1f}" y="{ly - 5:.1f}" text-anchor="middle" '
                f'font-size="{float(e.get("font_size", 10.5))}" fill="{color}">{esc(e["label"])}</text>')
    svg.add("</g>")


def _border(n, tx, ty):
    cx, cy = n["x"] + n["w"] / 2.0, n["y"] + n["h"] / 2.0
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    hw, hh = n["w"] / 2.0, n["h"] / 2.0
    ts = [hw / abs(dx)] if dx else []
    if dy:
        ts.append(hh / abs(dy))
    t = min(ts) if ts else 0.0
    return cx + dx * t, cy + dy * t


def defs_markers():
    return """<defs>
<marker id="mk-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10 z" fill="#3a3a3a"/>
</marker>
<marker id="mk-open" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10" fill="none" stroke="#2f6f9f" stroke-width="1.6"/>
</marker>
</defs>"""


def draw_legend(svg, legend):
    x, y = legend.get("x", 20), legend.get("y", 20)
    fs = float(legend.get("font_size", 11))
    items = legend.get("items", [])
    row_h = fs * 1.9
    pad = 9.0
    title_h = fs * 1.7 if legend.get("title") else 0.0
    labels = [it.get("label", "") for it in items] + ([legend["title"]] if legend.get("title") else [])
    w_est = max([est_text_width(t, fs) for t in labels] + [60.0]) + 64 + 2 * pad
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
        medium = it.get("medium")
        if medium in MEDIA:
            color, sw, dash, marker = MEDIA[medium]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            mk_attr = f' marker-end="url(#{marker})"' if marker else ""
            svg.add(f'<line x1="{lx1}" y1="{ly}" x2="{lx2}" y2="{ly}" stroke="{color}" '
                    f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        elif it.get("kind") == "step":
            svg.add(f'<circle cx="{lx1 + 9}" cy="{ly}" r="9" fill="#2f4f7f"/>')
            svg.add(f'<text x="{lx1 + 9}" y="{ly + 3.4:.1f}" text-anchor="middle" font-size="10" '
                    f'font-weight="bold" fill="#ffffff">n</text>')
        elif it.get("kind") == "milestone":
            pts = f"{lx1 + 9},{ly - 8} {lx1 + 18},{ly} {lx1 + 9},{ly + 8} {lx1},{ly}"
            svg.add(f'<polygon points="{pts}" fill="{it.get("fill", "#fff3c2")}" '
                    f'stroke="{it.get("stroke", "#8a6d1d")}" stroke-width="1.2"/>')
        else:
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
    nodes = spec.get("nodes", [])
    ids = [n.get("id") for n in nodes]
    if len(ids) != len(set(ids)) or any(not i for i in ids):
        raise SystemExit("ERROR: node ids must be unique and non-empty")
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

    svg.add('<g id="layer-stages">')
    for ln in spec.get("lanes", []):
        dash = ' stroke-dasharray="8 5"' if ln.get("dash") else ""
        svg.add(f'<g id="lane-{esc(ln.get("id", "lane"))}" class="lane">')
        svg.add(f'<rect x="{ln["x"]}" y="{ln["y"]}" width="{ln["w"]}" height="{ln["h"]}" rx="8" '
                f'fill="{ln.get("fill", DEFAULTS["lane_fill"])}" '
                f'stroke="{ln.get("stroke", DEFAULTS["lane_stroke"])}" stroke-width="1.2"{dash}/>')
        if ln.get("label"):
            svg.add(f'<text x="{ln["x"] + 10}" y="{ln["y"] + 17}" font-size="12" '
                    f'font-weight="bold" fill="#3a4a5a">{esc(ln["label"])}</text>')
        svg.add("</g>")
    svg.add("</g>")

    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            if (a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and
                    a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]):
                warnings.append(f"nodes '{a['id']}' and '{b['id']}' bounding boxes overlap")
    for n in nodes:
        if n["x"] < 0 or n["y"] < 0 or n["x"] + n["w"] > W or n["y"] + n["h"] > H:
            warnings.append(f"node '{n.get('id')}' exceeds the canvas")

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
        draw_legend(svg, spec["legend"])

    svg.add("</svg>")
    return svg.text(), warnings


def main():
    ap = argparse.ArgumentParser(description="Build layered editable SVG apparatus/route diagram.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--font", default="Arial, Helvetica, sans-serif")
    ap.add_argument("--warnings-out", default=None)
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
