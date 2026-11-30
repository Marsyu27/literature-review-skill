#!/usr/bin/env python3
"""pptx_build.py -- build a real, editable PPTX deck from a slide ledger.

Part of the paper-to-deck-studio skill. Pure Python 3 stdlib (zipfile + XML);
no python-pptx required. If python-pptx IS importable and a --template is given,
it is used for placeholder-faithful adaptation; otherwise the bundled stdlib
writer is used (scratch decks always; template decks via theme-preserving repack).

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
import json
import os
import shutil
import struct
import sys
import zipfile
import xml.sax.saxutils as su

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
    for f in figures:
        shapes.append(pic_xml(sid, os.path.basename(f["file"]), f["_rid"],
                              *fit_box(f.get("_w"), f.get("_h"), 6700000, fig_y, 5000000, 3600000)))
        sid += 1
        fig_y += 3900000
        cap = f.get("caption", "")
        if cap:
            shapes.append(sp_xml(sid, "FigCaption", 6700000, fig_y - 320000, 5000000, 320000,
                                 para_xml(run_xml(cap, 10.5, italic=True, color="555555",
                                                  latin=latin, ea=style.get("ea_font")))))
            sid += 1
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


# ---------------- package assembly ----------------

def build_deck(ledger, style, assets_dir, out_path, warnings):
    slides = sorted(ledger.get("slides", []), key=lambda s: s.get("seq", 0))
    meta = ledger.get("meta", {})
    media = []           # (arcname, absolute path)
    slide_parts = []     # (slide_xml, notes_xml, image_rids)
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
        if s.get("role") == "title" or idx == 1 and s.get("role") == "title":
            shapes = build_title_slide({**meta, **{"title": s.get("title", meta.get("title", "")),
                                                   "subtitle": s.get("subtitle", meta.get("subtitle", meta.get("authors", "")))}},
                                       style)
        else:
            shapes = build_content_slide(s, style, warnings)
        slide_parts.append((slide_xml(shapes), notes_xml(s.get("notes", " ")),
                            image_rids, idx))
    n = len(slide_parts)
    media_exts = [os.path.splitext(a)[1].lstrip(".") for a, _ in media]
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types(n, media_exts))
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("docProps/core.xml", CORE_XML.replace("__TITLE__", esc(meta.get("title", "deck"))))
        z.writestr("docProps/app.xml", APP_XML)
        z.writestr("ppt/presentation.xml", presentation_xml(n))
        z.writestr("ppt/_rels/presentation.xml.rels", presentation_rels(n))
        z.writestr("ppt/slideMasters/slideMaster1.xml", MASTER_XML)
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", MASTER_RELS)
        z.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT_XML)
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", LAYOUT_RELS)
        z.writestr("ppt/notesMasters/notesMaster1.xml", NOTES_MASTER_XML)
        z.writestr("ppt/notesMasters/_rels/notesMaster1.xml.rels", NOTES_MASTER_RELS)
        z.writestr("ppt/theme/theme1.xml", THEME_XML)
        for sx, nx, image_rids, idx in slide_parts:
            z.writestr(f"ppt/slides/slide{idx}.xml", sx)
            z.writestr(f"ppt/slides/_rels/slide{idx}.xml.rels", slide_rels(image_rids, idx))
            z.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", nx)
            z.writestr(f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels", notes_rels(idx))
        for arc, path in media:
            z.write(path, arc)
    return n


# ---------------- template theme extraction ----------------

def extract_theme(pptx_path):
    """Read the template's first theme part: color scheme + major/minor fonts.
    Returns {"colors": {dk1..accent6: hex}, "latin": str, "ea": str}. Stdlib only."""
    import re as _re
    import xml.etree.ElementTree as _ET
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    with zipfile.ZipFile(pptx_path) as z:
        themes = sorted(n for n in z.namelist()
                        if _re.fullmatch(r"ppt/theme/theme\d+\.xml", n))
        if not themes:
            return {}
        try:
            root = _ET.fromstring(z.read(themes[0]))
        except _ET.ParseError:
            return {}
    out = {"colors": {}}
    scheme = root.find(".//a:clrScheme", ns)
    if scheme is not None:
        for child in scheme:
            name = child.tag.split("}")[-1]
            srgb = child.find(".//a:srgbClr", ns)
            sysc = child.find(".//a:sysClr", ns)
            if srgb is not None:
                out["colors"][name] = srgb.get("val")
            elif sysc is not None and sysc.get("lastClr"):
                out["colors"][name] = sysc.get("lastClr")
    for tag, key in (("majorFont", "major"), ("minorFont", "minor")):
        fnt = root.find(f".//a:{tag}", ns)
        if fnt is not None:
            latin = fnt.find("a:latin", ns)
            ea = fnt.find("a:ea", ns)
            if latin is not None and latin.get("typeface"):
                out.setdefault("latin", latin.get("typeface")) if key == "minor" else None
            if key == "minor" and latin is not None and latin.get("typeface"):
                out["latin"] = latin.get("typeface")
            if key == "minor" and ea is not None and ea.get("typeface"):
                out["ea"] = ea.get("typeface")
    return out


def adapt_style_to_theme(style, theme, warnings):
    """Map the template theme onto the deck style: role bands from the theme's
    accent colors, fonts from the theme's minor font. Keeps the deck visually
    inside the template instead of overriding it."""
    colors = theme.get("colors", {})
    if not colors:
        warnings.append("template theme has no readable color scheme; keeping the style preset")
        return style
    adapted = dict(style)
    rc = dict(style.get("role_colors", ROLE_COLORS))
    mapping = {"title": "accent1", "background": "accent2", "methods": "accent3",
               "results": "accent4", "discussion": "accent5", "conclusion": "dk2",
               "limitations": "accent6", "backup": "accent6"}
    applied = {}
    for role, slot in mapping.items():
        if colors.get(slot):
            rc[role] = colors[slot]
            applied[role] = colors[slot]
    adapted["role_colors"] = rc
    if theme.get("ea"):
        adapted["ea_font"] = theme["ea"]
    if theme.get("latin"):
        adapted["latin_font"] = theme["latin"]
    adapted["_theme_applied"] = applied
    adapted["_theme_source"] = "template"
    return adapted


def template_repack(template_path, ledger, style, assets_dir, out_path, warnings):
    """Stdlib template mode: keep the template's masters/layouts/theme/media,
    rebuild the slide list from the ledger (theme-preserving)."""
    try:
        import pptx  # noqa: F401  -- placeholder-faithful path when available
        warnings.append("python-pptx detected but this builder uses the stdlib repack; "
                        "placeholder-level mapping is approximate (recorded)")
    except ImportError:
        pass
    tmp_build = out_path + ".scratch.tmp"
    n = build_deck(ledger, style, assets_dir, tmp_build, warnings)
    with zipfile.ZipFile(template_path) as zt, \
         zipfile.ZipFile(tmp_build) as zs, \
         zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zo:
        skip_prefixes = ("ppt/slides/", "ppt/notesSlides/", "ppt/media/")
        skip_exact = {"[Content_Types].xml", "ppt/presentation.xml",
                      "ppt/_rels/presentation.xml.rels", "docProps/core.xml",
                      "docProps/app.xml"}
        for item in zt.namelist():
            if item in skip_exact or item.startswith(skip_prefixes):
                continue
            zo.writestr(item, zt.read(item))
        for item in zs.namelist():
            if item.startswith(("ppt/slides/", "ppt/notesSlides/", "ppt/media/")) or \
               item in skip_exact:
                zo.writestr(item, zs.read(item))
        # template masters/layouts may use different layout rel targets; our slides
        # reference ../slideLayouts/slideLayout1.xml which the template may not have.
        # Point slide rels at the first layout found in the template package.
    os.remove(tmp_build)
    # fix slide->layout rel targets to an existing layout part
    _fix_layout_targets(out_path)
    return n


def _fix_layout_targets(pptx_path):
    """Point each slide's layout rel at an existing layout part of the template.
    No-op when the current target is already valid; rewrites the whole zip
    (never appends) to avoid duplicate entries."""
    import re
    with zipfile.ZipFile(pptx_path) as z:
        names = z.namelist()
        layouts = sorted(nm for nm in names
                         if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", nm))
        if not layouts:
            return
        target = "../slideLayouts/" + os.path.basename(layouts[0])
        buf = {}
        for nm in names:
            if not re.fullmatch(r"ppt/slides/_rels/slide\d+\.xml\.rels", nm):
                continue
            txt = z.read(nm).decode("utf-8")
            m = re.search(r'Type="[^"]*/slideLayout" Target="([^"]+)"', txt)
            cur = m.group(1) if m else None
            if cur and ("ppt/slideLayouts/" + cur.rsplit("/", 1)[-1]) in names:
                continue  # already points at an existing layout
            txt2 = re.sub(r'(Type="[^"]*/slideLayout" Target=")[^"]+(")',
                          rf"\g<1>{target}\g<2>", txt)
            if txt2 != txt:
                buf[nm] = txt2
    if not buf:
        return
    tmp = pptx_path + ".fixtmp"
    with zipfile.ZipFile(pptx_path) as zin, \
         zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, buf.get(item.filename) or zin.read(item.filename))
    os.replace(tmp, pptx_path)


def main():
    ap = argparse.ArgumentParser(description="Build an editable PPTX from a slide ledger (stdlib).")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--style", required=True)
    ap.add_argument("--assets", default=".")
    ap.add_argument("--template", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    with open(args.ledger, encoding="utf-8") as fh:
        ledger = json.load(fh)
    with open(args.style, encoding="utf-8") as fh:
        style = json.load(fh)
    warnings = []
    mode = "scratch"
    theme_applied = {}
    if args.template:
        if not os.path.exists(args.template):
            raise SystemExit(f"ERROR: template not found: {args.template}")
        mode = "template-repack"
        theme = extract_theme(args.template)
        if theme:
            style = adapt_style_to_theme(style, theme, warnings)
            theme_applied = {"colors_mapped": style.get("_theme_applied", {}),
                             "ea_font": style.get("ea_font"),
                             "slots_read": sorted(theme.get("colors", {}).keys())}
        else:
            warnings.append("no theme part readable in template; style preset kept")
        n = template_repack(args.template, ledger, style, args.assets, args.out, warnings)
    else:
        n = build_deck(ledger, style, args.assets, args.out, warnings)
    report = {"out": args.out, "mode": mode, "slides": n,
              "theme_adaptation": theme_applied,
              "warnings": warnings,
              "size_bytes": os.path.getsize(args.out)}
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    print(f"OK: wrote {args.out} ({n} slides, mode={mode}, {len(warnings)} warning(s))")


if __name__ == "__main__":
    main()
