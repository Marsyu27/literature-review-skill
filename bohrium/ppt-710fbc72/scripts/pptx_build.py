#!/usr/bin/env python3
"""pptx_build.py -- build a real, editable PPTX deck from a slide ledger.

Part of the paper-to-deck-studio skill. Pure Python 3 stdlib (zipfile + XML).
--template supports a fail-closed safe subset: one master/theme, standard 16:9,
complete internal relationships, and a blank/non-content layout. Generated text
uses explicit shapes; semantic content placeholders are never mapped or filled.

Ledger (= spec) schema: references/spec-schema.md. Key points:
  * one claim per slide; bullets carry page-level sources
  * speaker notes are separate from slide text
  * footer shows the evidence line (file + pages + figure numbers)
  * figures are embedded from --assets (PNG/JPEG), aspect ratio preserved
Deterministic: same ledger + style + assets => same deck.

Usage:
  python3 pptx_build.py --ledger ppt_ledger.json --style styles/academic_light.json \
      --assets assets/ --out deck.pptx [--template template.pptx] [--report build_report.json]
"""
import argparse
import copy
import json
import os
import shutil
import struct
import sys
import zipfile
import xml.sax.saxutils as su

from delivery_policy import cjk_font_issue, pptx_layout_issues, split_issues
from reproducibility import (FINGERPRINT_SCHEMA, ZIP_TIMESTAMP, ZIP_COMPRESSLEVEL,
                             canonical_bytes, combined_fingerprint, file_record,
                             fingerprint_file_record,
                             renderer_inventory, sha256_bytes, sha256_file,
                             tool_identity, write_deterministic_zip)
from template_safe import (SUPPORTED_SCOPE, TemplateUnsupported, adapt_style_to_theme,
                           adapt_template_package, analyze_template, extract_theme,
                           template_fingerprint_details)

PPTX_BUILDER_VERSION = "2.1.0"

NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
SLIDE_W, SLIDE_H = 12192000, 6858000  # 16:9 EMU
EMU_PER_PT = 12700


def esc(s):
    return su.escape(str(s))


# ---------------- image dimension sniffing (stdlib) ----------------

def img_size(path):
    with open(path, "rb") as fh:
        head = fh.read(32)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return w, h
        if head[:2] == b"\xff\xd8":  # JPEG: scan for SOF marker
            fh.seek(2)
            while True:
                b = fh.read(1)
                if not b:
                    break
                if b != b"\xff":
                    continue
                marker = fh.read(1)
                if marker in (b"\xc0", b"\xc1", b"\xc2"):
                    fh.read(3)
                    h, w = struct.unpack(">HH", fh.read(4))
                    return w, h
                if marker in (b"\xd8", b"\xd9") or b"\xd0" <= marker <= b"\xd7":
                    continue
                seg_len = struct.unpack(">H", fh.read(2))[0]
                fh.seek(seg_len - 2, 1)
    return None


# ---------------- text helpers ----------------

def est_lines(text, font_pt, box_w_emu):
    """Rough line-count estimate for overflow warnings."""
    box_pt = box_w_emu / EMU_PER_PT
    per_line = max(int(box_pt / (font_pt * 0.55)), 1)
    lines, cur = 1, 0
    for ch in str(text):
        cur += 2 if ord(ch) > 0x2E7F else 1
        if cur >= per_line:
            lines += 1
            cur = 0
    return lines


def run_xml(text, size, bold=False, color=None, italic=False, latin="Arial", ea=None):
    props = f'lang="zh-CN" sz="{int(size * 100)}"'
    if bold:
        props += ' b="1"'
    if italic:
        props += ' i="1"'
    fill = f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>' if color else ""
    ea_part = f'<a:ea typeface="{esc(ea)}"/>' if ea else ""
    return (f'<a:r><a:rPr {props}>{fill}<a:latin typeface="{esc(latin)}"/>'
            f'{ea_part}</a:rPr><a:t>{esc(text)}</a:t></a:r>')


def para_xml(runs, level=0, bullet=False, align=None, space_after=None):
    ppr = ""
    attrs = []
    if bullet:
        mar = 228600 + level * 342900
        attrs.append(f'marL="{mar}" indent="-228600"')
    elif level:
        attrs.append(f'marL="{level * 342900}"')
    if align:
        attrs.append(f'algn="{align}"')
    if attrs:
        ppr += " ".join(attrs)
    inner = ""
    if bullet:
        inner += '<a:buChar char="•"/>'
    if space_after is not None:
        inner += f'<a:spcAft><a:spcPts val="{int(space_after * 100)}"/></a:spcAft>'
    if ppr or inner:
        ppr = f'<a:pPr {ppr}>{inner}</a:pPr>' if inner else f'<a:pPr {ppr}/>'
    return f"<a:p>{ppr}{runs}</a:p>"


def sp_xml(sid, name, x, y, w, h, paras_xml, fill=None, line=None):
    fill_xml = f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else '<a:noFill/>'
    line_xml = (f'<a:ln w="9525"><a:solidFill><a:srgbClr val="{line}"/></a:solidFill></a:ln>'
                if line else '<a:ln><a:noFill/></a:ln>')
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{esc(name)}"/>'
            f'<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{int(x)}" y="{int(y)}"/><a:ext cx="{int(w)}" cy="{int(h)}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{fill_xml}{line_xml}</p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square" anchor="t"><a:normAutofit/></a:bodyPr>'
            f'<a:lstStyle/>{paras_xml}</p:txBody></p:sp>')


def pic_xml(sid, name, rid, x, y, w, h):
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="{esc(name)}"/>'
            f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            f'<p:spPr><a:xfrm><a:off x="{int(x)}" y="{int(y)}"/><a:ext cx="{int(w)}" cy="{int(h)}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')


def slide_xml(shapes):
    return (XML_DECL + f'<p:sld {NS}><p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + "".join(shapes) +
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')


def notes_xml(text):
    paras = "".join(para_xml(run_xml(ln, 12)) for ln in str(text).split("\n") if ln.strip()) \
            or para_xml(run_xml(" ", 12))
    return (XML_DECL + f'<p:notes {NS}><p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder 1"/>'
            f'<p:cNvSpPr txBox="1"/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="685800" y="4400550"/><a:ext cx="5486400" cy="3600450"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f'<p:txBody><a:bodyPr/><a:lstStyle/>{paras}</p:txBody></p:sp>'
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>')


# ---------------- static package parts (scratch mode) ----------------

def content_types(n_slides, media_exts, extra_overrides=None):
    overrides = [
        ("/ppt/presentation.xml", "presentationml.presentation.main+xml"),
        ("/ppt/slideMasters/slideMaster1.xml", "presentationml.slideMaster+xml"),
        ("/ppt/slideLayouts/slideLayout1.xml", "presentationml.slideLayout+xml"),
        ("/ppt/notesMasters/notesMaster1.xml", "presentationml.notesMaster+xml"),
        ("/ppt/theme/theme1.xml", "theme+xml"),
        ("/docProps/core.xml", "package.core-properties+xml"),
        ("/docProps/app.xml", "extended-properties+xml"),
    ]
    for i in range(1, n_slides + 1):
        overrides.append((f"/ppt/slides/slide{i}.xml", "presentationml.slide+xml"))
        overrides.append((f"/ppt/notesSlides/notesSlide{i}.xml", "presentationml.notesSlide+xml"))
    for o in (extra_overrides or []):
        overrides.append(o)
    defaults = ('<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>')
    for ext in sorted(set(media_exts)):
        mime = "image/png" if ext == "png" else "image/jpeg"
        defaults += f'<Default Extension="{ext}" ContentType="{mime}"/>'
    ovr = "".join(f'<Override PartName="{p}" ContentType="application/vnd.openxmlformats-officedocument.{c}"/>'
                  if not c.endswith("+xml") or "/" in c else
                  f'<Override PartName="{p}" ContentType="application/vnd.openxmlformats-officedocument.{c}"/>'
                  for p, c in overrides)
    # build explicit overrides with correct full mime strings
    mime_map = {
        "presentationml.presentation.main+xml": "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
        "presentationml.slideMaster+xml": "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml",
        "presentationml.slideLayout+xml": "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml",
        "presentationml.notesMaster+xml": "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml",
        "presentationml.slide+xml": "application/vnd.openxmlformats-officedocument.presentationml.slide+xml",
        "presentationml.notesSlide+xml": "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml",
        "theme+xml": "application/vnd.openxmlformats-officedocument.theme+xml",
        "package.core-properties+xml": "application/vnd.openxmlformats-package.core-properties+xml",
        "extended-properties+xml": "application/vnd.openxmlformats-officedocument.extended-properties+xml",
    }
    ovr = "".join(f'<Override PartName="{p}" ContentType="{mime_map[c]}"/>' for p, c in overrides)
    return (XML_DECL + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            + defaults + ovr + "</Types>")


ROOT_RELS = (XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
             '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
             '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
             '</Relationships>')

CORE_XML = (XML_DECL + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>__TITLE__</dc:title><dc:creator>paper-to-deck-studio</dc:creator>'
            '<cp:lastModifiedBy>paper-to-deck-studio</cp:lastModifiedBy></cp:coreProperties>')

APP_XML = (XML_DECL + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
           '<Application>paper-to-deck-studio (stdlib)</Application></Properties>')

THEME_XML = (XML_DECL + f'<a:theme {NS.split(" xmlns:r")[0]} name="academic">'
             '<a:themeElements><a:clrScheme name="academic">'
             '<a:dk1><a:srgbClr val="1A1A1A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
             '<a:dk2><a:srgbClr val="1F3864"/></a:dk2><a:lt2><a:srgbClr val="F2F5FA"/></a:lt2>'
             '<a:accent1><a:srgbClr val="1F3864"/></a:accent1><a:accent2><a:srgbClr val="4C78A8"/></a:accent2>'
             '<a:accent3><a:srgbClr val="54A24B"/></a:accent3><a:accent4><a:srgbClr val="F58518"/></a:accent4>'
             '<a:accent5><a:srgbClr val="6B4E9E"/></a:accent5><a:accent6><a:srgbClr val="8A8A8A"/></a:accent6>'
             '<a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/></a:folHlink>'
             '</a:clrScheme><a:fontScheme name="academic"><a:majorFont><a:latin typeface="Arial"/>'
             '<a:ea typeface="Microsoft YaHei"/><a:cs typeface=""/></a:majorFont>'
             '<a:minorFont><a:latin typeface="Arial"/><a:ea typeface="Microsoft YaHei"/>'
             '<a:cs typeface=""/></a:minorFont></a:fontScheme>'
             '<a:fmtScheme name="academic"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
             '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
             '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
             '<a:ln w="25400"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
             '<a:ln w="38100"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
             '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle>'
             '<a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
             '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
             '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
             '</a:fmtScheme></a:themeElements></a:theme>')

MASTER_XML = (XML_DECL + f'<p:sldMaster {NS}><p:cSld><p:spTree>'
              '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
              '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
              '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
              '</p:spTree></p:cSld>'
              '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
              'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
              'hlink="hlink" folHlink="folHlink"/>'
              '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
              '<p:txStyles><p:titleStyle><a:lvl1pPr><a:defRPr sz="3200"/></a:lvl1pPr></p:titleStyle>'
              '<p:bodyStyle><a:lvl1pPr><a:defRPr sz="2000"/></a:lvl1pPr></p:bodyStyle>'
              '<p:otherStyle><a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr></p:otherStyle></p:txStyles>'
              '</p:sldMaster>')

MASTER_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
               '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
               '</Relationships>')

LAYOUT_XML = (XML_DECL + f'<p:sldLayout {NS} type="blank" preserve="1">'
              '<p:cSld name="Blank"><p:spTree>'
              '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
              '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
              '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
              '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')

LAYOUT_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
               '</Relationships>')

NOTES_MASTER_XML = (XML_DECL + f'<p:notesMaster {NS}><p:cSld><p:spTree>'
                    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
                    '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
                    '</p:spTree></p:cSld>'
                    '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
                    'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
                    'hlink="hlink" folHlink="folHlink"/>'
                    '<p:notesStyle><a:lvl1pPr><a:defRPr sz="1200"/></a:lvl1pPr></p:notesStyle>'
                    '</p:notesMaster>')

NOTES_MASTER_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                     '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
                     '</Relationships>')


def presentation_xml(n_slides):
    sld_ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{2 + i}"/>' for i in range(1, n_slides + 1))
    return (XML_DECL + f'<p:presentation {NS} saveSubsetFonts="1">'
            '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            f'<p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst>'
            f'<p:sldIdLst>{sld_ids}</p:sldIdLst>'
            f'<p:sldSz cx="{SLIDE_W}" cy="{SLIDE_H}"/><p:notesSz cx="6858000" cy="9144000"/>'
            '</p:presentation>')


def presentation_rels(n_slides):
    rels = ['<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="notesMasters/notesMaster1.xml"/>']
    for i in range(1, n_slides + 1):
        rels.append(f'<Relationship Id="rId{2 + i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')
    return (XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels) + '</Relationships>')


def slide_rels(image_rids, notes_idx, layout_target="../slideLayouts/slideLayout1.xml"):
    rels = [f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="{layout_target}"/>',
            f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{notes_idx}.xml"/>']
    for rid, target in image_rids:
        rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{target}"/>')
    return (XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels) + '</Relationships>')


def ph_layout_target(idx, role):
    """Per-slide layout target used by placeholder mode before template merge.

    The scratch package only contains slideLayout1.xml; placeholder mode tags
    each slide with a symbolic target (title/content) that
    template_safe.adapt_template_package later rewrites to the real template
    layout part.  Keeping the two symbolic names distinct lets the merge map
    each slide to its own layout.
    """
    kind = "title" if role == "title" else "content"
    return f"../slideLayouts/slideLayout.ph-{kind}.xml"


def notes_rels(slide_idx):
    return (XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{slide_idx}.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="../notesMasters/notesMaster1.xml"/>'
            '</Relationships>')


# ---------------- slide rendering ----------------

ROLE_COLORS = {"title": "1F3864", "background": "4C78A8", "methods": "54A24B",
               "results": "F58518", "discussion": "6B4E9E", "conclusion": "1F3864",
               "limitations": "8A6D1D", "backup": "8A8A8A"}


def fit_box(img_w, img_h, bx, by, bw, bh):
    if not img_w or not img_h:
        return bx, by, bw, bh
    scale = min(bw / img_w, bh / img_h)
    w, h = img_w * scale, img_h * scale
    return bx + (bw - w) / 2, by + (bh - h) / 2, w, h


# OOXML placeholder types are case-sensitive; the catalogue keys are lowercased
# for matching, so map back to the canonical spellings for generated XML.
_PH_CANONICAL = {"ctrtitle": "ctrTitle", "title": "title", "subtitle": "subTitle",
                 "body": "body", "obj": "obj", "tx": "body"}


def ph_sp_xml(sid, name, ph_type, ph_idx, paras_xml, geom=None):
    """A semantic-placeholder shape.  The <p:ph> link (type+idx matching the
    layout) is what makes this genuine placeholder filling; when the layout
    placeholder's geometry is known we also write it explicitly so position and
    text box size are correct across renderers (some do not honour empty spPr
    inheritance).  When geometry is unknown we emit empty spPr and inherit."""
    idx_attr = f' idx="{ph_idx}"' if ph_idx not in (None, "") else ""
    canon_type = _PH_CANONICAL.get((ph_type or "").lower(), ph_type)
    if geom:
        sppr = (f'<p:spPr><a:xfrm><a:off x="{int(geom["x"])}" y="{int(geom["y"])}"/>'
                f'<a:ext cx="{int(geom["cx"])}" cy="{int(geom["cy"])}"/></a:xfrm>'
                f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>')
    else:
        sppr = '<p:spPr/>'
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{esc(name)}"/>'
            f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="{canon_type}"{idx_attr}/></p:nvPr></p:nvSpPr>'
            f'{sppr}'
            f'<p:txBody><a:bodyPr wrap="square" anchor="t"><a:normAutofit/></a:bodyPr>'
            f'<a:lstStyle/>{paras_xml}</p:txBody></p:sp>')


def _ph_type(layout_phs, *candidates):
    """First placeholder type present in the catalogued layout; returns
    (type, idx, geom)."""
    for cand in candidates:
        if cand in layout_phs:
            entry = layout_phs[cand][0]
            return cand, entry.get("idx"), entry.get("geom")
    return None, None, None


def build_title_slide_ph(meta, style, layout_phs):
    """Title slide via the template's title-layout placeholders (ctrTitle/subTitle)."""
    shapes = []
    latin = style.get("latin_font", "Arial")
    t_type, t_idx, t_geom = _ph_type(layout_phs, "ctrtitle", "title")
    title_paras = para_xml(run_xml(meta.get("title", ""), style.get("title_size", 36),
                                   bold=True, latin=latin, ea=style.get("ea_font")), align="ctr")
    shapes.append(ph_sp_xml(2, "Title", t_type, t_idx, title_paras, t_geom))
    s_type, s_idx, s_geom = _ph_type(layout_phs, "subtitle", "body")
    sub = meta.get("subtitle") or meta.get("authors", "")
    aud = meta.get("audience")
    if isinstance(aud, dict):
        aud = aud.get("type", "")
    line = " · ".join(x for x in (meta.get("venue"), aud, meta.get("date")) if x)
    sub_text = "\n".join(x for x in (sub, line) if x)
    if s_type and sub_text:
        sub_paras = "".join(
            para_xml(run_xml(ln, 16, latin=latin, ea=style.get("ea_font")), align="ctr")
            for ln in sub_text.split("\n") if ln.strip())
        shapes.append(ph_sp_xml(3, "Subtitle", s_type, s_idx, sub_paras, s_geom))
    return shapes


def build_content_slide_ph(s, style, warnings, layout_phs):
    """Content slide via the content-layout title+body placeholders (inherit)."""
    shapes = []
    latin = style.get("latin_font", "Arial")
    body_size = style.get("body_size", 16)
    t_type, t_idx, t_geom = _ph_type(layout_phs, "title", "ctrtitle")
    shapes.append(ph_sp_xml(2, "Title", t_type, t_idx,
                            para_xml(run_xml(s.get("title", ""), 24, bold=True,
                                             latin=latin, ea=style.get("ea_font"))), t_geom))
    b_type, b_idx, b_geom = _ph_type(layout_phs, "body", "obj", "tx")
    paras = ""
    for b in s.get("bullets", []):
        paras += para_xml(run_xml(b.get("text", ""), body_size,
                                  latin=latin, ea=style.get("ea_font")),
                          level=int(b.get("level", 0)), bullet=True, space_after=6)
    if s.get("takeaway"):
        paras += para_xml(run_xml(s["takeaway"], body_size, bold=True,
                                  latin=latin, ea=style.get("ea_font")))
    if b_type:
        shapes.append(ph_sp_xml(3, "Body", b_type, b_idx, paras, b_geom))
    else:  # layout has only a title placeholder: fall back to an explicit box
        shapes.append(sp_xml(3, "Bullets", 460000, 860000, SLIDE_W - 920000,
                             SLIDE_H - 1900000, paras))
    return shapes


def build_title_slide(meta, style):
    shapes = []
    latin = style.get("latin_font", "Arial")
    band = style.get("role_colors", ROLE_COLORS)["title"]
    shapes.append(sp_xml(2, "topband", 0, 0, SLIDE_W, 260000, "", fill=band))
    title_paras = para_xml(run_xml(meta.get("title", ""), style.get("title_size", 36),
                                   bold=True, color=style.get("title_color", "1A1A1A"),
                                   latin=latin, ea=style.get("ea_font")), align="ctr")
    shapes.append(sp_xml(3, "Title", 915000, 2200000, SLIDE_W - 1830000, 1500000, title_paras))
    sub = meta.get("subtitle") or meta.get("authors", "")
    if sub:
        shapes.append(sp_xml(4, "Subtitle", 915000, 3900000, SLIDE_W - 1830000, 700000,
                             para_xml(run_xml(sub, 18, color="444444", latin=latin,
                                              ea=style.get("ea_font")), align="ctr")))
    aud = meta.get("audience")
    if isinstance(aud, dict):  # audience profile object -> display its type
        aud = aud.get("type", "")
    line = " · ".join(x for x in (meta.get("venue"), aud, meta.get("date")) if x)
    if line:
        shapes.append(sp_xml(5, "MetaLine", 915000, 5700000, SLIDE_W - 1830000, 500000,
                             para_xml(run_xml(line, 13, color="777777", latin=latin,
                                              ea=style.get("ea_font")), align="ctr")))
    return shapes


def evidence_footer_text(s):
    locs = []
    for b in s.get("bullets", []):
        src = b.get("source", {})
        if src.get("file") and src.get("page"):
            locs.append(f"p.{src['page']}")
    figs = []
    for f in s.get("figures", []):
        src = f.get("source", {})
        label = src.get("figure") or os.path.basename(f.get("file", ""))
        if src.get("page"):
            label += f" (p.{src['page']})"
        figs.append(label)
    for d in s.get("data_claims", []):
        src = d.get("source", {})
        if src.get("page"):
            locs.append(f"p.{src['page']}")
    pages = sorted({l for l in locs}, key=lambda t: int(t[2:]) if t[2:].isdigit() else 0)
    src_file = ""
    for b in s.get("bullets", []):
        if b.get("source", {}).get("file"):
            src_file = b["source"]["file"]
            break
    parts = []
    if src_file and pages:
        parts.append(f"{src_file} {', '.join(pages)}")
    if figs:
        parts.append(" · ".join(figs))
    return ("Evidence: " + " | ".join(parts)) if parts else ""


def build_content_slide(s, style, warnings):
    shapes = []
    latin = style.get("latin_font", "Arial")
    role = s.get("role", "background")
    colors = style.get("role_colors", ROLE_COLORS)
    band = colors.get(role, "4C78A8")
    shapes.append(sp_xml(2, "headerband", 0, 0, SLIDE_W, 640000, "", fill=band))
    title = s.get("title", "")
    tsize = style.get("slide_title_size", 26)
    if est_lines(title, tsize, SLIDE_W - 1200000) > 2:
        warnings.append(f"slide {s.get('seq')}: title may overflow the header band")
    shapes.append(sp_xml(3, "SlideTitle", 460000, 90000, SLIDE_W - 920000, 480000,
                         para_xml(run_xml(title, tsize, bold=True, color="FFFFFF",
                                          latin=latin, ea=style.get("ea_font")))))
    figures = s.get("figures", [])
    has_fig = bool(figures)
    text_w = 6100000 if has_fig else SLIDE_W - 920000
    paras = ""
    y_used = 900000
    body_size = style.get("body_size", 16)
    for b in s.get("bullets", []):
        txt = b.get("text", "")
        n_lines = est_lines(txt, body_size, text_w - 400000)
        if n_lines > 3:
            warnings.append(f"slide {s.get('seq')}: bullet '{txt[:30]}…' needs ~{n_lines} lines; shorten it")
        paras += para_xml(run_xml(txt, body_size, color=style.get("body_color", "1A1A1A"),
                                  latin=latin, ea=style.get("ea_font")),
                          level=int(b.get("level", 0)), bullet=True, space_after=8)
        y_used += n_lines * (body_size * 1.35) * EMU_PER_PT
    if s.get("takeaway"):
        paras += para_xml(run_xml(s["takeaway"], body_size, bold=True,
                                  color=band, latin=latin, ea=style.get("ea_font")),
                          space_after=0)
    if y_used > SLIDE_H - 1100000:
        warnings.append(f"slide {s.get('seq')}: estimated content height exceeds the slide; "
                        f"reduce bullets or split the slide")
    shapes.append(sp_xml(4, "Bullets", 460000, 860000, text_w, SLIDE_H - 1900000, paras))
    sid = 10
    fig_y = 860000
    # Keep every figure and caption above the footer.  The historical fixed
    # 3.9M-EMU pitch put the second figure below the slide; multiple figures
    # now share the actual available column height instead.
    fig_count = len(figures)
    fig_gap = 180000 if fig_count > 1 else 0
    fig_bottom = SLIDE_H - 900000
    fig_slot_h = (fig_bottom - fig_y - fig_gap * (fig_count - 1)) / max(fig_count, 1)
    for f in figures:
        if fig_count == 1:
            image_h, cap_y, next_y = 3600000, fig_y + 3580000, fig_y + 3900000
        else:
            image_h = max(fig_slot_h - 320000, 1)
            cap_y = fig_y + fig_slot_h - 320000
            next_y = fig_y + fig_slot_h + fig_gap
        shapes.append(pic_xml(sid, os.path.basename(f["file"]), f["_rid"],
                              *fit_box(f.get("_w"), f.get("_h"), 6700000, fig_y, 5000000, image_h)))
        sid += 1
        cap = f.get("caption", "")
        if cap:
            shapes.append(sp_xml(sid, "FigCaption", 6700000, cap_y, 5000000, 320000,
                                 para_xml(run_xml(cap, 10.5, italic=True, color="555555",
                                                  latin=latin, ea=style.get("ea_font")))))
            sid += 1
        fig_y = next_y
    footer = evidence_footer_text(s)
    if footer:
        shapes.append(sp_xml(90, "EvidenceFooter", 460000, SLIDE_H - 620000,
                             SLIDE_W - 1400000, 320000,
                             para_xml(run_xml(footer, 9, color="8A8A8A", latin=latin,
                                              ea=style.get("ea_font")))))
    shapes.append(sp_xml(91, "PageNum", SLIDE_W - 900000, SLIDE_H - 620000, 500000, 320000,
                         para_xml(run_xml(str(s.get("seq", "")), 10, color="8A8A8A",
                                          latin=latin), align="r")))
    return shapes


# ---------------- reproducibility inputs ----------------

LAYOUT_SPEC = {
    "slide_width_emu": SLIDE_W, "slide_height_emu": SLIDE_H,
    "emu_per_pt": EMU_PER_PT,
    "title": {"band_height_emu": 260000, "title_x_emu": 915000,
              "title_y_emu": 2200000, "title_height_emu": 1500000},
    "content": {"header_height_emu": 640000, "text_x_emu": 460000,
                "text_y_emu": 860000, "text_width_with_figure_emu": 6100000,
                "figure_x_emu": 6700000, "figure_width_emu": 5000000,
                "figure_gap_emu": 180000, "footer_reserved_emu": 900000},
    "zip": {"timestamp": list(ZIP_TIMESTAMP), "entries": "lexicographically sorted",
            "compression": "deflate", "compresslevel": ZIP_COMPRESSLEVEL},
}


def _walk_key_values(value, prefix=""):
    if isinstance(value, dict):
        for key in sorted(value):
            child = value[key]
            path = f"{prefix}.{key}" if prefix else str(key)
            yield path, key, child
            yield from _walk_key_values(child, path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_key_values(child, f"{prefix}[{index}]")


def declared_fonts(ledger, style, effective_style):
    found = []
    for label, value in (("ledger", ledger), ("style", style),
                         ("effective_style", effective_style)):
        for path, key, child in _walk_key_values(value):
            normalized = str(key).lower()
            if normalized in {"font", "fonts", "font_family", "font_name",
                              "latin_font", "ea_font", "cs_font", "typeface"}:
                children = child if isinstance(child, list) else [child]
                for item in children:
                    if isinstance(item, str) and item:
                        found.append({"source": f"{label}.{path}", "name": item})
    for name in ("Arial", "Microsoft YaHei"):
        found.append({"source": "builder.default", "name": name})
    # Same font at several explicit paths is retained; exact duplicates are not.
    unique = {canonical_bytes(item): item for item in found}
    return [unique[key] for key in sorted(unique)]


def _resolve_declared(path, candidates):
    if os.path.isabs(path):
        return os.path.normpath(path)
    for base in candidates:
        if base:
            resolved = os.path.normpath(os.path.join(base, path))
            if os.path.isfile(resolved):
                return resolved
    base = next((base for base in candidates if base), ".")
    return os.path.normpath(os.path.join(base, path))


def source_data_records(ledger, ledger_path, assets_dir):
    declared = set()
    for _path, key, child in _walk_key_values(ledger):
        if key == "source" and isinstance(child, dict) and isinstance(child.get("file"), str):
            declared.add(child["file"])
        elif str(key).lower() in {"data_file", "data_path", "source_file"} and isinstance(child, str):
            declared.add(child)
    ledger_dir = os.path.dirname(os.path.abspath(ledger_path))
    records = [file_record(_resolve_declared(path, (ledger_dir, assets_dir, ".")),
                           "source_data", path) for path in sorted(declared)]
    return sorted(records, key=lambda item: (item["logical_path"], item["path"]))


def asset_records(ledger, ledger_path, assets_dir, scan_directory, excluded=()):
    declared = set()
    for slide in ledger.get("slides", []):
        for figure in slide.get("figures", []):
            if isinstance(figure.get("file"), str):
                declared.add(figure["file"])
    ledger_dir = os.path.dirname(os.path.abspath(ledger_path))
    excluded_real = {os.path.realpath(path) for path in excluded if path}
    records = []
    seen = set()
    for logical in sorted(declared):
        path = _resolve_declared(logical, (assets_dir, ledger_dir, "."))
        record = file_record(path, "asset", logical)
        key = (record["logical_path"], record["path"])
        seen.add(key)
        records.append(record)
    # An explicitly supplied asset directory is an input in its entirety, not just
    # the currently referenced subset.  Output/fingerprint/report files are excluded.
    if scan_directory and assets_dir and os.path.isdir(assets_dir):
        root = os.path.abspath(assets_dir)
        for directory, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for filename in sorted(filenames):
                path = os.path.join(directory, filename)
                if os.path.realpath(path) in excluded_real:
                    continue
                logical = os.path.relpath(path, root).replace(os.sep, "/")
                record = file_record(path, "asset", logical)
                key = (record["logical_path"], record["path"])
                if key not in seen:
                    seen.add(key)
                    records.append(record)
    return sorted(records, key=lambda item: (item["logical_path"], item["path"]))


def write_build_fingerprint(out_path, ledger_path, style_path, ledger, style,
                            effective_style, assets_dir, scan_assets, template_path,
                            mode, strict_layout, fingerprint_path, report_path=None,
                            template_info=None):
    renderers = renderer_inventory()
    source_data = source_data_records(ledger, ledger_path, assets_dir)
    assets = asset_records(ledger, ledger_path, assets_dir, scan_assets,
                           excluded=(out_path, fingerprint_path, report_path))
    template = file_record(template_path, "template", os.path.basename(template_path)) \
        if template_path else None
    fonts = declared_fonts(ledger, style, effective_style)
    template_details = template_fingerprint_details(template_info)
    parameters = {"mode": mode, "strict_layout": bool(strict_layout),
                  "asset_directory_scanned": bool(scan_assets),
                  "template_used": bool(template_path),
                  "supported_scope": SUPPORTED_SCOPE,
                  "template_selection": template_details}
    ledger_sha = sha256_bytes(canonical_bytes(ledger))
    style_sha = sha256_bytes(canonical_bytes(style))
    effective_style_sha = sha256_bytes(canonical_bytes(effective_style))
    layout_sha = sha256_bytes(canonical_bytes(LAYOUT_SPEC))
    fonts_sha = sha256_bytes(canonical_bytes(fonts))
    source_sha = sha256_bytes(canonical_bytes(
        [fingerprint_file_record(item) for item in source_data]))
    assets_sha = sha256_bytes(canonical_bytes(
        [fingerprint_file_record(item) for item in assets]))
    renderer_payload = {name: tool_identity(record) for name, record in renderers.items()}
    builder = {"name": "pptx_build.py", "version": PPTX_BUILDER_VERSION,
               "sha256": sha256_file(os.path.abspath(__file__)),
               "helper_sha256": sha256_file(os.path.join(
                   os.path.dirname(os.path.abspath(__file__)), "reproducibility.py")),
               "template_helper_sha256": sha256_file(os.path.join(
                   os.path.dirname(os.path.abspath(__file__)), "template_safe.py"))}
    components = {
        "ledger_sha256": ledger_sha, "style_sha256": style_sha,
        "effective_style_sha256": effective_style_sha, "layout_sha256": layout_sha,
        "fonts_sha256": fonts_sha, "parameters": parameters,
        "source_data_sha256": source_sha, "assets_sha256": assets_sha,
        "source_data": [fingerprint_file_record(item) for item in source_data],
        "assets": [fingerprint_file_record(item) for item in assets],
        "template": fingerprint_file_record(template) if template else None,
        "template_sha256": template["sha256"] if template else None,
        "template_available": template["available"] if template else False,
        "template_selection": template_details,
        "builder": builder, "renderers": renderer_payload,
    }
    fingerprint = combined_fingerprint(components)
    primary_renderer = renderers["libreoffice"]
    document = {
        "schema": FINGERPRINT_SCHEMA, "fingerprint": fingerprint,
        "builder": builder, "builder_version": PPTX_BUILDER_VERSION,
        "ledger": {"path": os.path.abspath(ledger_path),
                   "raw_sha256": sha256_file(ledger_path), "canonical_sha256": ledger_sha,
                   "canonical": ledger},
        "spec_sha256": ledger_sha, "style_sha256": style_sha,
        "layout_sha256": layout_sha, "fonts_sha256": fonts_sha,
        "style": {"path": os.path.abspath(style_path),
                  "raw_sha256": sha256_file(style_path), "canonical_sha256": style_sha,
                  "canonical": style},
        "effective_style": {"canonical_sha256": effective_style_sha,
                            "canonical": effective_style},
        "layout": {"canonical_sha256": layout_sha, "canonical": LAYOUT_SPEC},
        "fonts": {"canonical_sha256": fonts_sha, "declared": fonts},
        "parameters": parameters, "source_data": source_data, "assets": assets,
        "data_sha256": source_sha, "assets_sha256": assets_sha,
        "template": template, "template_sha256": template["sha256"] if template else None,
        "template_selection": template_details,
        "selected_layout": template_details["selected_layout"] if template_details else None,
        "selected_master": template_details["selected_master"] if template_details else None,
        "selected_theme": template_details["selected_theme"] if template_details else None,
        "theme_adaptation": template_details["theme_adaptation"] if template_details else None,
        "supported_scope": SUPPORTED_SCOPE,
        "verification": template_details["verification"] if template_details else None,
        "renderer": tool_identity(primary_renderer),
        "renderer_name": primary_renderer["name"],
        "renderer_version": primary_renderer.get("version"),
        "renderer_available": primary_renderer["available"],
        "renderers": renderer_payload,
        "components": components, "pptx_sha256": sha256_file(out_path),
        "pptx_size_bytes": os.path.getsize(out_path),
    }
    with open(fingerprint_path, "w", encoding="utf-8") as fh:
        json.dump(document, fh, ensure_ascii=False, indent=2, sort_keys=True,
                  allow_nan=False)
        fh.write("\n")
    return document


# ---------------- package assembly ----------------

def build_deck(ledger, style, assets_dir, out_path, warnings, template_info=None):
    slides = sorted(ledger.get("slides", []), key=lambda s: s.get("seq", 0))
    meta = ledger.get("meta", {})
    # Real placeholder fill is used when the template exposes title/content
    # semantic-placeholder layouts; otherwise we keep the blank-layout subset.
    ph_layouts = (template_info or {}).get("placeholder_layouts") or {}
    ph_title = ph_layouts.get("title")
    ph_content = ph_layouts.get("content")
    placeholder_mode = bool(ph_title and ph_content)
    media = []           # (arcname, absolute path)
    slide_parts = []     # (slide_xml, notes_xml, image_rids, layout_target)
    img_counter = 0
    for idx, s in enumerate(slides, start=1):
        image_rids = []
        for f in s.get("figures", []):
            path = f.get("file", "")
            if not os.path.isabs(path):
                path = os.path.join(assets_dir or ".", path)
            if not os.path.exists(path):
                warnings.append(f"slide {s.get('seq')}: figure file missing: {path}")
                continue
            img_counter += 1
            ext = os.path.splitext(path)[1].lower().lstrip(".") or "png"
            arc = f"ppt/media/image{img_counter}.{ext}"
            media.append((arc, path))
            size = img_size(path)
            f["_rid"] = f"rId{10 + img_counter}"
            f["_w"], f["_h"] = (size if size else (None, None))
            image_rids.append((f["_rid"], f"../media/image{img_counter}.{ext}"))
        is_title = s.get("role") == "title" or (idx == 1 and s.get("role") == "title")
        if placeholder_mode:
            role = "title" if is_title else "content"
            if is_title:
                shapes = build_title_slide_ph(
                    {**meta, **{"title": s.get("title", meta.get("title", "")),
                                "subtitle": s.get("subtitle", meta.get("subtitle", meta.get("authors", "")))}},
                    style, ph_title["placeholders"])
            else:
                # Figures are not placeholder-fillable; keep them on the blank
                # subset path so images are never dropped or distorted, and so
                # the slide does not inherit empty prompt placeholders.
                if s.get("figures"):
                    role = "blank"
                    shapes = build_content_slide(s, style, warnings)
                else:
                    shapes = build_content_slide_ph(s, style, warnings,
                                                    ph_content["placeholders"])
            if role == "blank":
                layout_target = "../slideLayouts/slideLayout1.xml"
            else:
                layout_target = ph_layout_target(idx, role)
        else:
            if is_title:
                shapes = build_title_slide({**meta, **{"title": s.get("title", meta.get("title", "")),
                                                       "subtitle": s.get("subtitle", meta.get("subtitle", meta.get("authors", "")))}},
                                           style)
            else:
                shapes = build_content_slide(s, style, warnings)
            layout_target = "../slideLayouts/slideLayout1.xml"
        slide_parts.append((slide_xml(shapes), notes_xml(s.get("notes", " ")),
                            image_rids, idx, layout_target))
    n = len(slide_parts)
    media_exts = [os.path.splitext(a)[1].lstrip(".") for a, _ in media]
    parts = {
        "[Content_Types].xml": content_types(n, media_exts),
        "_rels/.rels": ROOT_RELS,
        "docProps/core.xml": CORE_XML.replace("__TITLE__", esc(meta.get("title", "deck"))),
        "docProps/app.xml": APP_XML,
        "ppt/presentation.xml": presentation_xml(n),
        "ppt/_rels/presentation.xml.rels": presentation_rels(n),
        "ppt/slideMasters/slideMaster1.xml": MASTER_XML,
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": MASTER_RELS,
        "ppt/slideLayouts/slideLayout1.xml": LAYOUT_XML,
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": LAYOUT_RELS,
        "ppt/notesMasters/notesMaster1.xml": NOTES_MASTER_XML,
        "ppt/notesMasters/_rels/notesMaster1.xml.rels": NOTES_MASTER_RELS,
        "ppt/theme/theme1.xml": THEME_XML,
    }
    for sx, nx, image_rids, idx, layout_target in slide_parts:
        parts[f"ppt/slides/slide{idx}.xml"] = sx
        parts[f"ppt/slides/_rels/slide{idx}.xml.rels"] = slide_rels(image_rids, idx, layout_target)
        parts[f"ppt/notesSlides/notesSlide{idx}.xml"] = nx
        parts[f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels"] = notes_rels(idx)
    for arc, path in media:
        with open(path, "rb") as fh:
            parts[arc] = fh.read()
    if template_info is not None:
        parts = adapt_template_package(template_info, parts)
    # One complete map and one deterministic write: no append or repair pass.
    write_deterministic_zip(out_path, parts)
    return n


def reject_template(args, error):
    """Fail closed with a specific unsupported_* code and partial evidence."""
    fingerprint_path = args.fingerprint_out or args.out + ".fingerprint.json"
    for path in (args.out, fingerprint_path,
                 args.out + ".scratch.tmp", args.out + ".fixtmp"):
        try:
            if path and os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
    report = {"status": "error", "partial": True, "error_code": error.code,
              "errors": [{"code": error.code, "message": error.message,
                          "details": error.details}],
              "out": args.out, "template": args.template,
              "mode": "template-safe-subset", "supported_scope": SUPPORTED_SCOPE}
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
    print(f"ERROR [{error.code}]: {error.message}", file=sys.stderr)
    raise SystemExit(2)


def main():
    ap = argparse.ArgumentParser(description="Build an editable PPTX from a slide ledger (stdlib).")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--style", required=True)
    ap.add_argument("--assets", default=None,
                    help="asset directory; when explicit, every file in it is fingerprinted")
    ap.add_argument("--template", default=None,
                    help="fail-closed single-master/theme 16:9 safe-subset adaptation")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default=None)
    ap.add_argument("--fingerprint-out", default=None,
                    help="fingerprint JSON path (default: <out>.fingerprint.json)")
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 when warnings include delivery-blocking layout issues")
    args = ap.parse_args()
    warnings = []
    template_info = None
    mode = "scratch"
    if args.template:
        mode = "template-safe-subset"
        try:
            template_info = analyze_template(args.template)
        except TemplateUnsupported as error:
            reject_template(args, error)

    with open(args.ledger, encoding="utf-8") as fh:
        ledger = json.load(fh)
    with open(args.style, encoding="utf-8") as fh:
        style = json.load(fh)
    requested_style = copy.deepcopy(style)
    if template_info is not None:
        theme = extract_theme(template_info["theme"],
                              template_info["_parts"][template_info["theme"]])
        style, adaptation = adapt_style_to_theme(style, theme, warnings)
        template_info["theme_adaptation"] = adaptation
    build_ledger = copy.deepcopy(ledger)  # keep the canonical input free of _rid/_w/_h
    assets_dir = args.assets or "."
    visible_ledger = {"meta": ledger.get("meta", {}),
                      "slides": [{k: v for k, v in slide.items() if k != "notes"}
                                 for slide in ledger.get("slides", [])]}
    font_issue = cjk_font_issue(json.dumps(visible_ledger, ensure_ascii=False))
    if font_issue:
        warnings.append(font_issue)
    try:
        n = build_deck(build_ledger, style, assets_dir, args.out, warnings,
                       template_info=template_info)
    except TemplateUnsupported as error:
        reject_template(args, error)
    with zipfile.ZipFile(args.out) as built:
        for issue in pptx_layout_issues(built):
            if issue not in warnings:
                warnings.append(issue)
    delivery_errors, _ = split_issues(warnings)
    fingerprint_path = args.fingerprint_out or args.out + ".fingerprint.json"
    fingerprint = write_build_fingerprint(
        args.out, args.ledger, args.style, ledger, requested_style, style, assets_dir,
        args.assets is not None, args.template, mode, args.strict_layout,
        fingerprint_path, args.report, template_info=template_info)
    report = {"status": "ok", "partial": False,
              "out": args.out, "mode": mode, "slides": n,
              "warnings": warnings, "supported_scope": SUPPORTED_SCOPE,
              "delivery_errors": delivery_errors,
              "layout_status": "fail" if delivery_errors else "pass",
              "size_bytes": os.path.getsize(args.out),
              "pptx_sha256": fingerprint["pptx_sha256"],
              "fingerprint": fingerprint["fingerprint"],
              "fingerprint_file": fingerprint_path,
              "builder_version": PPTX_BUILDER_VERSION,
              "effective_style_sha256": fingerprint["effective_style"]["canonical_sha256"],
              "template_sha256": fingerprint["template_sha256"],
              "renderer": fingerprint["renderer"]}
    if template_info is not None:
        report.update({"selected_layout": template_info["selected_layout"],
                       "selected_master": template_info["master"],
                       "selected_theme": template_info["theme"],
                       "notes_master": template_info["notes_master"],
                       "theme_adaptation": template_info["theme_adaptation"],
                       "verification": template_info["verification"]})
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    print(f"OK: wrote {args.out} ({n} slides, mode={mode}, {len(warnings)} warning(s))")
    print(f"FINGERPRINT {fingerprint['fingerprint']} -> {fingerprint_path}")
    if args.strict_layout and delivery_errors:
        sys.exit(2)


if __name__ == "__main__":
    main()
