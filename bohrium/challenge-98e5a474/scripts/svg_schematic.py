#!/usr/bin/env python3
"""svg_schematic.py -- build a layered, editable SVG schematic from a figure spec JSON.

Part of the sci-schematic-studio skill. Pure Python 3 stdlib, no third-party deps.

The spec JSON drives everything; every node/edge may carry "source_id" pointing at a
ledger entry, which is embedded as a data-source attribute for traceability.

Spec schema (see references/figure-spec-schema.md for the full contract):
{
  "canvas":  {"width": 800, "height": 600, "background": "#ffffff"},
  "title":   "optional figure caption drawn at bottom-left (底部图注)",
  "panels":  [{"label": "A", "x": 12, "y": 24, "font_size": 16}],
  "lanes":   [{"id": "cytosol", "label": "Cytosol", "x":..,"y":..,"w":..,"h":..,
               "fill": "#eef4fb", "stroke": "#7a9cc6", "dash": true}],
  "nodes":   [{"id": "egfr", "shape": "round|box|ellipse|diamond|cylinder",
               "label": "EGFR", "sublabel": "receptor", "x":..,"y":..,"w":..,"h":..,
               "fill": "#...", "stroke": "#...", "text_color": "#1a1a1a",
               "font_size": 13, "source_id": "E1"}],
  "edges":   [{"from": "egfr", "to": "ras", "kind": "activate|inhibit|bind|
               translocate|indirect|flow|contains|parallel", "label": "...",
               "route": "straight|elbow (parallel: none|double)", "source_id": "R1"}],
  Controlled vocabulary is loaded from references/relation-kinds.json (--vocab to
  override); parallel defaults to same-layer/no-line, or double solid lines with
  route="double".
  "legend":  {"x":..,"y":..,"title": "Legend",
               "items": [{"kind": "activate", "label": "activation"},
                          {"kind": "node", "fill": "#cde", "stroke": "#369",
                           "label": "kinase"}]}
}
Coordinates are SVG user units (px). Output is layered:
layer-panels / layer-lanes / layer-nodes / layer-edges / layer-legend, real <text>.

Optional auto layout (v1.6): set "layout": {"mode": "auto"} or pass --auto-layout;
nodes/lanes without coordinates are placed by topological layers (sources -> sinks)
and one grid row per lane; parallel components share a layer. --auto-fix applies safe
layout_qa repairs (clamp nodes/legend, move nodes into their lane, enable avoid_nodes).
Labels wrap at spaces first, then hard-break by character (CJK or overlong Latin token);
overflow warnings include suggested node width/height.

Layout QA (v1.3): build_svg runs layout_qa() on every build -- canvas-bounds checks
with clamp suggestions for nodes/lanes/legend, edge-through-node detection, edge-label
collision detection (incl. label-label) and lane/group consistency. All findings go to
warnings (JSON via --warnings-out). Set "avoid_nodes": true on an edge to reroute it
automatically (elbow/detour candidates scored by remaining crossings and length) and
to offset its label along the edge until collision-free.
"""
import argparse
import json
import math
import os
import re
import sys
import xml.sax.saxutils as su

from delivery_policy import cjk_font_warning, delivery_fields
from reproducibility import (file_record, make_fingerprint, stdlib_renderer,
                             write_fingerprint)

BUILDER_VERSION = "1.7.0"

NODE_SHAPES = {"box", "round", "ellipse", "diamond", "cylinder"}

# Single source of truth: references/relation-kinds.json (shared with ledger.py).
# kind -> (dash array or None, marker id, default stroke width). The dict below is
# only an emergency fallback and mirrors that file, including "parallel".
DEFAULT_VOCAB = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "references", "relation-kinds.json")
FALLBACK_EDGE_KINDS = {
    "activate":    (None,   "mk-arrow",  1.8),
    "inhibit":     (None,   "mk-tbar",   1.8),
    "bind":        (None,   "mk-dot",    1.6),
    "translocate": ("7 5",  "mk-open",   1.8),
    "indirect":    ("4 4",  "mk-arrow",  1.6),
    "flow":        (None,   "mk-arrow",  3.0),
    "contains":    (None,   None,        1.2),
    "parallel":    (None,   None,        1.8),
}
FALLBACK_PARALLEL = {"default_route": "none", "allowed_routes": ["none", "double"],
                     "alignment_tolerance_px": 2.0}
EDGE_KINDS = dict(FALLBACK_EDGE_KINDS)
PARALLEL_META = dict(FALLBACK_PARALLEL)


def load_edge_kinds(vocab_path=None):
    """Load edge rendering rules from the shared vocabulary file. Returns
    (edge_kinds, parallel_meta). Falls back to the identical built-in table only
    when the resource file is absent."""
    path = vocab_path or DEFAULT_VOCAB
    if not os.path.exists(path):
        print(f"WARN: vocabulary file not found at {path}; using built-in fallback",
              file=sys.stderr)
        return dict(FALLBACK_EDGE_KINDS), dict(FALLBACK_PARALLEL)
    with open(path, encoding="utf-8") as fh:
        vocab = json.load(fh)
    kinds = {}
    for name, spec in vocab.get("kinds", {}).items():
        kinds[name] = (spec.get("dash"), spec.get("marker"),
                       float(spec.get("stroke_width", 1.8)))
    if not kinds:
        raise SystemExit(f"ERROR: vocabulary file {path} has no kinds")
    parallel = dict(FALLBACK_PARALLEL)
    parallel.update(vocab.get("kinds", {}).get("parallel", {}))
    return kinds, parallel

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


def hard_break_token(token, font_size, max_w):
    """Last-resort character-level break: CJK has no spaces, and an overlong Latin
    token must not silently overflow either."""
    parts, buf = [], ""
    for ch in token:
        trial = buf + ch
        if buf and est_text_width(trial, font_size) > max_w:
            parts.append(buf)
            buf = ch
        else:
            buf = trial
    if buf:
        parts.append(buf)
    return parts or [""]


def wrap_label(text, font_size, max_w):
    """Split explicit newlines; wrap at spaces (Latin words); if a line/token is
    still too wide, hard-break by characters (CJK characters are their own tokens)."""
    out = []
    for raw in str(text).split("\n"):
        if est_text_width(raw, font_size) <= max_w:
            out.append(raw)
            continue
        line = ""
        for tok in raw.split(" "):
            if est_text_width(tok, font_size) > max_w:
                if line:
                    out.append(line)
                    line = ""
                pieces = hard_break_token(tok, font_size, max_w)
                out.extend(pieces[:-1])
                line = pieces[-1]
                continue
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
    label_lines = wrap_label(n.get("label", n.get("id", "")), fs, max(w - 10, 12))
    sub_lines = wrap_label(n["sublabel"], fs * 0.82, max(w - 10, 12)) if n.get("sublabel") else []
    lines = label_lines + sub_lines
    block_h = len(lines) * fs * 1.22
    ty = y + h / 2 - block_h / 2 + fs * 0.92
    max_line_w = 0.0
    for i, ln in enumerate(lines):
        sub = i >= len(label_lines)
        size = fs * (0.82 if sub else 1.0)
        width_est = est_text_width(ln, size)
        max_line_w = max(max_line_w, width_est)
        svg.add(f'<text x="{x + w / 2}" y="{ty + i * fs * 1.22:.1f}" text-anchor="middle" '
                f'font-size="{size:.1f}" fill="{tcol}">{esc(ln)}</text>')
    if max_line_w > w - 6 or block_h > h - 6 or len(lines) > 3:
        sug_w = math.ceil(max(w, max_line_w + 12))
        sug_h = math.ceil(max(h, block_h + 10))
        warnings.append(f"node {n.get('id')}: label overflow risk ({len(lines)} line(s), "
                        f"text ~{max_line_w:.0f}px wide / {block_h:.0f}px high in {w}x{h}); "
                        f"suggested w={sug_w}, h={sug_h}")
    svg.add("</g>")


def draw_parallel(svg, e, a, b, warnings):
    """parallel 的图形语义：默认同层并列、无连线；route="double" 时画双实线连接。"""
    route = e.get("route", PARALLEL_META.get("default_route", "none"))
    allowed = PARALLEL_META.get("allowed_routes", ["none", "double"])
    if route not in allowed:
        raise SystemExit(f"ERROR: parallel edge {e.get('from')}->{e.get('to')}: "
                         f"route must be one of {allowed}, got {route!r}")
    color = e.get("stroke", DEFAULTS["edge_stroke"])
    sw = float(e.get("stroke_width", EDGE_KINDS["parallel"][2]))
    src = f' data-source="{esc(e["source_id"])}"' if e.get("source_id") else ""
    svg.add(f'<g id="edge-{esc(e.get("from"))}-{esc(e.get("to"))}" '
            f'class="edge edge-parallel"{src}>')
    ax, ay = node_center(a)
    bx, by = node_center(b)
    if route == "none":
        tol = float(PARALLEL_META.get("alignment_tolerance_px", 2.0))
        if abs(ay - by) > tol and abs(ax - bx) > tol:
            warnings.append(
                f"parallel edge {e.get('from')}->{e.get('to')}: nodes are not on the same "
                f"layer (|dx|={abs(ax - bx):.1f}, |dy|={abs(ay - by):.1f}); align their "
                f"centers -- no connecting line is drawn by design")
        if e.get("label"):
            fs = float(e.get("font_size", 11))
            svg.add(f'<text x="{(ax + bx) / 2:.1f}" y="{min(ay, by) - 10:.1f}" '
                    f'text-anchor="middle" font-size="{fs}" fill="{color}">'
                    f'{esc(e["label"])}</text>')
        svg.add("</g>")
        return
    # route == "double": two solid parallel lines between the node borders
    x1, y1 = border_point(a, bx, by)
    x2, y2 = border_point(b, ax, ay)
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    off = 2.4
    for sgn in (-1.0, 1.0):
        svg.add(f'<line x1="{x1 + sgn * nx * off:.1f}" y1="{y1 + sgn * ny * off:.1f}" '
                f'x2="{x2 + sgn * nx * off:.1f}" y2="{y2 + sgn * ny * off:.1f}" '
                f'stroke="{color}" stroke-width="{sw}"/>')
    if e.get("label"):
        fs = float(e.get("font_size", 11))
        svg.add(f'<text x="{(x1 + x2) / 2:.1f}" y="{(y1 + y2) / 2 - 8:.1f}" '
                f'text-anchor="middle" font-size="{fs}" fill="{color}">'
                f'{esc(e["label"])}</text>')
    svg.add("</g>")


# ---------------- optional automatic layout ----------------

def auto_layout(spec, warnings):
    """Coarse layout when nodes/lanes have no coordinates: topological layering
    (sources -> sinks) and one row per lane. Only directional relations constrain
    layers; parallel components are unioned onto the same layer, contains is nesting.
    The agent is expected to adjust only local coordinates afterwards."""
    nodes = spec.get("nodes", [])
    if not nodes:
        return
    layout = spec.get("layout", {}) or {}
    cell_w = float(layout.get("cell_w", 200))
    cell_h = float(layout.get("cell_h", 96))
    pad_x = float(layout.get("pad_x", 24))
    pad_y = float(layout.get("pad_y", 34))
    default_w = float(layout.get("node_w", 130))
    default_h = float(layout.get("node_h", 54))

    node_ids = [n["id"] for n in nodes]
    directional = [e for e in spec.get("edges", [])
                   if e.get("kind", "activate") not in ("parallel", "contains")
                   and e.get("from") in node_ids and e.get("to") in node_ids
                   and e.get("from") != e.get("to")]

    # union-find for parallel components (same layer)
    parent = {nid: nid for nid in node_ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for e in spec.get("edges", []):
        if e.get("kind") == "parallel" and e.get("from") in parent and e.get("to") in parent:
            union(e["from"], e["to"])
    comp = {nid: find(nid) for nid in node_ids}

    # Kahn layering on components; leftover cyclic components get the next layer
    comps = sorted(set(comp.values()))
    preds = {c: set() for c in comps}
    succs = {c: set() for c in comps}
    for e in directional:
        a, b = comp[e["from"]], comp[e["to"]]
        if a != b:
            preds[b].add(a)
            succs[a].add(b)
    indeg = {c: len(preds[c]) for c in comps}
    level = {c: 0 for c in comps}
    queue = [c for c in comps if indeg[c] == 0]
    seen = 0
    while queue:
        c = queue.pop(0)
        seen += 1
        for d in succs[c]:
            level[d] = max(level[d], level[c] + 1)
            indeg[d] -= 1
            if indeg[d] == 0:
                queue.append(d)
    if seen < len(comps):
        cyclic = [c for c in comps if c not in set(queue) and indeg.get(c, 0) > 0]
        next_level = max(level.values()) + 1 if level else 0
        for c in comps:
            if indeg.get(c, 0) > 0:
                level[c] = next_level
        warnings.append(f"auto_layout: relation graph contains a cycle; cyclic components "
                        f"placed at layer {next_level}; review directionality")
    node_level = {nid: level[comp[nid]] for nid in node_ids}

    # rows: declared lanes in order, then ungrouped nodes
    lanes = spec.get("lanes", []) or []
    lane_ids = [ln.get("id") for ln in lanes]
    rows = [(ln.get("id"), ln) for ln in lanes]
    if any(n.get("group") not in lane_ids for n in nodes):
        rows.append(("__ungrouped__", None))

    y_cursor = 36.0
    max_cols = 1
    for row_id, lane in rows:
        members = [n for n in nodes if (n.get("group") if row_id != "__ungrouped__" else None)
                   == (row_id if row_id != "__ungrouped__" else None)]
        if row_id == "__ungrouped__":
            members = [n for n in nodes if n.get("group") not in lane_ids]
        if not members and row_id != "__ungrouped__":
            members = []
        levels = {}
        for n in members:
            levels.setdefault(node_level[n["id"]], []).append(n)
        ordered_levels = sorted(levels)
        max_stack = max([len(v) for v in levels.values()] + [1])
        cols = max(len(ordered_levels), 1)
        max_cols = max(max_cols, cols)
        row_w = pad_x * 2 + cols * cell_w
        row_h = pad_y + max_stack * cell_h + 20
        lx, ly = 20.0, y_cursor
        if lane is not None:
            lane.update({"x": lx, "y": ly, "w": row_w, "h": row_h})
        for ci, lev in enumerate(ordered_levels):
            for ri, n in enumerate(levels[lev]):
                n.setdefault("w", default_w)
                n.setdefault("h", default_h)
                n["x"] = lx + pad_x + ci * cell_w
                n["y"] = ly + pad_y + ri * cell_h
                n.setdefault("shape", "round")
        y_cursor += row_h + 16.0

    canvas = spec.setdefault("canvas", {})
    needed_w = 40 + max_cols * cell_w + 2 * pad_x
    needed_h = y_cursor + 30.0
    if not canvas.get("width") or canvas.get("width") < needed_w:
        canvas["width"] = int(math.ceil(needed_w))
    if not canvas.get("height") or canvas.get("height") < needed_h:
        canvas["height"] = int(math.ceil(needed_h))
    warnings.append(f"auto_layout: assigned grid coordinates to {len(nodes)} nodes in "
                    f"{len(rows)} row(s) by topological layers; adjust locally as needed")


# ---------------- geometry QA helpers ----------------

def node_rect(n):
    return (n["x"], n["y"], n["x"] + n["w"], n["y"] + n["h"])


def rects_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def seg_rect_hit(p, q, r):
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


def path_hits(points, nodes_by_id, exclude_ids):
    """Ids of nodes whose bbox interior is crossed by the polyline."""
    hits = []
    for nid, n in nodes_by_id.items():
        if nid in exclude_ids:
            continue
        r = node_rect(n)
        for p, q in zip(points, points[1:]):
            if seg_rect_hit(p, q, r):
                hits.append(nid)
                break
    return hits


def label_bbox(cx, cy, text, fs):
    w = est_text_width(text, fs)
    return (cx - w / 2.0, cy - fs * 1.15, cx + w / 2.0, cy + fs * 0.35)


def bbox_hits_nodes(bbox, nodes_by_id, exclude_ids=()):
    return [nid for nid, n in nodes_by_id.items()
            if nid not in exclude_ids and rects_overlap(bbox, node_rect(n))]


def longest_seg_mid(points):
    best = (0.0, points[0], points[-1])
    for p, q in zip(points, points[1:]):
        d = math.hypot(q[0] - p[0], q[1] - p[1])
        if d > best[0]:
            best = (d, p, q)
    p, q = best[1], best[2]
    return ((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0, p, q)


def place_label_avoid(points, text, fs, nodes_by_id, exclude_ids, warnings, edge_tag):
    """Place an edge label at the longest segment midpoint; if it collides with a
    node, offset it perpendicular to that segment until collision-free."""
    cx, cy, p, q = longest_seg_mid(points)
    dx, dy = q[0] - p[0], q[1] - p[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    candidates = [(cx, cy - 4.0)]
    for k in (8, 12, 16, 22, 30, 40):
        for sign in (1.0, -1.0):
            candidates.append((cx + sign * nx * k, cy - 4.0 + sign * ny * k))
    for px, py in candidates:
        if not bbox_hits_nodes(label_bbox(px, py, text, fs), nodes_by_id, exclude_ids):
            return px, py
    warnings.append(f"{edge_tag}: label '{text}' collides with node(s) even after offset")
    return cx, cy - 4.0


def candidate_routes(x1, y1, x2, y2, blockers, canvas=None):
    """Candidate polylines for avoid_nodes rerouting, best-first evaluated later."""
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


def route_score(points, nodes_by_id, exclude_ids, canvas=None):
    hits = path_hits(points, nodes_by_id, exclude_ids)
    length = sum(math.hypot(q[0] - p[0], q[1] - p[1])
                 for p, q in zip(points, points[1:]))
    outside = 0
    if canvas:
        W, H = canvas
        outside = sum(1 for x, y in points if x < 0 or y < 0 or x > W or y > H)
    return (len(hits) + 10 * outside, length)


def legend_geometry(legend):
    fs = float(legend.get("font_size", 12))
    items = legend.get("items", [])
    row_h = fs * 1.9
    pad = 9.0
    title_h = fs * 1.7 if legend.get("title") else 0.0
    w_est = max([est_text_width(it.get("label", ""), fs) for it in items] +
                [est_text_width(legend.get("title", ""), fs), 60.0]) + 64 + 2 * pad
    h_est = title_h + len(items) * row_h + 2 * pad
    return legend.get("x", 20), legend.get("y", 20), w_est, h_est


def edge_default_polyline(e, a, b):
    """Geometry of an edge as actually drawn (straight/elbow/double), for QA."""
    ax, ay = node_center(a)
    bx, by = node_center(b)
    x1, y1 = border_point(a, bx, by)
    x2, y2 = border_point(b, ax, ay)
    if e.get("route") == "elbow":
        mx = (x1 + x2) / 2.0
        return [(x1, y1), (mx, y1), (mx, y2), (x2, y2)]
    return [(x1, y1), (x2, y2)]


def layout_qa(spec, nodes_by_id, W, H, warnings, auto_fix=False):
    """Unified geometric QA (runs inside build_svg): canvas bounds, edge-through-node,
    edge-label collisions, and lane/group consistency. All findings are warnings with
    actionable clamp/reroute suggestions; no silent failure."""
    margin = 12.0
    lanes = {ln.get("id"): ln for ln in spec.get("lanes", [])}

    # 1a. nodes outside the canvas / overlapping (moved from inline QA)
    for n in nodes_by_id.values():
        r = node_rect(n)
        if r[0] < 0 or r[1] < 0 or r[2] > W or r[3] > H:
            cx = min(max(n["x"], margin), max(W - n["w"] - margin, margin))
            cy = min(max(n["y"], margin), max(H - n["h"] - margin, margin))
            if auto_fix:
                n["x"], n["y"] = cx, cy
                warnings.append(f"auto-fix: node '{n['id']}' clamped into canvas at "
                                f"x={cx:.0f}, y={cy:.0f}")
            else:
                warnings.append(f"node '{n['id']}' extends outside the canvas "
                                f"(bbox {r}); clamp suggestion: set x={cx:.0f}, y={cy:.0f}")
    ids = list(nodes_by_id)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = nodes_by_id[ids[i]], nodes_by_id[ids[j]]
            if rects_overlap(node_rect(a), node_rect(b)):
                warnings.append(f"nodes '{a['id']}' and '{b['id']}' bounding boxes overlap")

    # 1b. lanes outside the canvas
    for ln in lanes.values():
        if (ln["x"] < 0 or ln["y"] < 0 or ln["x"] + ln["w"] > W or ln["y"] + ln["h"] > H):
            warnings.append(f"lane '{ln.get('id')}' extends outside the canvas")

    # 2. legend bounds with clamp suggestion
    if spec.get("legend"):
        lx, ly, lw, lh = legend_geometry(spec["legend"])
        if lx < 0 or ly < 0 or lx + lw > W or ly + lh > H:
            sx = min(max(lx, margin), max(W - lw - margin, margin))
            sy = min(max(ly, margin), max(H - lh - margin, margin))
            if auto_fix:
                spec["legend"]["x"], spec["legend"]["y"] = sx, sy
                warnings.append(f"auto-fix: legend clamped into canvas at x={sx:.0f}, y={sy:.0f}")
            else:
                warnings.append(f"legend extends outside the canvas "
                                f"(would occupy x={lx:.0f}..{lx + lw:.0f}, "
                                f"y={ly:.0f}..{ly + lh:.0f}); clamp suggestion: x={sx:.0f}, y={sy:.0f}")

    # 2b. legend vs actual symbols/colors: no missing or redundant entries
    if spec.get("legend"):
        items = spec["legend"].get("items", [])
        edge_items = [it for it in items if it.get("kind") in EDGE_KINDS]
        node_items = [it for it in items if it.get("kind") not in EDGE_KINDS]
        legend_kinds = {it.get("kind") for it in edge_items}
        used_kinds = {e.get("kind", "activate") for e in spec.get("edges", [])}
        missing = sorted(used_kinds - legend_kinds)
        redundant = sorted(legend_kinds - used_kinds)
        if missing:
            warnings.append(f"legend_missing: edge kinds used on canvas but absent from "
                            f"legend: {missing}")
        if redundant:
            warnings.append(f"legend_redundant: legend edge kinds not used on canvas: {redundant}")
        actual_pairs = {(str(n.get("fill", DEFAULTS["node_fill"])).lower(),
                         str(n.get("stroke", DEFAULTS["node_stroke"])).lower())
                        for n in nodes_by_id.values()}
        legend_pairs = {(str(it.get("fill", "")).lower(), str(it.get("stroke", "")).lower())
                        for it in node_items}
        missing_pairs = sorted(actual_pairs - legend_pairs)
        redundant_pairs = sorted(legend_pairs - actual_pairs)
        if missing_pairs:
            warnings.append(f"legend_missing: node fill/stroke combinations used but not "
                            f"explained in legend: {missing_pairs}")
        if redundant_pairs:
            warnings.append(f"legend_redundant: node swatches not used on canvas: {redundant_pairs}")

    # 3. lane/group consistency: node center must sit inside its declared lane
    for n in nodes_by_id.values():
        grp = n.get("group")
        if grp and grp in lanes:
            ln = lanes[grp]
            cx, cy = node_center(n)
            if not (ln["x"] <= cx <= ln["x"] + ln["w"] and
                    ln["y"] <= cy <= ln["y"] + ln["h"]):
                if auto_fix:
                    ncx = min(max(cx, ln["x"] + 4), ln["x"] + ln["w"] - 4)
                    ncy = min(max(cy, ln["y"] + 4), ln["y"] + ln["h"] - 4)
                    n["x"], n["y"] = ncx - n["w"] / 2.0, ncy - n["h"] / 2.0
                    warnings.append(f"auto-fix: node '{n['id']}' moved into lane '{grp}' "
                                    f"(center now {ncx:.0f}, {ncy:.0f})")
                else:
                    warnings.append(f"node '{n['id']}' declares group '{grp}' but its center "
                                    f"({cx:.0f}, {cy:.0f}) is outside lane '{grp}'; move the node "
                                    f"inside the lane or correct the group")

    # 4. edge geometry: through unrelated nodes and label collisions
    label_boxes = []
    for e in spec.get("edges", []):
        kind = e.get("kind", "activate")
        if kind == "parallel" and e.get("route") != "double":
            continue  # 同层并列无连线
        a, b = nodes_by_id.get(e.get("from")), nodes_by_id.get(e.get("to"))
        if a is None or b is None:
            continue
        points = edge_default_polyline(e, a, b)
        exclude = {e.get("from"), e.get("to")}
        hits = path_hits(points, nodes_by_id, exclude)
        if hits:
            if auto_fix and not e.get("avoid_nodes"):
                e["avoid_nodes"] = True
                warnings.append(f"auto-fix: enabled avoid_nodes on edge "
                                f"{e.get('from')}->{e.get('to')} crossing {hits}")
            if e.get("avoid_nodes"):
                warnings.append(f"edge {e.get('from')}->{e.get('to')} crosses node(s) {hits} "
                                f"in the input layout; avoid_nodes is set, automatic "
                                f"rerouting/label-offset will be applied")
            else:
                warnings.append(f"edge {e.get('from')}->{e.get('to')} crosses node(s) {hits}; "
                                f"set avoid_nodes: true on this edge for automatic rerouting")
        if e.get("label"):
            fs = float(e.get("font_size", 11))
            if e.get("route") == "elbow":
                lx, ly = points[1][0], (points[0][1] + points[-1][1]) / 2.0 - 4.0
            else:
                lx, ly = (points[0][0] + points[-1][0]) / 2.0, \
                         (points[0][1] + points[-1][1]) / 2.0 - 4.0
            bbox = label_bbox(lx, ly, e["label"], fs)
            nhits = bbox_hits_nodes(bbox, nodes_by_id)
            if nhits:
                if auto_fix and not e.get("avoid_nodes"):
                    e["avoid_nodes"] = True
                    warnings.append(f"auto-fix: enabled avoid_nodes for label '{e['label']}' "
                                    f"on {e.get('from')}->{e.get('to')} colliding with {nhits}")
                if e.get("avoid_nodes"):
                    warnings.append(f"edge label '{e['label']}' on {e.get('from')}->{e.get('to')} "
                                    f"collides with node(s) {nhits} in the input layout; "
                                    f"avoid_nodes will offset the label along the edge")
                else:
                    warnings.append(f"edge label '{e['label']}' on {e.get('from')}->{e.get('to')} "
                                    f"collides with node(s) {nhits}; set avoid_nodes: true to "
                                    f"offset the label along the edge")
            label_boxes.append((e.get("from"), e.get("to"), e["label"], bbox))
    for i in range(len(label_boxes)):
        for j in range(i + 1, len(label_boxes)):
            if rects_overlap(label_boxes[i][3], label_boxes[j][3]):
                warnings.append(f"edge labels '{label_boxes[i][2]}' and "
                                f"'{label_boxes[j][2]}' overlap")
    return warnings


def draw_edge(svg, e, nodes_by_id, warnings, canvas=None):
    kind = e.get("kind", "activate")
    if kind not in EDGE_KINDS:
        raise SystemExit(f"ERROR: edge {e.get('from')}->{e.get('to')}: unknown kind '{kind}'. "
                         f"Allowed: {sorted(EDGE_KINDS)}")
    a = nodes_by_id.get(e.get("from"))
    b = nodes_by_id.get(e.get("to"))
    if a is None or b is None:
        raise SystemExit(f"ERROR: edge references missing node: {e.get('from')} -> {e.get('to')}")
    if kind == "parallel":
        draw_parallel(svg, e, a, b, warnings)
        return
    ax, ay = node_center(a)
    bx, by = node_center(b)
    x1, y1 = border_point(a, bx, by)
    x2, y2 = border_point(b, ax, ay)
    dash, marker, sw = EDGE_KINDS[kind]
    sw = float(e.get("stroke_width", sw))
    color = e.get("stroke", DEFAULTS["edge_stroke"])
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    mk_attr = f' marker-end="url(#{marker_id(marker, color)})"' if marker else ""
    src = f' data-source="{esc(e["source_id"])}"' if e.get("source_id") else ""
    svg.add(f'<g id="edge-{esc(e.get("from"))}-{esc(e.get("to"))}" class="edge edge-{kind}"{src}>')
    points = edge_default_polyline(e, a, b)
    exclude = {e.get("from"), e.get("to")}
    if e.get("avoid_nodes"):
        hits = path_hits(points, nodes_by_id, exclude)
        if hits:
            blockers = [node_rect(nodes_by_id[nid]) for nid in hits]
            routes = candidate_routes(points[0][0], points[0][1],
                                      points[-1][0], points[-1][1], blockers, canvas)
            name, points = min(routes.items(),
                               key=lambda kv: route_score(kv[1], nodes_by_id, exclude, canvas))
            leftover = path_hits(points, nodes_by_id, exclude)
            if leftover:
                warnings.append(f"edge {e.get('from')}->{e.get('to')}: avoid_nodes rerouted "
                                f"via {name} but still crosses {leftover}; adjust coordinates")
    path_d = f"M {points[0][0]:.1f} {points[0][1]:.1f} " + \
             " ".join(f"L {px:.1f} {py:.1f}" for px, py in points[1:])
    svg.add(f'<path d="{path_d}" fill="none" stroke="{color}" '
            f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
    if e.get("label"):
        fs = float(e.get("font_size", 11))
        if e.get("avoid_nodes"):
            lx, ly = place_label_avoid(points, e["label"], fs, nodes_by_id,
                                       set(), warnings,
                                       f"edge {e.get('from')}->{e.get('to')}")
        elif e.get("route") == "elbow":
            lx, ly = points[1][0], (points[0][1] + points[-1][1]) / 2.0 - 4.0
        else:
            lx, ly = (points[0][0] + points[-1][0]) / 2.0, \
                     (points[0][1] + points[-1][1]) / 2.0 - 4.0
        svg.add(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" '
                f'font-size="{fs}" fill="{color}">{esc(e["label"])}</text>')
    svg.add("</g>")


def color_suffix(color):
    """Hex colors become rrggbb; named colors get a sanitized suffix."""
    c = str(color).strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", c):
        return c[1:].lower()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", c):
        return "".join(ch * 2 for ch in c[1:]).lower()
    return re.sub(r"[^0-9A-Za-z]+", "-", c).strip("-").lower() or "default"


def marker_id(marker, color):
    if not marker:
        return None
    if str(color).strip().lower() == "#444444":
        return marker
    return f"{marker}-{color_suffix(color)}"


def defs_markers(colors=("#444444",)):
    """One marker variant per actual edge/legend stroke color, so colored edges
    no longer keep gray arrowheads."""
    blocks = []
    for color in dict.fromkeys(colors):
        arrow = marker_id("mk-arrow", color)
        open_ = marker_id("mk-open", color)
        tbar = marker_id("mk-tbar", color)
        dot = marker_id("mk-dot", color)
        blocks.append(f"""
<marker id="{arrow}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10 z" fill="{color}"/>
</marker>
<marker id="{open_}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10" fill="none" stroke="{color}" stroke-width="1.6"/>
</marker>
<marker id="{tbar}" viewBox="0 0 10 12" refX="8" refY="6" markerWidth="7" markerHeight="9" orient="auto">
  <line x1="8" y1="0" x2="8" y2="12" stroke="{color}" stroke-width="2.2"/>
</marker>
<marker id="{dot}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
  <circle cx="5" cy="5" r="3.4" fill="{color}"/>
</marker>""")
    return "<defs>" + "".join(blocks) + "\n</defs>"


def draw_legend(svg, legend, warnings):
    x, y, w_est, h_est = legend_geometry(legend)
    fs = float(legend.get("font_size", 12))
    items = legend.get("items", [])
    row_h = fs * 1.9
    pad = 9.0
    title_h = fs * 1.7 if legend.get("title") else 0.0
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
        color = it.get("stroke", "#444444")
        if kind == "parallel":
            # 双实线是 parallel 在图例中的识别符号（图面默认同层无连线）
            for yy in (ly - 2.5, ly + 2.5):
                svg.add(f'<line x1="{lx1}" y1="{yy}" x2="{lx2}" y2="{yy}" '
                        f'stroke="{color}" stroke-width="1.4"/>')
        elif kind in EDGE_KINDS:
            dash, marker, sw = EDGE_KINDS[kind]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            mk_attr = f' marker-end="url(#{marker_id(marker, color)})"' if marker else ""
            svg.add(f'<line x1="{lx1}" y1="{ly}" x2="{lx2}" y2="{ly}" stroke="{color}" '
                    f'stroke-width="{sw}"{dash_attr}{mk_attr}/>')
        else:  # node swatch
            svg.add(f'<rect x="{lx1}" y="{ly - 8}" width="18" height="13" rx="3" '
                    f'fill="{it.get("fill", "#ffffff")}" stroke="{it.get("stroke", "#333333")}" '
                    f'stroke-width="1.2"/>')
        svg.add(f'<text x="{lx2 + 8}" y="{cy - 2:.1f}" font-size="{fs}" '
                f'fill="#1a1a1a">{esc(it.get("label", ""))}</text>')
    svg.add("</g>")


def build_svg(spec, font_family, auto_fix=False):
    warnings = []
    font_warning = cjk_font_warning(json.dumps(spec, ensure_ascii=False))
    if font_warning:
        warnings.append(font_warning)
    if (spec.get("layout", {}) or {}).get("mode") == "auto":
        auto_layout(spec, warnings)
    canvas = spec.get("canvas", {})
    W = float(canvas.get("width", 800))
    H = float(canvas.get("height", 600))
    bg = canvas.get("background", "#ffffff")
    svg = Svg()
    svg.add('<?xml version="1.0" encoding="UTF-8"?>')
    svg.add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
            f'viewBox="0 0 {W:.0f} {H:.0f}" font-family="{esc(font_family)}">')
    marker_colors = ["#444444"]
    for e in spec.get("edges", []):
        marker_colors.append(e.get("stroke", DEFAULTS["edge_stroke"]))
    for it in (spec.get("legend", {}) or {}).get("items", []):
        if it.get("kind") != "node":
            marker_colors.append(it.get("stroke", "#444444"))
    svg.add(defs_markers(marker_colors))
    svg.add(f'<rect id="canvas-bg" x="0" y="0" width="{W:.0f}" height="{H:.0f}" fill="{bg}"/>')

    nodes = spec.get("nodes", [])
    ids = [n.get("id") for n in nodes]
    if len(ids) != len(set(ids)):
        raise SystemExit("ERROR: duplicate node id in spec")
    if any(not i for i in ids):
        raise SystemExit("ERROR: every node needs a non-empty 'id'")
    nodes_by_id = {n["id"]: n for n in nodes}

    # unified geometric QA: bounds, edge-through-node, label collisions, lane/group
    warnings = layout_qa(spec, nodes_by_id, W, H, warnings, auto_fix=auto_fix)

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

    svg.add('<g id="layer-nodes">')
    for n in nodes:
        for key in ("x", "y", "w", "h"):
            if key not in n:
                raise SystemExit(f"ERROR: node {n.get('id')} missing '{key}'")
        draw_node(svg, n, warnings)
    svg.add("</g>")

    svg.add('<g id="layer-edges">')
    for e in spec.get("edges", []):
        draw_edge(svg, e, nodes_by_id, warnings, canvas=(W, H))
    svg.add("</g>")

    if spec.get("legend"):
        draw_legend(svg, spec["legend"], warnings)

    svg.add("</svg>")
    return svg.text(), warnings


def build_fingerprint(spec, spec_path, out_path, font_family, ledger, ledger_path,
                      vocab, vocab_path, data_paths, asset_paths, auto_layout_flag,
                      auto_fix):
    """Bind spec/ledger/vocabulary plus font, layout, source data and asset bytes."""
    inputs = [file_record(spec_path, "spec", spec)]
    if ledger_path:
        inputs.append(file_record(ledger_path, "ledger", ledger))
    if vocab_path and vocab is not None:
        inputs.append(file_record(vocab_path, "vocabulary", vocab))
    inputs.extend(file_record(path, "data") for path in data_paths)
    inputs.extend(file_record(path, "asset") for path in asset_paths)
    layout = {"spec": spec.get("layout", {}), "canvas": spec.get("canvas", {})}
    style = {"defaults": DEFAULTS, "edge_kinds": EDGE_KINDS,
             "parallel": PARALLEL_META}
    font = {"requested_family": font_family, "actual_family": font_family,
            "parameters": {"default_font_size": DEFAULTS["font_size"],
                           "sublabel_scale": 0.82, "line_height": 1.22}}
    payload = make_fingerprint(
        "svg_schematic.py", BUILDER_VERSION, stdlib_renderer("svg_schematic.py"),
        {"spec": spec, "ledger": ledger, "layout": layout, "style": style,
         "vocabulary": vocab}, inputs, font,
        {"auto_layout": bool(auto_layout_flag), "auto_fix": bool(auto_fix),
         "text_width_model": "CJK=1em, space=.32em, other=.56em"})
    return write_fingerprint(out_path, payload)


def main():
    ap = argparse.ArgumentParser(description="Build layered editable SVG schematic from spec JSON.")
    ap.add_argument("--spec", required=True, help="figure spec JSON path")
    ap.add_argument("--out", required=True, help="output SVG path")
    ap.add_argument("--font", default="Arial, Helvetica, sans-serif",
                    help="font-family declaration kept in the SVG")
    ap.add_argument("--warnings-out", default=None, help="optional JSON file for warnings")
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 after writing outputs if delivery-blocking layout issues exist")
    ap.add_argument("--fingerprint-out", default=None,
                    help="fingerprint JSON path (default: <out>.fingerprint.json)")
    ap.add_argument("--auto-layout", action="store_true",
                    help="assign grid coordinates from lanes + relations (topological layers)")
    ap.add_argument("--auto-fix", action="store_true",
                    help="apply safe layout_qa repairs: clamp nodes/legend, lane membership, avoid_nodes")
    ap.add_argument("--vocab", default=None,
                    help="controlled-vocabulary JSON (default: references/relation-kinds.json)")
    ap.add_argument("--ledger", default=None,
                    help="optional ledger JSON to bind into the reproducibility fingerprint")
    ap.add_argument("--data", action="append", default=[],
                    help="optional source data path; repeat to hash each exact file")
    ap.add_argument("--asset", action="append", default=[],
                    help="optional source image/asset path; repeat to hash each exact file")
    args = ap.parse_args()
    global EDGE_KINDS, PARALLEL_META
    EDGE_KINDS, PARALLEL_META = load_edge_kinds(args.vocab)
    vocab_path = args.vocab or DEFAULT_VOCAB
    vocab = None
    if os.path.exists(vocab_path):
        with open(vocab_path, encoding="utf-8") as fh:
            vocab = json.load(fh)
    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    ledger = None
    if args.ledger:
        with open(args.ledger, encoding="utf-8") as fh:
            ledger = json.load(fh)
    if args.auto_layout:
        spec.setdefault("layout", {})["mode"] = "auto"
    text, warnings = build_svg(spec, args.font, auto_fix=args.auto_fix)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    policy = delivery_fields(warnings)
    if args.warnings_out:
        with open(args.warnings_out, "w", encoding="utf-8") as fh:
            json.dump({"warnings": warnings, **policy}, fh, ensure_ascii=False, indent=2)
    build_fingerprint(spec, args.spec,
                      args.fingerprint_out or args.out + ".fingerprint.json",
                      args.font, ledger, args.ledger, vocab, vocab_path,
                      args.data, args.asset, args.auto_layout, args.auto_fix)
    if args.strict_layout and policy["delivery_errors"]:
        print(f"DELIVERY_BLOCKED: {len(policy['delivery_errors'])} layout error(s); "
              f"see warnings report or stderr", file=sys.stderr)
        raise SystemExit(2)
    print(f"OK: wrote {args.out} ({len(warnings)} warning(s))")


if __name__ == "__main__":
    main()
