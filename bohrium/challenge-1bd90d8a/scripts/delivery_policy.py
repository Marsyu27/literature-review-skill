#!/usr/bin/env python3
"""Shared delivery-level layout policy for all five figure skills.

Only defects that can make delivered content absent, clipped, contradictory, or
unreadable are blocking.  Visual preferences and unverified font substitution
remain advisory.  This module is deliberately stdlib-only and must stay byte-for-
byte identical in every skill.
"""
import re
import shutil
import subprocess


DELIVERY_CODES = frozenset({
    "canvas_out_of_bounds",
    "lane_out_of_bounds",
    "legend_out_of_bounds",
    "missing_glyph",
    "text_clipping",
    "text_overflow",
    "legend_missing",
    "legend_redundant",
    "node_overlap",
    "label_overlap",
})
BLOCKING_CODES = DELIVERY_CODES  # conventional alias used by sibling checkers

_CODE_ALIASES = {
    "out_of_bounds": "canvas_out_of_bounds",
    "canvas_bounds": "canvas_out_of_bounds",
    "canvas_overflow": "canvas_out_of_bounds",
    "node_out_of_bounds": "canvas_out_of_bounds",
    "lane_bounds": "lane_out_of_bounds",
    "legend_bounds": "legend_out_of_bounds",
    "cjk_font_missing": "missing_glyph",
    "missing_cjk_font": "missing_glyph",
    "glyph_missing": "missing_glyph",
    "no_glyph": "missing_glyph",
    "no_glyphs": "missing_glyph",
    "text_clip": "text_clipping",
    "text_clipped": "text_clipping",
    "label_clipping": "text_clipping",
    "label_clipped": "text_clipping",
    "label_overflow": "text_overflow",
    "legend_mismatch": "legend_missing",
    "legend_series_mismatch": "legend_missing",
    "legend_series_match": "legend_missing",
    "node_collision": "node_overlap",
    "label_collision": "label_overlap",
}

_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")


def _normalise(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")


def _issue_text(item):
    if isinstance(item, dict):
        parts = []
        for key in ("code", "name", "message", "detail", "warning", "text"):
            value = item.get(key)
            if value is not None:
                parts.append(str(value))
        return ": ".join(parts)
    return str(item)


def issue_message(item):
    """Return the human-readable message for a warning string or check dict."""
    if isinstance(item, dict):
        for key in ("message", "detail", "warning", "text"):
            value = item.get(key)
            if value not in (None, ""):
                return str(value)
        return _issue_text(item)
    return str(item)


def classify_issue(text):
    """Return a delivery-blocking code, or None for an advisory/non-issue.

    ``text`` may be a warning string or a check dictionary.  Passing checks are
    ignored even when their details mention the defect they ruled out.  Length-only
    diagnostics (``long_labels``/``label_length``) remain advisory because they do
    not establish clipping or overflow.
    """
    if isinstance(text, dict):
        status = _normalise(text.get("status", ""))
        if status in ("pass", "passed", "ok", "success"):
            return None
        explicit = _normalise(text.get("code", ""))
        if explicit in DELIVERY_CODES:
            return explicit
        if explicit in _CODE_ALIASES:
            return _CODE_ALIASES[explicit]
        name = _normalise(text.get("name", ""))
        if name in DELIVERY_CODES:
            return name
        if name in _CODE_ALIASES:
            return _CODE_ALIASES[name]
    normalised = _normalise(_issue_text(text))
    # An explicit leading code takes precedence over later prose (for example,
    # a text_overflow recommendation mentioning "clipping").
    for code in sorted(DELIVERY_CODES):
        if normalised == code or normalised.startswith(code + "_"):
            return code

    # A generic missing font / renderer substitution is not glyph evidence.
    if (re.search(r"(?:^|_)(?:cjk_font_missing|missing_cjk_font|no_cjk_font|"
                    r"missing_glyphs?|no_glyphs?|glyphs?_(?:missing|not_found|unavailable))(?:_|$)",
                    normalised)
            or re.search(r"missing_[a-z0-9_]*glyphs?", normalised)
            or re.search(r"glyphs?_[a-z0-9_]*missing", normalised)):
        return "missing_glyph"

    bounds = re.search(
        r"(?:out_of_bounds|outside_(?:the_)?canvas|exceeds?_(?:the_)?canvas|"
        r"extends?_beyond_(?:the_)?canvas|canvas_(?:overflow|clipping))",
        normalised)
    if bounds:
        if re.search(r"(?:^|_)lane(?:_|$)", normalised):
            return "lane_out_of_bounds"
        if re.search(r"(?:^|_)legend(?:_|$)", normalised):
            return "legend_out_of_bounds"
        return "canvas_out_of_bounds"

    if re.search(r"(?:legend_missing|missing_legend|legend_entries?_absent|"
                 r"legend_(?:series_)?mismatch|legend_entries?_not_in_source|"
                 r"legend_[a-z0-9_]*vs_data)", normalised):
        return "legend_missing"
    if re.search(r"(?:legend_redundant|redundant_legend|"
                 r"legend_(?:edge_kinds|swatches|entries?)_not_used)", normalised):
        return "legend_redundant"

    length_only = bool(re.search(r"long_labels|label_length", normalised)) and not re.search(
        r"text_clipping|text_overflow|label_clipp|label_overflow", normalised)
    if not length_only and re.search(r"(?:text|label|caption|title)_[a-z0-9_]*"
                                     r"(?:clipped|clipping|clip_risk)", normalised):
        return "text_clipping"
    if not length_only and (
            re.search(r"(?:text|label|caption|title)_[a-z0-9_]*overflow", normalised)
            or re.search(r"overflow_[a-z0-9_]*(?:text|label|caption|title)", normalised)):
        return "text_overflow"

    # Input-only diagnostics whose automatic repair is subsequently applied are
    # advisory; residual collisions still produce their own blocking warning.
    if "in_the_input_layout" in normalised and (
            "will_offset" in normalised or "will_be_applied" in normalised):
        return None
    if re.search(r"(?:edge_)?labels?_[a-z0-9_]*(?:overlap|collid)|"
                 r"label_[a-z0-9_]*collides?_with", normalised):
        return "label_overlap"
    if (re.search(r"nodes?_[a-z0-9_]*(?:overlap|collid)", normalised)
            or re.search(r"bounding_boxes_overlap", normalised)
            or re.search(r"edge_[a-z0-9_]*crosses?_nodes?", normalised)):
        return "node_overlap"
    return None


def split_issues(items):
    """Split warnings/checks into (delivery_errors, advisory_items).

    Delivery errors are dictionaries with exactly ``code`` and ``message``.
    Advisory items retain their original string/dict form. Passing checks are
    omitted from both lists; original warning order is kept.
    """
    delivery_errors = []
    advisory = []
    for item in items or []:
        if isinstance(item, dict) and _normalise(item.get("status", "")) in (
                "pass", "passed", "ok", "success"):
            continue
        message = issue_message(item)
        if not message:
            continue
        code = classify_issue(item)
        if code:
            delivery_errors.append({"code": code, "message": message})
        else:
            advisory.append(item)
    return delivery_errors, advisory


def delivery_fields(items):
    """Return the standard JSON fields shared by builders and checkers."""
    errors, _ = split_issues(items)
    return {"delivery_errors": errors,
            "layout_status": "fail" if errors else "pass"}


def cjk_font_warning(text):
    """Return cjk_font_missing only when fontconfig positively finds no CJK font.

    Lack of fontconfig or a fontconfig error is unknown, not evidence of missing
    glyphs, and therefore produces no delivery-blocking warning.
    """
    if not _CJK_RE.search(str(text)):
        return None
    tool = shutil.which("fc-list")
    if not tool:
        return None
    try:
        proc = subprocess.run([tool, ":lang=zh", "family"], capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode == 0 and not proc.stdout.strip():
        return ("cjk_font_missing: CJK characters detected but no CJK font was found "
                "by fc-list; exported glyphs may render as boxes")
    return None
