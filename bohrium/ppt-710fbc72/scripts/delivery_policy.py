#!/usr/bin/env python3
"""Shared delivery-level layout policy for the PPT skill family.

Warnings remain available to callers.  Only the categories in BLOCKING_CODES
become delivery errors; font fallback without missing-glyph evidence and
styling advice deliberately remain advisory.
"""
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS = {"a": A, "p": P}
EMU_PER_PT = 12700
DEFAULT_SLIDE_W = 12192000
DEFAULT_SLIDE_H = 6858000

BLOCKING_CODES = frozenset({
    "out_of_bounds",
    "text_overflow",
    "missing_glyph",
    "cjk_font_missing",
    "legend_mismatch",
    "overlapping_elements",
})

CJK_RE = re.compile(
    "[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]"
)


def classify_issue(text):
    """Return the canonical blocking code for *text*, or None if advisory.

    Both the machine-readable warning codes and the human-readable wording
    emitted by the figure/PPT checkers are accepted.  Missing-glyph evidence
    is tested before font fallback so a combined warning cannot be downgraded.
    """
    value = str(text or "")
    low = value.lower()
    if "cjk_font_missing" in low:
        return "cjk_font_missing"
    if (re.search(r"missing[ _-]?glyph|glyphs?[ _-]?missing|glyphs?\s+(?:are\s+)?missing|\.notdef\b", low)
            or re.search(r"tofu\s+(?:box|glyph)|方框字|缺字|字形缺失", value)):
        return "missing_glyph"
    if ("legend_missing" in low or "legend_redundant" in low
            or re.search(r"legend.{0,60}(?:mismatch|not match|does not match|inconsistent|wrong|missing|redundant)", low)
            or re.search(r"图例.{0,30}(?:不匹配|不一致|错误|错配|缺项|冗余)", value)):
        return "legend_mismatch"
    if ("overlapping_elements" in low or "overlapping elements" in low
            or re.search(r"(?:elements|shapes|nodes|labels|boxes).{0,60}overlap", low)
            or re.search(r"(?:元素|形状|文本框|节点|标签).{0,20}(?:重叠|遮挡)", value)):
        return "overlapping_elements"
    if ("text_overflow" in low or "text_clipping" in low
            or re.search(r"(?:text|title|label|bullet|content).{0,60}(?:clipp|overflow)", low)
            or "content height exceeds" in low
            or re.search(r"needs\s+~?\d+\s+lines", low)
            or re.search(r"(?:文字|文本|标题|标签|内容).{0,30}(?:溢出|裁剪|截断|超出)", value)):
        return "text_overflow"
    if ("out_of_bounds" in low or "textbox_out_of_bounds" in low
            or "slide_out_of_bounds" in low
            or re.search(r"out[ -]of[ -]bounds|off[ -]slide", low)
            or re.search(r"outside_(?:slide|page|canvas|textbox)", low)
            or re.search(r"outside.{0,40}(?:slide|page|canvas|text\s*box)", low)
            or re.search(r"exceeds?.{0,40}(?:slide|page|canvas|text\s*box).{0,20}bounds?", low)
            or re.search(r"(?:超出|越出|越过).{0,20}(?:幻灯片|页面|画布|文本框).{0,10}(?:边界|范围)?", value)):
        return "out_of_bounds"
    return None


def split_issues(items):
    """Return ``(delivery_errors, advisory_items)`` without dropping warnings.

    String items and check dictionaries (``name``/``detail`` or ``message``)
    are supported.  Advisory items are returned in their original form;
    delivery errors have exactly the report-facing ``code``/``message`` keys.
    """
    delivery_errors = []
    advisory_items = []
    for item in items:
        if isinstance(item, dict):
            message = str(item.get("message", item.get("detail", "")))
            probe = " ".join(str(item.get(k, "")) for k in ("name", "code", "message", "detail"))
        else:
            message = str(item)
            probe = message
        code = classify_issue(probe)
        if code in BLOCKING_CODES:
            delivery_errors.append({"code": code, "message": message})
        else:
            advisory_items.append(item)
    return delivery_errors, advisory_items


def cjk_font_issue(text):
    """Return cjk_font_missing only with positive no-CJK-font evidence.

    An unavailable/failed fontconfig probe is inconclusive and therefore does
    not manufacture a delivery error.  A merely substituted Latin font is not
    inspected here and remains advisory.
    """
    if not CJK_RE.search(str(text or "")):
        return None
    fc_list = shutil.which("fc-list")
    if not fc_list:
        return None
    try:
        proc = subprocess.run([fc_list, ":lang=zh", "family"],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode == 0 and not proc.stdout.strip():
        return ("cjk_font_missing: slide text contains CJK characters but fontconfig "
                "reports no Chinese-capable font; rendered glyphs may be missing")
    return None


def _slide_size(z):
    try:
        root = ET.fromstring(z.read("ppt/presentation.xml"))
        size = root.find(f"{{{P}}}sldSz")
        if size is not None:
            return int(size.get("cx")), int(size.get("cy"))
    except (KeyError, ET.ParseError, TypeError, ValueError):
        pass
    return DEFAULT_SLIDE_W, DEFAULT_SLIDE_H


def _shape_records(root, slide_no):
    records = []
    for kind, tag in (("text box", "sp"), ("figure", "pic")):
        for shape in root.iter(f"{{{P}}}{tag}"):
            transform = shape.find(f"./{{{P}}}spPr/{{{A}}}xfrm")
            if transform is None:
                continue
            off = transform.find(f"{{{A}}}off")
            ext = transform.find(f"{{{A}}}ext")
            if off is None or ext is None:
                continue
            try:
                x, y = int(off.get("x")), int(off.get("y"))
                w, h = int(ext.get("cx")), int(ext.get("cy"))
            except (TypeError, ValueError):
                continue
            nv_tag = "nvSpPr" if tag == "sp" else "nvPicPr"
            props = shape.find(f"./{{{P}}}{nv_tag}/{{{P}}}cNvPr")
            if props is None:
                props = shape.find(f".//{{{P}}}cNvPr")
            name = props.get("name", tag) if props is not None else tag
            text = "".join(t.text or "" for t in shape.iter(f"{{{A}}}t"))
            records.append({"slide": slide_no, "kind": kind, "name": name,
                            "x": x, "y": y, "w": w, "h": h,
                            "text": text, "shape": shape})
    return records


def _estimated_lines(text, font_pt, width_emu):
    width_pt = max(width_emu / EMU_PER_PT, font_pt)
    per_line = max(int(width_pt / (font_pt * 0.55)), 1)
    total = 0
    for logical_line in str(text).split("\n"):
        lines, current = 1, 0
        for char in logical_line:
            current += 2 if ord(char) > 0x2E7F else 1
            if current >= per_line:
                lines += 1
                current = 0
        total += lines
    return total


def _text_overflow(record):
    shape = record["shape"]
    paragraphs = list(shape.iter(f"{{{A}}}p"))
    required = 0.0
    for paragraph in paragraphs:
        text = "".join(t.text or "" for t in paragraph.iter(f"{{{A}}}t"))
        if not text.strip():
            continue
        sizes = []
        for props in paragraph.iter(f"{{{A}}}rPr"):
            try:
                sizes.append(int(props.get("sz")) / 100)
            except (TypeError, ValueError):
                pass
        font_pt = max(sizes or [18.0])
        inset = 280000 if record["name"] == "SlideTitle" else \
            400000 if record["name"] == "Bullets" else 182880
        lines = _estimated_lines(text, font_pt, max(record["w"] - inset, EMU_PER_PT))
        required += lines * font_pt * 1.35
        spacing = paragraph.find(f"./{{{A}}}pPr/{{{A}}}spcAft/{{{A}}}spcPts")
        if spacing is not None:
            try:
                required += int(spacing.get("val")) / 100
            except (TypeError, ValueError):
                pass
    available = record["h"] / EMU_PER_PT
    return required > available + 0.5, required, available


def _intersection_area(a, b):
    width = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    height = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return max(width, 0) * max(height, 0)


def pptx_layout_issues(z):
    """Inspect actual slide XML for out-of-bounds, overflow and overlap risks.

    Decorative/empty shapes do not participate in overlap checks.  A figure
    and its caption are allowed to share the reserved figure slot; all other
    visible content intersections are reported.  Structural XML errors remain
    the responsibility of the existing structural checkers.
    """
    issues = []
    slide_w, slide_h = _slide_size(z)
    names = sorted((n for n in z.namelist()
                    if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                   key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[-1]).group()))
    for slide_no, name in enumerate(names, start=1):
        try:
            root = ET.fromstring(z.read(name))
        except ET.ParseError:
            continue
        records = _shape_records(root, slide_no)
        for record in records:
            x, y, w, h = (record[k] for k in ("x", "y", "w", "h"))
            if w < 0 or h < 0 or x < 0 or y < 0 or x + w > slide_w or y + h > slide_h:
                issues.append(
                    f"slide {slide_no}: out_of_bounds: {record['kind']} "
                    f"'{record['name']}' exceeds slide bounds "
                    f"({x},{y},{w},{h}) vs ({slide_w},{slide_h})")
            if record["kind"] == "text box" and record["text"].strip():
                overflow, required, available = _text_overflow(record)
                if overflow:
                    issues.append(
                        f"slide {slide_no}: text_overflow: '{record['name']}' "
                        f"needs about {required:.1f}pt but has {available:.1f}pt")
        visible = [r for r in records
                   if r["kind"] == "figure" or r["text"].strip()]
        for index, first in enumerate(visible):
            for second in visible[index + 1:]:
                # Figure captions are positioned inside the figure's reserved
                # vertical slot; the image is aspect-fitted within that slot.
                if {first["kind"], second["kind"]} == {"figure", "text box"}:
                    caption = first if first["kind"] == "text box" else second
                    if caption["name"] == "FigCaption":
                        continue
                if _intersection_area(first, second) > 0:
                    issues.append(
                        f"slide {slide_no}: overlapping_elements: "
                        f"'{first['name']}' and '{second['name']}' overlap")
    return issues
