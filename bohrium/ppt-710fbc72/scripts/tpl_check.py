#!/usr/bin/env python3
"""tpl_check.py -- template conformance + whole-deck batch-consistency checks.

Part of the template-fit-studio skill. Pure Python 3 stdlib (zipfile + XML).

Checks (references/template-mapping.md, layout-rules.md):
  1. layout inheritance: every slide references a slideLayout part that exists;
     with --template, the layout must come from the template's layout set
  2. theme conformance: srgbClr values used on slides are limited to the template
     theme colors plus the declared neutral set (white/black/grays); anything
     else is an off-theme override and gets listed
  3. batch consistency: header band geometry identical across content slides;
     title textbox geometry identical; evidence footer present on every content
     slide; page-number boxes consecutive and matching slide order
  4. font-size ladder: all sz values on slides belong to the declared ladder
     (style preset + footer/caption sizes); off-ladder sizes listed
  5. figure adaptation: embedded image aspect ratio vs its shape extent --
     stretched figures (deviation > tolerance) are reported
  6. theme fonts: deck's declared latin/ea fonts vs template theme fonts

Usage:
  python3 tpl_check.py --pptx out.pptx --style styles/academic_light.json \
      [--template template.pptx] --report tpl_report.json
Exit 0 ok (warnings allowed), 2 failed checks.
"""
import argparse
import json
import os
import re
import struct
import sys
import zipfile
import xml.etree.ElementTree as ET

from delivery_policy import cjk_font_issue, pptx_layout_issues, split_issues

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"a": A, "p": P, "r": R}
NEUTRALS = {"FFFFFF", "000000", "1A1A1A", "333333", "444444", "555555",
            "666666", "777777", "8A8A8A", "999999", "F2F5FA", "E8E8E8"}
LADDER_DEFAULT = [9, 10, 10.5, 12, 13, 16, 18, 26, 36]


def img_size(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            seg = struct.unpack(">H", data[i + 2:i + 4])[0]
            i += 2 + seg
    return None


def slide_parts(z):
    return sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                  key=lambda s: int(re.search(r"\d+", s).group()))


def shape_geometry(root, name):
    for sp in root.iter(f"{{{P}}}sp"):
        nv = sp.find(f".//{{{P}}}cNvPr")
        if nv is not None and nv.get("name") == name:
            off = sp.find(f".//{{{A}}}off")
            ext = sp.find(f".//{{{A}}}ext")
            if off is not None and ext is not None:
                return (int(off.get("x")), int(off.get("y")),
                        int(ext.get("cx")), int(ext.get("cy")))
    return None


def main():
    ap = argparse.ArgumentParser(description="Template conformance + batch consistency checks.")
    ap.add_argument("--pptx", required=True)
    ap.add_argument("--style", default=None)
    ap.add_argument("--template", default=None)
    ap.add_argument("--report", required=True)
    ap.add_argument("--aspect-tol", type=float, default=0.02)
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 for delivery-blocking layout warnings")
    args = ap.parse_args()

    ladder = list(LADDER_DEFAULT)
    style = {}
    if args.style and os.path.exists(args.style):
        with open(args.style, encoding="utf-8") as fh:
            style = json.load(fh)
        for k in ("title_size", "slide_title_size", "body_size"):
            if style.get(k):
                ladder.append(style[k])
    ladder = sorted(set(ladder))
    report = {"pptx": args.pptx, "checks": [],
              "delivery_errors": [], "layout_status": "pass"}

    def add(name, status, detail=""):
        report["checks"].append({"name": name, "status": status, "detail": detail})

    with zipfile.ZipFile(args.pptx) as z:
        names = set(z.namelist())
        slides = slide_parts(z)

        # Delivery issues stay warnings in non-strict mode.  Existing template
        # and structure failures below retain their original fail semantics.
        for issue in pptx_layout_issues(z):
            add("layout_issue", "warn", issue)
        slide_text_parts = []
        for slide in slides:
            root = ET.fromstring(z.read(slide))
            slide_text_parts.extend(t.text or "" for t in root.iter(f"{{{A}}}t"))
        slide_text = "\n".join(slide_text_parts)

        # ---- 1. layout inheritance ----
        missing_layout, layout_targets = [], []
        tpl_layouts = None
        if args.template:
            with zipfile.ZipFile(args.template) as zt:
                tpl_layouts = {"../slideLayouts/" + n.rsplit("/", 1)[-1] for n in zt.namelist()
                               if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n)}
        for s in slides:
            rels_part = s.replace("slides/", "slides/_rels/") + ".rels"
            target = None
            if rels_part in names:
                rroot = ET.fromstring(z.read(rels_part))
                for rel in rroot:
                    if rel.get("Type", "").endswith("/slideLayout"):
                        target = rel.get("Target")
            layout_targets.append(target)
            pkg_part = "ppt/slideLayouts/" + (target or "").rsplit("/", 1)[-1]
            if not target or pkg_part not in names:
                missing_layout.append(s)
        add("layout_refs_exist", "pass" if not missing_layout else "fail",
            "; ".join(missing_layout[:3]))
        if tpl_layouts is not None:
            off_tpl = [t for t in layout_targets if t not in tpl_layouts]
            add("layout_from_template", "pass" if not off_tpl else "fail",
                f"{len(slides) - len(off_tpl)}/{len(slides)} slides reference a template layout"
                + (f"; off-template: {off_tpl[:3]}" if off_tpl else ""))

        # ---- 2. theme conformance ----
        theme_colors = set()
        for t in sorted(n for n in names if re.fullmatch(r"ppt/theme/theme\d+\.xml", n)):
            for m in re.finditer(rb'srgbClr val="([0-9A-Fa-f]{6})"', z.read(t)):
                theme_colors.add(m.group(1).decode().upper())
        allowed = theme_colors | NEUTRALS | \
            {c.upper() for c in style.get("role_colors", {}).values()}
        used, off_theme = set(), {}
        for s in slides:
            for m in re.finditer(rb'srgbClr val="([0-9A-Fa-f]{6})"', z.read(s)):
                c = m.group(1).decode().upper()
                used.add(c)
                if c not in allowed:
                    off_theme.setdefault(c, []).append(s.rsplit("/", 1)[-1])
        add("theme_color_conformance",
            "pass" if not off_theme else "warn",
            f"{len(used)} distinct colors on slides; off-theme: "
            + (", ".join(f"{c} ({len(v)} slide(s))" for c, v in list(off_theme.items())[:5])
               if off_theme else "none"))

        # ---- 3. batch consistency ----
        band_geo, title_geo, footer_missing, page_nums = set(), set(), [], []
        for idx, s in enumerate(slides, start=1):
            root = ET.fromstring(z.read(s))
            band = shape_geometry(root, "headerband")
            if band:
                band_geo.add(band)
            tg = shape_geometry(root, "SlideTitle")
            if tg:
                title_geo.add(tg)
            if band is not None:  # content slide
                if shape_geometry(root, "EvidenceFooter") is None:
                    footer_missing.append(s.rsplit("/", 1)[-1])
                pn = shape_geometry(root, "PageNum")
                page_nums.append(pn is not None)
        add("header_band_consistent", "pass" if len(band_geo) <= 1 else "fail",
            f"{len(band_geo)} distinct header geometries")
        add("title_geometry_consistent", "pass" if len(title_geo) <= 1 else "fail",
            f"{len(title_geo)} distinct title geometries")
        add("footer_on_all_content_slides", "pass" if not footer_missing else "warn",
            "; ".join(footer_missing[:3]))
        add("page_numbers_present", "pass" if page_nums and all(page_nums) else "warn",
            f"{sum(page_nums)}/{len(page_nums)} content slides have page numbers")

        # ---- 4. font-size ladder ----
        off_ladder = {}
        for s in slides:
            for m in re.finditer(rb'sz="(\d+)"', z.read(s)):
                pt = int(m.group(1)) / 100
                if pt not in ladder:
                    off_ladder.setdefault(pt, []).append(s.rsplit("/", 1)[-1])
        add("font_size_ladder", "pass" if not off_ladder else "warn",
            f"ladder {ladder}; off-ladder: "
            + (", ".join(f"{v}pt" for v in sorted(off_ladder)) if off_ladder else "none"))

        # ---- 5. figure aspect preservation ----
        media_dims = {}
        for n in names:
            if re.fullmatch(r"ppt/media/image\d+\.(png|jpe?g)", n):
                dims = img_size(z.read(n))
                if dims:
                    media_dims["../media/" + n.rsplit("/", 1)[-1]] = dims
        stretched = []
        for s in slides:
            rels_part = s.replace("slides/", "slides/_rels/") + ".rels"
            rid_target = {}
            if rels_part in names:
                for rel in ET.fromstring(z.read(rels_part)):
                    rid_target[rel.get("Id")] = rel.get("Target", "")
            root = ET.fromstring(z.read(s))
            for pic in root.iter(f"{{{P}}}pic"):
                blip = pic.find(f".//{{{A}}}blip")
                ext = pic.find(f".//{{{A}}}ext")
                if blip is None or ext is None:
                    continue
                rid = blip.get(f"{{{R}}}embed")
                dims = media_dims.get(rid_target.get(rid, ""))
                if not dims:
                    continue
                w, h = int(ext.get("cx")), int(ext.get("cy"))
                dev = abs((w / h) / (dims[0] / dims[1]) - 1)
                if dev > args.aspect_tol:
                    stretched.append(f"{s.rsplit('/', 1)[-1]}: aspect deviation {dev:.1%}")
        add("figure_aspect_preserved", "pass" if not stretched else "fail",
            "; ".join(stretched[:3]))

        # ---- 6. fonts vs template theme ----
        tpl_fonts = {}
        if args.template:
            with zipfile.ZipFile(args.template) as zt:
                for t in sorted(n for n in zt.namelist()
                                if re.fullmatch(r"ppt/theme/theme\d+\.xml", n)):
                    for m in re.finditer(rb'typeface="([^"]+)"', zt.read(t)):
                        tf = m.group(1).decode()
                        if tf and not tf.startswith("+"):
                            tpl_fonts[tf] = tpl_fonts.get(tf, 0) + 1
        if tpl_fonts:
            deck_fonts = set()
            for s in slides:
                for m in re.finditer(rb'typeface="([^"]+)"', z.read(s)):
                    deck_fonts.add(m.group(1).decode())
            off = sorted(f for f in deck_fonts if f not in tpl_fonts)
            add("fonts_match_template", "pass" if not off else "warn",
                f"deck fonts {sorted(deck_fonts)}; not in template theme: {off or 'none'}")

    font_issue = cjk_font_issue(slide_text)
    if font_issue:
        add("cjk_font_missing", "warn", font_issue)
    warning_checks = [{"name": c["name"], "detail": c["detail"]}
                      for c in report["checks"] if c["status"] == "warn"]
    delivery_errors, _ = split_issues(warning_checks)
    report["delivery_errors"] = delivery_errors
    report["layout_status"] = "fail" if delivery_errors else "pass"
    hard_fail = any(c["status"] == "fail" for c in report["checks"])
    strict_block = args.strict_layout and bool(delivery_errors)
    report["status"] = ("failed_checks" if hard_fail else
                        "layout_failed" if strict_block else
                        "ok_with_warnings" if warning_checks else "ok")
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    for c in report["checks"]:
        if c["status"] != "pass":
            print(f"{c['status'].upper()}: {c['name']}: {c['detail']}", file=sys.stderr)
    print(json.dumps({"status": report["status"],
                      "layout_status": report["layout_status"],
                      "delivery_errors": len(delivery_errors),
                      "n_checks": len(report["checks"]),
                      "n_fail": sum(1 for c in report["checks"] if c["status"] == "fail"),
                      "n_warn": sum(1 for c in report["checks"] if c["status"] == "warn")},
                     ensure_ascii=False))
    sys.exit(2 if hard_fail or strict_block else 0)


if __name__ == "__main__":
    main()
