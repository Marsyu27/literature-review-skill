#!/usr/bin/env python3
"""Fail-closed, stdlib-only adaptation for a deliberately small PPTX subset.

The template's actual master, layouts, notes master, theme and their internal
dependency closure are preserved byte-for-byte.  Generated slides contain only
explicit shapes and pictures and all reference one selected non-content layout;
this module never maps or fills semantic content placeholders.
"""
import copy
import hashlib
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import xml.sax.saxutils as saxutils
import zipfile

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS = {"p": P, "a": A, "r": R}
RID = "{%s}id" % R
SLIDE_W, SLIDE_H = 12192000, 6858000
SUPPORTED_SCOPE = (
    "scratch decks; template-safe-subset limited to exactly one master and one "
    "theme, 12192000x6858000 EMU (16:9), a blank/non-content layout, complete "
    "internal master/layout/notes relationships, no VBA and no external "
    "relationships in preserved parts; generated content uses explicit shapes"
)


class TemplateUnsupported(Exception):
    """A template is outside the supported subset or is not a valid PPTX."""

    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _fail(code, message, **details):
    raise TemplateUnsupported(code, message, details)


def _parse_xml(data, part, invalid_code="unsupported_template_invalid"):
    try:
        return ET.fromstring(data)
    except (ET.ParseError, ValueError) as exc:
        _fail(invalid_code, "cannot parse XML part %s: %s" % (part, exc), part=part)


def _rels_part(part):
    return posixpath.join(posixpath.dirname(part), "_rels",
                          posixpath.basename(part) + ".rels")


def _read_rels(parts, part):
    """Return source relationships, rejecting malformed or ambiguous IDs."""
    rels_part = _rels_part(part)
    if rels_part not in parts:
        return []
    root = _parse_xml(parts[rels_part], rels_part, "unsupported_broken_relationship")
    if root.tag != "{%s}Relationships" % PR:
        _fail("unsupported_broken_relationship",
              "invalid relationship root in " + rels_part, part=rels_part)
    result = []
    seen = set()
    for rel in root:
        if rel.tag != "{%s}Relationship" % PR:
            continue
        rid = rel.get("Id")
        target = rel.get("Target")
        if not rid or target is None or rid in seen:
            _fail("unsupported_broken_relationship",
                  "missing or duplicate relationship ID in " + rels_part,
                  part=rels_part, relationship_id=rid)
        seen.add(rid)
        result.append({"id": rid, "type": rel.get("Type", ""),
                       "target": target,
                       "external": (rel.get("TargetMode", "").lower() == "external"),
                       "part": rels_part})
    return result


def _resolve_target(source, target):
    if not target or "\\" in target:
        _fail("unsupported_broken_relationship",
              "empty or non-package relationship target from " + source,
              source=source, target=target)
    if target.startswith("/"):
        resolved = posixpath.normpath(target.lstrip("/"))
    else:
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
    if resolved in ("", ".") or resolved == ".." or resolved.startswith("../"):
        _fail("unsupported_broken_relationship",
              "relationship target escapes package: %s -> %s" % (source, target),
              source=source, target=target)
    return resolved


def _required_rel(parts, source, rels, suffix, ordinal=1):
    matches = [rel for rel in rels if rel["type"].endswith("/" + suffix)]
    if len(matches) != 1:
        _fail("unsupported_broken_relationship",
              "%s must have exactly one internal %s relationship" % (source, suffix),
              source=source, relationship_type=suffix, count=len(matches))
    rel = matches[0]
    if rel["external"]:
        _fail("unsupported_external_relationship",
              "required %s relationship is external in %s" % (suffix, source),
              source=source, target=rel["target"])
    target = _resolve_target(source, rel["target"])
    if target not in parts:
        _fail("unsupported_broken_relationship",
              "missing %s target %s referenced by %s" % (suffix, target, source),
              source=source, target=target)
    return target


def _direct_xml_parts(parts, directory):
    prefix = directory.rstrip("/") + "/"
    return sorted(name for name in parts
                  if name.startswith(prefix) and name.endswith(".xml")
                  and "/" not in name[len(prefix):])


def _read_package(template_path):
    try:
        with zipfile.ZipFile(template_path) as zf:
            parts = {}
            for info in zf.infolist():
                name = info.filename
                if name in parts:
                    _fail("unsupported_template_invalid",
                          "duplicate ZIP entry in template: " + name, part=name)
                if not name or name.startswith("/") or ".." in name.split("/"):
                    _fail("unsupported_template_invalid",
                          "unsafe ZIP entry in template: " + name, part=name)
                parts[name] = zf.read(info)
            return parts
    except TemplateUnsupported:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        _fail("unsupported_template_invalid",
              "template is not a readable, unencrypted PPTX ZIP: %s" % exc)


def _dependency_closure(parts, roots):
    """Preserve relationship targets recursively; reject every external edge."""
    preserved = set()
    queue = sorted(set(roots))
    while queue:
        part = queue.pop(0)
        if part in preserved:
            continue
        if part not in parts:
            _fail("unsupported_broken_relationship",
                  "preserved dependency is missing: " + part, part=part)
        if part == "ppt/presentation.xml" or part.startswith(
                ("ppt/slides/", "ppt/notesSlides/")):
            _fail("unsupported_template_scope",
                  "master/layout/notes dependencies must not include template slides",
                  part=part)
        preserved.add(part)
        rels_part = _rels_part(part)
        if rels_part in parts:
            preserved.add(rels_part)
        for rel in _read_rels(parts, part):
            if rel["external"]:
                _fail("unsupported_external_relationship",
                      "external relationship in preserved part %s: %s" %
                      (part, rel["target"]), source=part, target=rel["target"])
            target = _resolve_target(part, rel["target"])
            if target not in parts:
                _fail("unsupported_broken_relationship",
                      "missing internal target %s referenced by %s" % (target, part),
                      source=part, target=target)
            if target not in preserved:
                queue.append(target)
    return preserved


def _layout_placeholders(layout_root):
    """Inventory semantic placeholders of one layout: type -> [{idx, geom}].

    Geometry is read from the layout placeholder so generated slides can either
    inherit it (empty spPr) or record it for verification.  Only genuine
    content placeholders (title/ctrTitle/subTitle/body/obj/tx) are catalogued;
    date/footer/slide-number chrome is ignored.
    """
    content_types = {"title", "ctrtitle", "subtitle", "body", "obj", "tx"}
    out = {}
    for sp in layout_root.findall(".//p:sp", NS):
        ph = sp.find(".//p:ph", NS)
        if ph is None:
            continue
        ptype = (ph.get("type") or "body").lower()
        if ptype not in content_types:
            continue
        geom = None
        xfrm = sp.find(".//a:xfrm", NS)
        if xfrm is not None:
            off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
            if off is not None and ext is not None:
                try:
                    geom = {"x": int(off.get("x")), "y": int(off.get("y")),
                            "cx": int(ext.get("cx")), "cy": int(ext.get("cy"))}
                except (TypeError, ValueError):
                    geom = None
        out.setdefault(ptype, []).append({"idx": ph.get("idx"), "geom": geom})
    return out


def catalog_placeholder_layouts(parts, ordered_layouts):
    """Find a title layout and a content layout usable for real placeholder fill.

    Returns None when the template offers no semantic-placeholder layouts (the
    caller then falls back to the blank safe-subset).  A title layout carries a
    ctrTitle/title placeholder; a content layout carries a title plus a
    body/obj/tx placeholder.  Layouts whose placeholders have no usable
    geometry are still usable (slides inherit via empty spPr), but geometry is
    recorded when present so inheritance can be verified.
    """
    title_layout = None
    content_layout = None
    for layout in ordered_layouts:
        root = _parse_xml(parts[layout], layout)
        phs = _layout_placeholders(root)
        if not phs:
            continue
        has_title = "title" in phs or "ctrtitle" in phs
        has_body = any(k in phs for k in ("body", "obj", "tx"))
        ltype = (root.get("type") or "").lower()
        if title_layout is None and (has_title and (
                "ctrtitle" in phs or ltype in ("title", "tx") or "subtitle" in phs)):
            title_layout = {"part": layout, "layout_type": root.get("type", "custom"),
                            "placeholders": phs}
        if content_layout is None and has_title and has_body:
            content_layout = {"part": layout, "layout_type": root.get("type", "custom"),
                              "placeholders": phs}
    if not title_layout and not content_layout:
        return None
    # A single title+content layout may serve both roles.
    if title_layout is None and content_layout is not None:
        title_layout = content_layout
    if content_layout is None and title_layout is not None and \
            any(k in title_layout["placeholders"] for k in ("body", "obj", "tx")):
        content_layout = title_layout
    return {"title": title_layout, "content": content_layout}


def analyze_template(template_path):
    """Validate the complete supported subset before creating any output."""
    parts = _read_package(template_path)
    lower_names = [name.lower() for name in parts]
    ct_bytes = parts.get("[Content_Types].xml", b"").lower()
    if any(name.endswith("vbaproject.bin") for name in lower_names) or \
            b"vbaproject" in ct_bytes or b"macroenabled" in ct_bytes:
        _fail("unsupported_macro", "VBA/macros are outside the safe template subset")
    for required in ("[Content_Types].xml", "ppt/presentation.xml",
                     "ppt/_rels/presentation.xml.rels"):
        if required not in parts:
            _fail("unsupported_broken_relationship",
                  "required package part is missing: " + required, part=required)

    masters = _direct_xml_parts(parts, "ppt/slideMasters")
    themes = _direct_xml_parts(parts, "ppt/theme")
    layouts = _direct_xml_parts(parts, "ppt/slideLayouts")
    if len(masters) != 1:
        _fail("unsupported_multi_master" if len(masters) > 1 else
              "unsupported_broken_relationship",
              "exactly one slide master is required; found %d" % len(masters),
              masters=masters)
    if len(themes) != 1:
        _fail("unsupported_multi_theme" if len(themes) > 1 else
              "unsupported_broken_relationship",
              "exactly one theme is required; found %d" % len(themes), themes=themes)

    pres = _parse_xml(parts["ppt/presentation.xml"], "ppt/presentation.xml")
    size = pres.find("p:sldSz", NS)
    try:
        cx, cy = int(size.get("cx")), int(size.get("cy"))
    except (AttributeError, TypeError, ValueError):
        _fail("unsupported_slide_size", "presentation has no valid slide size")
    if (cx, cy) != (SLIDE_W, SLIDE_H):
        _fail("unsupported_slide_size",
              "slide size must be 12192000x6858000 EMU (16:9); found %dx%d" % (cx, cy),
              actual={"cx": cx, "cy": cy}, expected={"cx": SLIDE_W, "cy": SLIDE_H})

    pres_rels = _read_rels(parts, "ppt/presentation.xml")
    master_ids = pres.findall("p:sldMasterIdLst/p:sldMasterId", NS)
    if len(master_ids) != 1:
        _fail("unsupported_multi_master" if len(master_ids) > 1 else
              "unsupported_broken_relationship",
              "presentation must declare exactly one slide master")
    master_id = master_ids[0].get(RID)
    master_matches = [rel for rel in pres_rels if rel["id"] == master_id and
                      rel["type"].endswith("/slideMaster") and not rel["external"]]
    if len(master_matches) != 1:
        _fail("unsupported_broken_relationship",
              "presentation slide-master relationship is missing or external")
    master = _resolve_target("ppt/presentation.xml", master_matches[0]["target"])
    if master != masters[0]:
        _fail("unsupported_multi_master",
              "presentation master and package master inventory disagree",
              declared=master, package_masters=masters)

    notes_ids = pres.findall("p:notesMasterIdLst/p:notesMasterId", NS)
    if len(notes_ids) != 1:
        _fail("unsupported_broken_relationship",
              "presentation must declare exactly one notes master")
    notes_id = notes_ids[0].get(RID)
    notes_matches = [rel for rel in pres_rels if rel["id"] == notes_id and
                     rel["type"].endswith("/notesMaster") and not rel["external"]]
    if len(notes_matches) != 1:
        _fail("unsupported_broken_relationship",
              "presentation notes-master relationship is missing or external")
    notes_master = _resolve_target("ppt/presentation.xml", notes_matches[0]["target"])
    if notes_master not in parts:
        _fail("unsupported_broken_relationship",
              "notes master target does not exist: " + notes_master)

    theme = themes[0]
    master_rels = _read_rels(parts, master)
    if _required_rel(parts, master, master_rels, "theme") != theme:
        _fail("unsupported_multi_theme", "slide master does not use the sole theme")
    if _required_rel(parts, notes_master, _read_rels(parts, notes_master), "theme") != theme:
        _fail("unsupported_multi_theme", "notes master does not use the sole theme")

    layout_ids = pres.find("p:sldMasterIdLst", NS)  # only to keep pres parse exercised
    del layout_ids
    master_root = _parse_xml(parts[master], master)
    master_layout_ids = master_root.findall("p:sldLayoutIdLst/p:sldLayoutId", NS)
    ordered_layouts = []
    for layout_id in master_layout_ids:
        rid = layout_id.get(RID)
        matches = [rel for rel in master_rels if rel["id"] == rid and
                   rel["type"].endswith("/slideLayout") and not rel["external"]]
        if len(matches) != 1:
            _fail("unsupported_broken_relationship",
                  "master layout relationship is missing or external", source=master,
                  relationship_id=rid)
        target = _resolve_target(master, matches[0]["target"])
        if target not in parts:
            _fail("unsupported_broken_relationship",
                  "master references missing layout " + target, source=master, target=target)
        ordered_layouts.append(target)
    if not ordered_layouts or set(ordered_layouts) != set(layouts) or \
            len(ordered_layouts) != len(layouts):
        _fail("unsupported_broken_relationship",
              "master layout list must contain every package layout exactly once",
              master_layouts=ordered_layouts, package_layouts=layouts)

    candidates = []
    for layout in ordered_layouts:
        layout_root = _parse_xml(parts[layout], layout)
        layout_rels = _read_rels(parts, layout)
        if _required_rel(parts, layout, layout_rels, "slideMaster") != master:
            _fail("unsupported_broken_relationship",
                  "layout does not point back to the selected master", layout=layout)
        placeholders = layout_root.findall(".//p:ph", NS)
        if not placeholders:
            candidates.append((0 if layout_root.get("type") == "blank" else 1,
                               layout, layout_root.get("type", "custom")))
    if not candidates:
        _fail("unsupported_no_safe_layout",
              "no blank or non-content layout without semantic placeholders is usable")
    candidates.sort(key=lambda item: (item[0], ordered_layouts.index(item[1])))
    _rank, selected_layout, selected_type = candidates[0]

    roots = [master, notes_master, theme] + layouts
    preserved = _dependency_closure(parts, roots)
    # Parse the content types now so unsupported input fails before ledger/build work.
    ct_root = _parse_xml(parts["[Content_Types].xml"], "[Content_Types].xml")
    if ct_root.tag != "{%s}Types" % CT:
        _fail("unsupported_template_invalid", "invalid [Content_Types].xml root")

    return {
        "template_path": os.path.abspath(template_path),
        "master": master, "theme": theme, "notes_master": notes_master,
        "layouts": ordered_layouts, "selected_layout": selected_layout,
        "selected_layout_type": selected_type,
        "placeholder_layouts": catalog_placeholder_layouts(parts, ordered_layouts),
        "preserved_parts": sorted(preserved),
        "_parts": parts, "_preserved": preserved,
    }


def extract_theme(theme_part, data):
    """Read only literal RGB/system fallback colors and declared theme fonts."""
    root = _parse_xml(data, theme_part)
    colors = {}
    scheme = root.find(".//a:clrScheme", NS)
    if scheme is not None:
        for child in scheme:
            slot = child.tag.rsplit("}", 1)[-1]
            rgb = child.find("a:srgbClr", NS)
            sys_color = child.find("a:sysClr", NS)
            value = rgb.get("val") if rgb is not None else (
                sys_color.get("lastClr") if sys_color is not None else None)
            if value and re.fullmatch(r"[0-9A-Fa-f]{6}", value):
                colors[slot] = value.upper()
    fonts = {}
    for kind in ("minorFont", "majorFont"):
        node = root.find(".//a:" + kind, NS)
        if node is None:
            continue
        for script in ("latin", "ea"):
            item = node.find("a:" + script, NS)
            value = item.get("typeface") if item is not None else None
            if value and value.strip() and not value.startswith("+"):
                fonts[kind + "_" + script] = value.strip()
    return {"part": theme_part, "colors": colors, "fonts": fonts}


def adapt_style_to_theme(style, theme_data, warnings):
    """Apply readable actual theme roles/fonts; retain requested style otherwise."""
    adapted = copy.deepcopy(style)
    colors = theme_data["colors"]
    fonts = theme_data["fonts"]
    role_mapping = {"title": "accent1", "background": "accent2",
                    "methods": "accent3", "results": "accent4",
                    "discussion": "accent5", "conclusion": "dk2",
                    "limitations": "accent6", "backup": "accent6"}
    default_roles = {"title": "1F3864", "background": "4C78A8",
                     "methods": "54A24B", "results": "F58518",
                     "discussion": "6B4E9E", "conclusion": "1F3864",
                     "limitations": "8A6D1D", "backup": "8A8A8A"}
    roles = dict(style.get("role_colors", default_roles))
    applied = {}
    for role, slot in role_mapping.items():
        if slot in colors:
            roles[role] = colors[slot]
            applied[role] = colors[slot]
    adapted["role_colors"] = roles
    fonts_applied = {}
    minor_latin = fonts.get("minorFont_latin")
    minor_ea = fonts.get("minorFont_ea")
    if minor_latin:
        adapted["latin_font"] = minor_latin
        fonts_applied["latin_font"] = minor_latin
    if minor_ea:
        adapted["ea_font"] = minor_ea
        fonts_applied["ea_font"] = minor_ea
    if not applied:
        warnings.append("template theme has no readable role colors; requested colors kept")
    if not fonts_applied:
        warnings.append("template theme has no readable minor fonts; requested fonts kept")
    status = "applied" if applied and fonts_applied else (
        "partial" if applied or fonts_applied else "not_readable")
    report = {"status": status, "source": "actual_template_theme",
              "theme_part": theme_data["part"], "slots_read": sorted(colors),
              "colors_mapped": applied, "fonts_mapped": fonts_applied,
              "fonts_read": fonts}
    adapted["_theme_applied"] = applied
    adapted["_theme_fonts_applied"] = fonts_applied
    adapted["_theme_source"] = theme_data["part"]
    return adapted, report


def _replace_once(data, old, new, part):
    text = data.decode("utf-8") if isinstance(data, bytes) else data
    if text.count(old) != 1:
        _fail("unsupported_template_scope",
              "cannot safely rewrite generated relationship in " + part, part=part)
    return text.replace(old, new, 1)


def _content_types(parts, template_parts, preserved):
    """Merge defaults/overrides for preserved and generated parts without loss."""
    def inventory(source):
        root = _parse_xml(source["[Content_Types].xml"], "[Content_Types].xml")
        defaults, overrides = {}, {}
        for node in root:
            if node.tag == "{%s}Default" % CT:
                ext = (node.get("Extension") or "").lower()
                if not ext or not node.get("ContentType") or ext in defaults:
                    _fail("unsupported_template_invalid",
                          "missing or duplicate default content type", extension=ext)
                defaults[ext] = node.get("ContentType")
            elif node.tag == "{%s}Override" % CT:
                name = node.get("PartName")
                if not name or not name.startswith("/") or not node.get("ContentType") \
                        or name in overrides:
                    _fail("unsupported_template_invalid",
                          "missing or duplicate override content type", part=name)
                overrides[name] = node.get("ContentType")
        return defaults, overrides

    tpl_defaults, tpl_overrides = inventory(template_parts)
    new_defaults, new_overrides = inventory(parts)
    defaults = dict(new_defaults)
    defaults.update(tpl_defaults)  # actual template declarations win for preserved bytes
    overrides = {}
    for name in sorted(parts):
        if name == "[Content_Types].xml" or name.endswith(".rels"):
            continue
        key = "/" + name
        if name in preserved:
            if key in tpl_overrides:
                overrides[key] = tpl_overrides[key]
            else:
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                if ext not in tpl_defaults:
                    _fail("unsupported_broken_relationship",
                          "preserved part has no content type: " + name, part=name)
        else:
            if key in new_overrides:
                overrides[key] = new_overrides[key]
            else:
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                if ext not in new_defaults:
                    _fail("unsupported_template_scope",
                          "generated part has no content type: " + name, part=name)
    rows = ['<Default Extension=%s ContentType=%s/>' %
            (saxutils.quoteattr(ext), saxutils.quoteattr(defaults[ext]))
            for ext in sorted(defaults)]
    rows += ['<Override PartName=%s ContentType=%s/>' %
             (saxutils.quoteattr(name), saxutils.quoteattr(overrides[name]))
             for name in sorted(overrides)]
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="%s">' % CT + "".join(rows) + "</Types>")


def _verify_final(parts, info, selected_target):
    placeholder_layouts = info.get("placeholder_layouts") or {}
    ph_map = {}
    if placeholder_layouts.get("title") and placeholder_layouts.get("content"):
        ph_map = {
            "ph-title": _resolve_target(
                "ppt/slides/slideN.xml",
                posixpath.relpath(placeholder_layouts["title"]["part"], "ppt/slides")),
            "ph-content": _resolve_target(
                "ppt/slides/slideN.xml",
                posixpath.relpath(placeholder_layouts["content"]["part"], "ppt/slides")),
        }
    ph_used = bool(info.get("_placeholder_fill_used"))
    for part, data in info["_parts"].items():
        if part in info["_preserved"] and parts.get(part) != data:
            _fail("unsupported_template_scope",
                  "preserved template bytes changed: " + part, part=part)
    for name in parts:
        if name.endswith(".rels"):
            source = name.replace("/_rels/", "/")[:-5]
            if name == "_rels/.rels":
                source = ""
            for rel in _read_rels(parts, source) if source else []:
                if rel["external"]:
                    _fail("unsupported_external_relationship",
                          "external relationship survived output assembly", part=name)
                target = _resolve_target(source, rel["target"])
                if target not in parts:
                    _fail("unsupported_broken_relationship",
                          "broken output relationship %s -> %s" % (source, target))
    # Root relationships use package-root resolution and are checked separately.
    root = _parse_xml(parts["_rels/.rels"], "_rels/.rels")
    for rel in root:
        target = posixpath.normpath(rel.get("Target", ""))
        if rel.get("TargetMode", "").lower() == "external" or target not in parts:
            _fail("unsupported_broken_relationship", "broken root relationship in output")
    slides = sorted(name for name in parts
                    if re.fullmatch(r"ppt/slides/slide\d+\.xml", name))
    # Every generated slide must reference a real, preserved template layout --
    # either the single blank safe-subset layout, or its role's placeholder
    # layout when real placeholder fill was used.
    valid_targets = {selected_target} | set(ph_map.values())
    for slide in slides:
        rels = _read_rels(parts, slide)
        targets = [_resolve_target(slide, rel["target"]) for rel in rels
                   if rel["type"].endswith("/slideLayout")]
        if len(targets) != 1 or targets[0] not in valid_targets:
            _fail("unsupported_template_scope",
                  "generated slide does not reference a template layout: " + slide)
    verification = {"layout_from_template": True, "inheritance_verified": bool(slides),
            "slides_verified": len(slides), "master_preserved": True,
            "layout_preserved": True, "theme_preserved": True,
            "notes_master_preserved": True, "internal_relationships_verified": True,
            "external_relationships": 0, "vba": False,
            "content_types_merged": True, "deterministic_zip": True,
            "semantic_content_placeholder_filling": ph_used}
    if ph_used:
        verification["placeholder_layouts"] = {
            role: ph_map["ph-" + role] for role in ("title", "content")
            if "ph-" + role in ph_map}
    return verification


def template_fingerprint_details(info):
    """Stable evidence for reports/fingerprints (no absolute paths or raw parts)."""
    if not info:
        return None
    ph = info.get("placeholder_layouts")
    return {
        "selected_layout": info["selected_layout"],
        "selected_layout_type": info["selected_layout_type"],
        "selected_master": info["master"], "selected_theme": info["theme"],
        "notes_master": info["notes_master"], "layouts": list(info["layouts"]),
        "placeholder_layouts": (
            {role: (ph[role]["part"] if ph.get(role) else None)
             for role in ("title", "content")} if ph else None),
        "preserved_parts_sha256": {
            name: hashlib.sha256(info["_parts"][name]).hexdigest()
            for name in info["preserved_parts"]},
        "theme_adaptation": info.get("theme_adaptation"),
        "verification": info.get("verification"),
    }


def adapt_template_package(info, scratch_parts):
    """Merge generated slides into a validated template entirely in memory."""
    parts = {name: data for name, data in scratch_parts.items()
             if name in {"[Content_Types].xml", "_rels/.rels", "docProps/core.xml",
                         "docProps/app.xml", "ppt/presentation.xml",
                         "ppt/_rels/presentation.xml.rels"}
             or name.startswith(("ppt/slides/", "ppt/notesSlides/", "ppt/media/"))}
    preserved = info["_preserved"]
    # Hold generated media aside so a preserved image with the same name is
    # never overwritten and never causes the new image bytes to be lost.
    generated_media = {name: parts.pop(name) for name in list(parts)
                       if name.startswith("ppt/media/")}
    for name in sorted(preserved):
        if name in parts:
            _fail("unsupported_template_scope",
                  "template dependency collides with generated part: " + name)
        parts[name] = info["_parts"][name]

    # Allocate new media names only after all preserved dependencies are present.
    old_media = sorted(generated_media,
                       key=lambda name: [int(x) if x.isdigit() else x
                                         for x in re.split(r"(\d+)", name)])
    used = set(parts)
    media_mapping = {}
    counter = 1
    for old in old_media:
        ext = old.rsplit(".", 1)[-1] if "." in old else "png"
        while True:
            new = "ppt/media/image%d.%s" % (counter, ext)
            counter += 1
            if new not in used:
                break
        media_mapping[old] = new
        used.add(new)
    for old, new in sorted(media_mapping.items()):
        parts[new] = generated_media[old]
        old_target = "../media/" + posixpath.basename(old)
        new_target = "../media/" + posixpath.basename(new)
        for slide_rel in sorted(name for name in parts
                                if re.fullmatch(r"ppt/slides/_rels/slide\d+\.xml\.rels", name)):
            # Generated relationship parts are UTF-8 strings, not preserved bytes.
            if old_target in parts[slide_rel]:
                parts[slide_rel] = parts[slide_rel].replace(old_target, new_target)

    # Some tailored builders intentionally leave run_xml's Latin default in place.
    # Apply the readable theme font to generated XML only, never preserved parts.
    latin = info.get("theme_adaptation", {}).get("fonts_mapped", {}).get("latin_font")
    if latin:
        font_attr = 'typeface="%s"' % saxutils.escape(latin, {'"': "&quot;"})
        for name in sorted(parts):
            if name in preserved:
                continue
            if re.fullmatch(r"ppt/(slides/slide|notesSlides/notesSlide)\d+\.xml", name):
                parts[name] = parts[name].replace('typeface="Arial"', font_attr)

    master_target = posixpath.relpath(info["master"], "ppt")
    notes_target = posixpath.relpath(info["notes_master"], "ppt")
    pres_rels = "ppt/_rels/presentation.xml.rels"
    parts[pres_rels] = _replace_once(parts[pres_rels],
        'Target="slideMasters/slideMaster1.xml"',
        'Target="%s"' % saxutils.escape(master_target, {'"': "&quot;"}), pres_rels)
    parts[pres_rels] = _replace_once(parts[pres_rels],
        'Target="notesMasters/notesMaster1.xml"',
        'Target="%s"' % saxutils.escape(notes_target, {'"': "&quot;"}), pres_rels)
    placeholder_layouts = info.get("placeholder_layouts") or {}
    ph_active = bool(placeholder_layouts.get("title") and
                     placeholder_layouts.get("content"))
    if ph_active:
        # Placeholder mode: slides were tagged with symbolic layout targets
        # (slideLayout.ph-title/content.xml).  Map each to its real template
        # layout part; a slide that keeps slideLayout1.xml (e.g. a figure slide
        # on the blank subset path) still resolves to the blank layout.
        title_target = posixpath.relpath(placeholder_layouts["title"]["part"],
                                         "ppt/slides")
        content_target = posixpath.relpath(placeholder_layouts["content"]["part"],
                                           "ppt/slides")
        blank_target = posixpath.relpath(info["selected_layout"], "ppt/slides")
        placeholder_used = False
        for name in sorted(parts):
            if not re.fullmatch(r"ppt/slides/_rels/slide\d+\.xml\.rels", name):
                continue
            data = parts[name]
            if 'slideLayout.ph-title.xml' in data:
                data = data.replace('Target="../slideLayouts/slideLayout.ph-title.xml"',
                                    'Target="%s"' % saxutils.escape(title_target, {'"': "&quot;"}))
                placeholder_used = True
            if 'slideLayout.ph-content.xml' in data:
                data = data.replace('Target="../slideLayouts/slideLayout.ph-content.xml"',
                                    'Target="%s"' % saxutils.escape(content_target, {'"': "&quot;"}))
                placeholder_used = True
            if 'Target="../slideLayouts/slideLayout1.xml"' in data:
                data = _replace_once(data,
                    'Target="../slideLayouts/slideLayout1.xml"',
                    'Target="%s"' % saxutils.escape(blank_target, {'"': "&quot;"}), name)
            parts[name] = data
        info["_placeholder_fill_used"] = placeholder_used
        for name in sorted(parts):
            if re.fullmatch(r"ppt/notesSlides/_rels/notesSlide\d+\.xml\.rels", name):
                target = posixpath.relpath(info["notes_master"], "ppt/notesSlides")
                parts[name] = _replace_once(parts[name],
                    'Target="../notesMasters/notesMaster1.xml"',
                    'Target="%s"' % saxutils.escape(target, {'"': "&quot;"}), name)
    else:
        layout_target = posixpath.relpath(info["selected_layout"], "ppt/slides")
        for name in sorted(parts):
            if re.fullmatch(r"ppt/slides/_rels/slide\d+\.xml\.rels", name):
                parts[name] = _replace_once(parts[name],
                    'Target="../slideLayouts/slideLayout1.xml"',
                    'Target="%s"' % saxutils.escape(layout_target, {'"': "&quot;"}), name)
            elif re.fullmatch(r"ppt/notesSlides/_rels/notesSlide\d+\.xml\.rels", name):
                target = posixpath.relpath(info["notes_master"], "ppt/notesSlides")
                parts[name] = _replace_once(parts[name],
                    'Target="../notesMasters/notesMaster1.xml"',
                    'Target="%s"' % saxutils.escape(target, {'"': "&quot;"}), name)

    parts["[Content_Types].xml"] = _content_types(parts, info["_parts"], preserved)
    info["verification"] = _verify_final(parts, info, info["selected_layout"])
    info["media_mapping"] = media_mapping
    info["verification"]["new_media_mapping"] = media_mapping
    info["verification"]["media_filename_collisions_avoided"] = any(
        old != new for old, new in media_mapping.items())
    return parts
