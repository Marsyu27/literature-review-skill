#!/usr/bin/env python3
"""ga_build.py -- build a single-page, layered, editable SVG graphical abstract.

Part of the graphical-abstract-studio skill. Pure Python 3 stdlib.

Deterministic: the same spec, layout template, font and declared provenance inputs
reproduce the same SVG. <out>.fingerprint.json binds their canonical JSON/raw bytes,
builder and runtime versions; compare both SVG bytes and the combined fingerprint.

Layout template (layouts/*.json): canvas size and panel slots as fractional rects:
{"canvas": {"width": 1200, "height": 675},
 "slots": [{"id": "p1", "rect": [0.02, 0.16, 0.22, 0.78]}, ...]}   # x, y, w, h fractions

Spec (references/spec-schema.md): title, panels (slot, role, seq, key_points, header),
nodes, edges, charts (mini bar charts = length channel), color_scales (color channel),
legend, caption. Everything may carry source_id (embedded as data-source).

Safe auto-fix (v1.8, opt-in --auto-fix): before the usual layout/delivery checks,
geometry-only repairs are applied and recorded as auto_fix entries (with before/after
coordinates) in the warnings report: nodes and the legend strip are clamped into the
canvas with a margin, colliding edge labels are moved, and edges passing through
unrelated nodes are rerouted around them. Charts/color scales (data-bearing) and
panels (driven by the layout template slots) are never moved automatically.
Entity/relation/source/data fields and scientific text are never touched. All
layout/delivery checks then rerun on the repaired geometry, so anything left over
still blocks delivery under --strict-layout. Default behavior without --auto-fix is
unchanged.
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

ROLE_COLORS = {"question": "#4C78A8", "method": "#54A24B",
               "result": "#F58518", "conclusion": "#6B4E9E"}
ROLE_LABEL = {"question": "Question", "method": "Method",
              "result": "Result", "conclusion": "Conclusion"}
EDGE_KINDS = {"activate": ("mk-arrow", None, 1.8),
              "inhibit": ("mk-tbar", None, 1.8),
              "flow": ("mk-arrow", None, 3.0),
              "indirect": ("mk-arrow", "2 4", 1.6)}
MIN_FONT_PX = 9.0
NODE_SHAPES = {"box", "round", "ellipse", "diamond", "cylinder"}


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
        words = raw.split(" ")
        line = ""
        for tok in words:
            trial = (line + " " + tok).strip()
            if line and est_text_width(trial, font_size) > max_w:
                out.append(line)
                line = tok
            else:
                line = trial
        out.append(line)
    return out or [""]


def luminance(hexcolor):
    c = [int(hexcolor[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


class Svg:
    def __init__(self):
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def text(self):
        return "\n".join(self.parts)


def draw_shape(svg, shape, x, y, w, h, fill, stroke, sw, warnings, nid):
    if shape not in NODE_SHAPES:
        warnings.append(f"node {nid}: unknown shape '{shape}', fell back to box")
        shape = "box"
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


def draw_node(svg, n, warnings):
    fs = float(n.get("font_size", 12))
    if fs < MIN_FONT_PX:
        warnings.append(f"node {n.get('id')}: font_size {fs} < {MIN_FONT_PX}px")
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    src = f' data-source="{esc(n["source_id"])}"' if n.get("source_id") else ""
    svg.add(f'<g id="node-{esc(n["id"])}" class="node"{src}>')
    draw_shape(svg, n.get("shape", "round"), x, y, w, h,
               n.get("fill", "#ffffff"), n.get("stroke", "#333333"),
               float(n.get("stroke_width", 1.5)), warnings, n.get("id"))
    lines = wrap_label(n.get("label", n.get("id", "")), fs, max(w - 10, 12))
    block_h = len(lines) * fs * 1.22
    if block_h > h - 6:
        warnings.append(f"node {n.get('id')}: label text overflow risk; "
                        f"text block {block_h:.0f}px high in {h}px node")
    ty = y + h / 2 - block_h / 2 + fs * 0.92
    for i, ln in enumerate(lines):
        if est_text_width(ln, fs) > w - 6:
            warnings.append(f"node {n.get('id')}: label '{ln}' may overflow")
        svg.add(f'<text x="{x + w / 2}" y="{ty + i * fs * 1.22:.1f}" text-anchor="middle" '
                f'font-size="{fs}" fill="{n.get("text_color", "#1a1a1a")}">{esc(ln)}</text>')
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


def draw_edge(svg, e, nodes_by_id, warnings):
    kind = e.get("kind", "flow")
    if kind not in EDGE_KINDS:
        raise SystemExit(f"ERROR: edge {e.get('from')}->{e.get('to')}: unknown kind "
                         f"'{kind}'. Allowed: {sorted(EDGE_KINDS)}")
    a = nodes_by_id.get(e.get("from"))
    b = nodes_by_id.get(e.get("to"))
    if a is None or b is None:
        raise SystemExit(f"ERROR: edge references missing node: {e.get('from')} -> {e.get('to')}")
    marker, dash, sw = EDGE_KINDS[kind]
    color = e.get("stroke", "#444444")
    bx, by = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
    ax, ay = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    x1, y1 = _border(a, bx, by)
    x2, y2 = _border(b, ax, ay)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    src = f' data-source="{esc(e["source_id"])}"' if e.get("source_id") else ""
    svg.add(f'<g id="edge-{esc(e.get("from"))}-{esc(e.get("to"))}" class="edge edge-{kind}"{src}>')
    reroute = e.get("_route_points")  # set only by --auto-fix
    if reroute:
        path_d = f"M {reroute[0][0]:.1f} {reroute[0][1]:.1f} " + \
                 " ".join(f"L {px:.1f} {py:.1f}" for px, py in reroute[1:])
        svg.add(f'<path d="{path_d}" fill="none" stroke="{color}" '
                f'stroke-width="{sw}"{dash_attr} marker-end="url(#{marker})"/>')
    else:
        svg.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" '
                f'stroke-width="{sw}"{dash_attr} marker-end="url(#{marker})"/>')
    if e.get("label"):
        ltx, lty = e.get("_label_xy", ((x1 + x2) / 2, (y1 + y2) / 2 - 5))
        svg.add(f'<text x="{ltx:.1f}" y="{lty:.1f}" text-anchor="middle" '
                f'font-size="{float(e.get("font_size", 10.5))}" fill="{color}">{esc(e["label"])}</text>')
    svg.add("</g>")


def draw_chart(svg, ch, warnings):
    """Mini bar chart (length channel) with unit, strictly from ledger data values."""
    x, y, w, h = ch["x"], ch["y"], ch["w"], ch["h"]
    items = ch["items"]  # [{"label": "...", "value": 12.3, "color": "#4C78A8"}]
    unit = ch.get("unit", "")
    fs = float(ch.get("font_size", 10))
    if fs < MIN_FONT_PX:
        warnings.append(f"chart {ch.get('id')}: font_size {fs} < {MIN_FONT_PX}px")
    src = f' data-source="{esc(",".join(ch.get("data", [])))}"' if ch.get("data") else ""
    svg.add(f'<g id="chart-{esc(ch.get("id", "chart"))}" class="mini-chart"{src}>')
    svg.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#ffffff" '
            f'stroke="#cccccc" stroke-width="0.8"/>')
    vmax = max((abs(it["value"]) for it in items), default=1.0) or 1.0
    base_y = y + h - 20
    plot_h = h - 62  # keep bar tops and value labels clear of the title line
    bw = (w - 20) / max(len(items), 1)
    for i, it in enumerate(items):
        bh = abs(it["value"]) / vmax * plot_h
        bx = x + 10 + i * bw + bw * 0.15
        svg.add(f'<rect x="{bx:.1f}" y="{base_y - bh:.1f}" width="{bw * 0.7:.1f}" '
                f'height="{bh:.1f}" fill="{it.get("color", "#4C78A8")}" '
                f'stroke="#333333" stroke-width="0.5"/>')
        svg.add(f'<text x="{bx + bw * 0.35:.1f}" y="{base_y - bh - 3:.1f}" text-anchor="middle" '
                f'font-size="{fs - 1}" fill="#333333">{esc(it["value"])}</text>')
        for li, ln in enumerate(wrap_label(it["label"], fs - 1, bw + 6)[:2]):
            svg.add(f'<text x="{bx + bw * 0.35:.1f}" y="{base_y + 11 + li * (fs):.1f}" '
                    f'text-anchor="middle" font-size="{fs - 1}" fill="#333333">{esc(ln)}</text>')
    if ch.get("title") or unit:
        t = (ch.get("title", "") + (f" ({unit})" if unit else "")).strip()
        svg.add(f'<text x="{x + w / 2}" y="{y + 13}" text-anchor="middle" font-size="{fs}" '
                f'font-weight="bold" fill="#222222">{esc(t)}</text>')
    svg.add("</g>")


def draw_color_scale(svg, cs):
    x, y = cs["x"], cs["y"]
    w, h = cs.get("w", 120), cs.get("h", 12)
    lo, hi = cs["colors"][0], cs["colors"][-1]
    gid = stable_id(cs, prefix="grad")
    svg.add(f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0">'
            f'<stop offset="0" stop-color="{lo}"/><stop offset="1" stop-color="{hi}"/>'
            f'</linearGradient></defs>')
    src = f' data-source="{esc(cs["source_id"])}"' if cs.get("source_id") else ""
    svg.add(f'<g class="color-scale"{src}>')
    svg.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="url(#{gid})" '
            f'stroke="#666666" stroke-width="0.6"/>')
    if cs.get("domain"):
        svg.add(f'<text x="{x}" y="{y + h + 11}" font-size="9" fill="#555555">{esc(cs["domain"][0])}</text>')
        svg.add(f'<text x="{x + w}" y="{y + h + 11}" text-anchor="end" font-size="9" '
                f'fill="#555555">{esc(cs["domain"][1])}</text>')
    svg.add(f'<text x="{x + w + 6}" y="{y + h - 2}" font-size="10" '
            f'fill="#1a1a1a">{esc(cs.get("label", ""))}</text>')
    svg.add("</g>")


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
    """Polyline of the edge as drawn, plus the default label text anchor."""
    bx, by = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
    ax, ay = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    x1, y1 = _border(a, bx, by)
    x2, y2 = _border(b, ax, ay)
    return [(x1, y1), (x2, y2)], (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 5.0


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
    labels. Only geometry is touched; kind/source/label text never change.
    Irreparable cases are re-reported as blocking warnings."""
    placed_boxes = []
    for e in spec.get("edges", []):
        a = nodes_by_id.get(e.get("from"))
        b = nodes_by_id.get(e.get("to"))
        if a is None or b is None or e.get("from") == e.get("to"):
            continue
        exclude = {e.get("from"), e.get("to")}
        points, ltx, lty = _edge_points(e, a, b)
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
                ltx, lty = (p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0 - 5.0
            else:
                warnings.append(f"edge {e.get('from')}->{e.get('to')} crosses node(s) "
                                f"{hits}; auto_fix could not find a clear route "
                                f"(best candidate '{name}' still crosses {leftover})")
        label = e.get("label", "")
        if not label:
            continue
        fs = float(e.get("font_size", 10.5))
        bb = _label_bbox(ltx, lty, label, fs)
        nhits = _bbox_hits_nodes(bb, nodes_by_id)
        lhit = any(_rects_overlap(bb, other) for other in placed_boxes)
        if nhits or lhit:
            pos, bb2 = _free_label_pos((ltx, lty), points, label, fs,
                                       nodes_by_id, placed_boxes)
            if pos is not None:
                e["_label_xy"] = pos
                _record_fix(warnings, "move_label",
                            f"edge label '{label}' on {e.get('from')}->{e.get('to')}",
                            {"x": round(ltx, 1), "y": round(lty, 1)},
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
    checks rerun: clamp nodes and the legend strip into the canvas with a margin,
    reroute edges around unrelated nodes and move colliding edge labels. Charts and
    color scales carry data and panels come from the layout template, so neither is
    moved automatically. Every repair is recorded as an auto_fix entry with
    before/after coordinates; entity/relation/source/data fields and scientific
    text are never modified."""
    margin = AUTOFIX_MARGIN
    nodes = spec.get("nodes", [])
    for n in nodes:
        x0, y0 = n["x"], n["y"]
        r = _node_rect(n)
        if r[0] < 0 or r[1] < 0 or r[2] > W or r[3] > H:
            n["x"] = min(max(n["x"], margin), max(W - n["w"] - margin, margin))
            n["y"] = min(max(n["y"], margin), max(H - n["h"] - margin, margin))
        if (n["x"], n["y"]) != (x0, y0):
            _record_fix(warnings, "clamp_node", f"node '{n.get('id')}'",
                        {"x": x0, "y": y0}, {"x": n["x"], "y": n["y"]},
                        "repositioned into canvas")
    legend = spec.get("legend", {})
    items = legend.get("items", [])
    if items:
        lx = legend.get("x", 40)
        ly = legend.get("y", H - 40)
        fs = float(legend.get("font_size", 11))
        end_x = lx
        for it in items:
            end_x += 48 if it.get("kind") in EDGE_KINDS else 22
            end_x += est_text_width(it.get("label", ""), fs) + 26
        lw = end_x - lx
        if lx < 0 or ly - 9 < 0 or end_x > W or ly + fs + 4 > H:
            sx = min(max(lx, margin), max(W - lw - margin, margin))
            sy = min(max(ly, margin + 9), max(H - margin - fs - 4, margin + 9))
            legend["x"], legend["y"] = sx, sy
            _record_fix(warnings, "clamp_legend", "legend",
                        {"x": lx, "y": ly}, {"x": sx, "y": sy},
                        "repositioned into canvas")
    nodes_by_id = {n["id"]: n for n in nodes if n.get("id")}
    _auto_fix_edges(spec, nodes_by_id, W, H, warnings)
    return warnings


def validate_layout(spec, W, H, warnings):
    nodes = spec.get("nodes", [])
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            if (a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and
                    a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]):
                warnings.append(f"nodes '{a['id']}' and '{b['id']}' bounding boxes overlap")
    for ch in spec.get("charts", []):
        if (ch["x"] < 0 or ch["y"] < 0 or ch["x"] + ch["w"] > W or
                ch["y"] + ch["h"] > H):
            warnings.append(f"chart '{ch.get('id')}' extends outside the canvas")
    legend = spec.get("legend", {})
    items = legend.get("items", [])
    if items:
        x, y = legend.get("x", 40), legend.get("y", H - 40)
        fs = float(legend.get("font_size", 11))
        end_x = x
        for it in items:
            end_x += 48 if it.get("kind") in EDGE_KINDS else 22
            end_x += est_text_width(it.get("label", ""), fs) + 26
        if x < 0 or y - 9 < 0 or end_x > W or y + fs + 4 > H:
            warnings.append(f"legend extends outside the canvas "
                            f"(bbox x={x}..{end_x:.0f}, y={y - 9}..{y + fs + 4:.0f})")
    used = {e.get("kind", "flow") for e in spec.get("edges", [])}
    explained = {it.get("kind") for it in items if it.get("kind") in EDGE_KINDS}
    missing = sorted(used - explained)
    redundant = sorted(explained - used)
    if missing:
        warnings.append(f"legend_missing: edge kinds used on canvas but absent from legend: "
                        f"{missing}")
    if redundant:
        warnings.append(f"legend_redundant: legend edge kinds not used on canvas: {redundant}")


def build_svg(spec, layout, font_family, auto_fix=False):
    warnings = []
    font_warning = cjk_font_warning(json.dumps(spec, ensure_ascii=False))
    if font_warning:
        warnings.append(font_warning)
    canvas = layout.get("canvas", {})
    W = float(canvas.get("width", 1200))
    H = float(canvas.get("height", 675))
    slots = {s["id"]: s["rect"] for s in layout.get("slots", [])}

    svg = Svg()
    svg.add('<?xml version="1.0" encoding="UTF-8"?>')
    svg.add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
            f'viewBox="0 0 {W:.0f} {H:.0f}" font-family="{esc(font_family)}">')
    svg.add("""<defs>
<marker id="mk-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10 z" fill="#444444"/>
</marker>
<marker id="mk-tbar" viewBox="0 0 10 12" refX="8" refY="6" markerWidth="7" markerHeight="9" orient="auto">
  <line x1="8" y1="0" x2="8" y2="12" stroke="#444444" stroke-width="2.2"/>
</marker>
<marker id="mk-chev" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" orient="auto">
  <path d="M 0 0 L 10 5 L 0 10 z" fill="#8a8a8a"/>
</marker>
</defs>""")
    svg.add(f'<rect id="canvas-bg" x="0" y="0" width="{W:.0f}" height="{H:.0f}" fill="#ffffff"/>')

    # title banner
    if spec.get("title"):
        svg.add('<g id="ga-title">')
        svg.add(f'<text x="{W / 2:.0f}" y="34" text-anchor="middle" font-size="22" '
                f'font-weight="bold" fill="#111111">{esc(spec["title"])}</text>')
        svg.add("</g>")

    # panels from layout slots
    rects = {}
    role_colors_used = []
    svg.add('<g id="layer-panels">')
    for p in spec.get("panels", []):
        rect = slots.get(p.get("slot"))
        if rect is None:
            raise SystemExit(f"ERROR: panel '{p.get('slot')}' is not a slot in the layout")
        x = rect[0] * W
        y = rect[1] * H
        w = rect[2] * W
        h = rect[3] * H
        rects[p.get("slot")] = (x, y, w, h)
        role = p.get("role", "question")
        color = ROLE_COLORS.get(role, "#666666")
        role_colors_used.append((role, color))
        head_h = 26.0
        svg.add(f'<g id="panel-{esc(p.get("slot"))}" class="panel role-{esc(role)}">')
        svg.add(f'<rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="10" '
                f'fill="#fbfcfe" stroke="{color}" stroke-width="1.4"/>')
        svg.add(f'<path d="M {x:.0f} {y + head_h:.0f} L {x:.0f} {y + 10:.0f} Q {x:.0f} {y:.0f} '
                f'{x + 10:.0f} {y:.0f} L {x + w - 10:.0f} {y:.0f} Q {x + w:.0f} {y:.0f} '
                f'{x + w:.0f} {y + 10:.0f} L {x + w:.0f} {y + head_h:.0f} Z" fill="{color}"/>')
        svg.add(f'<text x="{x + 30:.0f}" y="{y + 18:.0f}" font-size="13" font-weight="bold" '
                f'fill="#ffffff">{esc(p.get("header") or ROLE_LABEL.get(role, role))}</text>')
        if p.get("seq") is not None:
            svg.add(f'<circle cx="{x + 15:.0f}" cy="{y + 13:.0f}" r="9.5" fill="#ffffff"/>')
            svg.add(f'<text x="{x + 15:.0f}" y="{y + 17:.0f}" text-anchor="middle" '
                    f'font-size="11" font-weight="bold" fill="{color}">{esc(p["seq"])}</text>')
        # key point bullets
        ky = y + head_h + 16
        for kp in p.get("key_point_texts", []):
            lines = wrap_label(kp, 11, w - 30)
            for ln in lines[:3]:
                svg.add(f'<text x="{x + 14:.0f}" y="{ky:.0f}" font-size="11" '
                        f'fill="#333333">· {esc(ln)}</text>')
                ky += 15
            ky += 4
        svg.add("</g>")
    svg.add("</g>")

    # grayscale distinguishability of role colors
    for i in range(len(role_colors_used)):
        for j in range(i + 1, len(role_colors_used)):
            l1 = luminance(role_colors_used[i][1])
            l2 = luminance(role_colors_used[j][1])
            if abs(l1 - l2) < 0.05:
                warnings.append(f"role colors '{role_colors_used[i][0]}' and "
                                f"'{role_colors_used[j][0]}' are too close in luminance "
                                f"(grayscale print may merge them)")

    # flow arrows between consecutive panels (reading order)
    ordered = sorted(spec.get("panels", []), key=lambda p: p.get("seq", 0))
    svg.add('<g id="layer-panel-flow">')
    for i in range(len(ordered) - 1):
        x1, y1, w1, h1 = rects[ordered[i]["slot"]]
        x2, y2, w2, h2 = rects[ordered[i + 1]["slot"]]
        sx, sy = x1 + w1 + 2, (y1 + h1 / 2)
        tx, ty = x2 - 3, (y2 + h2 / 2)
        if tx > sx:  # left-to-right
            svg.add(f'<line x1="{sx:.0f}" y1="{sy:.0f}" x2="{tx:.0f}" y2="{ty:.0f}" '
                    f'stroke="#8a8a8a" stroke-width="3" marker-end="url(#mk-chev)"/>')
        else:  # stacked: go down from bottom to top
            svg.add(f'<line x1="{x1 + w1 / 2:.0f}" y1="{y1 + h1 + 2:.0f}" '
                    f'x2="{x2 + w2 / 2:.0f}" y2="{y2 - 3:.0f}" stroke="#8a8a8a" '
                    f'stroke-width="3" marker-end="url(#mk-chev)"/>')
    svg.add("</g>")

    nodes = spec.get("nodes", [])
    nodes_by_id = {n["id"]: n for n in nodes}
    if len(nodes_by_id) != len(nodes):
        raise SystemExit("ERROR: node ids must be unique")
    if auto_fix:
        # geometry-only repairs; the standard checks below rerun on the result
        auto_fix_layout(spec, W, H, warnings)
    for n in nodes:
        if n["x"] < 0 or n["y"] < 0 or n["x"] + n["w"] > W or n["y"] + n["h"] > H:
            warnings.append(f"node '{n.get('id')}' exceeds the canvas")
    validate_layout(spec, W, H, warnings)

    svg.add('<g id="layer-nodes">')
    for n in nodes:
        draw_node(svg, n, warnings)
    svg.add("</g>")
    svg.add('<g id="layer-edges">')
    for e in spec.get("edges", []):
        draw_edge(svg, e, nodes_by_id, warnings)
    svg.add("</g>")
    svg.add('<g id="layer-charts">')
    for ch in spec.get("charts", []):
        draw_chart(svg, ch, warnings)
    for cs in spec.get("color_scales", []):
        draw_color_scale(svg, cs)
    svg.add("</g>")

    # legend strip
    if spec.get("legend", {}).get("items"):
        lg = spec["legend"]
        x, y = lg.get("x", 40), lg.get("y", H - 40)
        fs = float(lg.get("font_size", 11))
        svg.add('<g id="legend" class="legend">')
        cx = x
        for it in lg["items"]:
            kind = it.get("kind")
            if kind in EDGE_KINDS:
                marker, dash, sw = EDGE_KINDS[kind]
                dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
                svg.add(f'<line x1="{cx}" y1="{y}" x2="{cx + 40}" y2="{y}" stroke="#444444" '
                        f'stroke-width="{sw}"{dash_attr} marker-end="url(#{marker})"/>')
                cx += 48
            else:
                svg.add(f'<rect x="{cx}" y="{y - 9}" width="16" height="12" rx="3" '
                        f'fill="{it.get("fill", "#ffffff")}" stroke="{it.get("stroke", "#333333")}" '
                        f'stroke-width="1.1"/>')
                cx += 22
            svg.add(f'<text x="{cx}" y="{y + 4:.1f}" font-size="{fs}" '
                    f'fill="#1a1a1a">{esc(it.get("label", ""))}</text>')
            cx += est_text_width(it.get("label", ""), fs) + 26
        svg.add("</g>")

    if spec.get("caption"):
        svg.add(f'<text x="14" y="{H - 10:.0f}" font-size="10" fill="#666666">'
                f'{esc(spec["caption"][:180])}</text>')
    svg.add("</svg>")
    return svg.text(), warnings


def build_fingerprint(spec, spec_path, layout, layout_path, out_path, font_family,
                      ledger, ledger_path, data_paths, asset_paths, auto_fix=False):
    inputs = [file_record(spec_path, "spec", spec),
              file_record(layout_path, "layout", layout)]
    if ledger_path:
        inputs.append(file_record(ledger_path, "ledger", ledger))
    inputs.extend(file_record(path, "data") for path in data_paths)
    inputs.extend(file_record(path, "asset") for path in asset_paths)
    style = {"role_colors": ROLE_COLORS, "role_labels": ROLE_LABEL,
             "edge_kinds": EDGE_KINDS, "minimum_font_px": MIN_FONT_PX}
    font = {"requested_family": font_family, "actual_family": font_family,
            "parameters": {"default_node_font_size": 12,
                           "default_chart_font_size": 10, "line_height": 1.22}}
    payload = make_fingerprint(
        "ga_build.py", BUILDER_VERSION, stdlib_renderer("ga_build.py"),
        {"spec": spec, "ledger": ledger, "layout": layout, "style": style},
        inputs, font, {"auto_fix": bool(auto_fix),
                       "text_width_model": "CJK=1em, space=.32em, other=.56em"})
    return write_fingerprint(out_path, payload)


def main():
    ap = argparse.ArgumentParser(description="Build deterministic single-page GA SVG.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--layout", required=True, help="layout template JSON (layouts/)")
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
                         "checks rerun: clamp nodes/legend into canvas bounds, move "
                         "colliding edge labels, reroute edges around unrelated "
                         "nodes; every repair is recorded as an auto_fix entry in the "
                         "warnings report")
    args = ap.parse_args()
    with open(args.spec, encoding="utf-8") as fh:
        spec = json.load(fh)
    with open(args.layout, encoding="utf-8") as fh:
        layout = json.load(fh)
    ledger = None
    if args.ledger:
        with open(args.ledger, encoding="utf-8") as fh:
            ledger = json.load(fh)
    text, warnings = build_svg(spec, layout, args.font, auto_fix=args.auto_fix)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    policy = delivery_fields(warnings)
    if args.warnings_out:
        with open(args.warnings_out, "w", encoding="utf-8") as fh:
            json.dump({"warnings": warnings, **policy}, fh, ensure_ascii=False, indent=2)
    fp = build_fingerprint(spec, args.spec, layout, args.layout,
                           args.out + ".fingerprint.json", args.font,
                           ledger, args.ledger, args.data, args.asset, args.auto_fix)
    if args.strict_layout and policy["delivery_errors"]:
        print(f"DELIVERY_BLOCKED: {len(policy['delivery_errors'])} layout error(s); "
              f"see warnings report or stderr", file=sys.stderr)
        raise SystemExit(2)
    print(f"OK: wrote {args.out} ({len(warnings)} warning(s))")
    print(f"fingerprint: {fp['fingerprint']}")


if __name__ == "__main__":
    main()
