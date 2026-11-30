#!/usr/bin/env python3
"""tpl_inspect.py -- inventory a template PPTX (or a built deck) with stdlib only.

Part of the template-fit-studio skill. Makes "模板是否被真实套用" verifiable:
the master/layout/placeholder inheritance chain is read out of the package and
written to template_map.json, so the mapping used later can be checked by anyone.

Report contents:
  * slide size (EMU + inches + aspect)
  * masters, layouts (name/type), and for every layout its placeholders
    (type, idx, name, geometry) -- the slots content can be written into
  * theme color scheme and fonts (per theme part)
  * for a built deck (--deck mode): which layout each slide references, whether
    that layout belongs to the template's set, slide/notes counts

Usage:
  python3 tpl_inspect.py --template template.pptx --report template_map.json
  python3 tpl_inspect.py --deck out.pptx [--template template.pptx] --report deck_map.json
"""
import argparse
import json
import re
import zipfile
import xml.etree.ElementTree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"a": A, "p": P, "r": R}
EMU_PER_IN = 914400


def read_rels(z, rels_path):
    if rels_path not in z.namelist():
        return {}
    root = ET.fromstring(z.read(rels_path))
    out = {}
    for rel in root:
        out[rel.get("Id")] = {"type": rel.get("Type", "").rsplit("/", 1)[-1],
                              "target": rel.get("Target", "")}
    return out


def placeholders_of(z, part):
    try:
        root = ET.fromstring(z.read(part))
    except (KeyError, ET.ParseError):
        return []
    phs = []
    for sp in root.iter(f"{{{P}}}sp"):
        ph = sp.find(f".//{{{P}}}ph")
        if ph is None:
            continue
        off = sp.find(f".//{{{A}}}off")
        ext = sp.find(f".//{{{A}}}ext")
        phs.append({"type": ph.get("type", "body"), "idx": ph.get("idx"),
                    "x": int(off.get("x")) if off is not None else None,
                    "y": int(off.get("y")) if off is not None else None,
                    "w": int(ext.get("cx")) if ext is not None else None,
                    "h": int(ext.get("cy")) if ext is not None else None})
    return phs


def theme_info(z, part):
    try:
        root = ET.fromstring(z.read(part))
    except (KeyError, ET.ParseError):
        return {}
    colors = {}
    scheme = root.find(".//a:clrScheme", NS)
    if scheme is not None:
        for child in scheme:
            name = child.tag.split("}")[-1]
            srgb = child.find(".//a:srgbClr", NS)
            sysc = child.find(".//a:sysClr", NS)
            if srgb is not None:
                colors[name] = srgb.get("val")
            elif sysc is not None and sysc.get("lastClr"):
                colors[name] = sysc.get("lastClr")
    fonts = {}
    for tag in ("majorFont", "minorFont"):
        fnt = root.find(f".//a:{tag}", NS)
        if fnt is not None:
            latin = fnt.find("a:latin", NS)
            ea = fnt.find("a:ea", NS)
            fonts[tag] = {"latin": latin.get("typeface") if latin is not None else None,
                          "ea": ea.get("typeface") if ea is not None else None}
    return {"part": part, "colors": colors, "fonts": fonts}


def inspect_package(path, template_path=None):
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        info = {"file": path, "parts": len(names)}
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        sz = pres.find("p:sldSz", NS)
        if sz is not None:
            cx, cy = int(sz.get("cx")), int(sz.get("cy"))
            info["slide_size"] = {"cx": cx, "cy": cy,
                                  "inches": [round(cx / EMU_PER_IN, 2), round(cy / EMU_PER_IN, 2)],
                                  "aspect": "16:9" if abs(cx / cy - 16 / 9) < 0.01 else
                                            "4:3" if abs(cx / cy - 4 / 3) < 0.01 else "other"}
        layouts = sorted(n for n in names if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n))
        info["masters"] = sorted(n for n in names
                                 if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n))
        info["layouts"] = []
        for lay in layouts:
            try:
                root = ET.fromstring(z.read(lay))
            except ET.ParseError:
                continue
            csld = root.find("p:cSld", NS)
            info["layouts"].append({"part": lay,
                                    "name": csld.get("name") if csld is not None else None,
                                    "type": root.get("type", "custom"),
                                    "placeholders": placeholders_of(z, lay)})
        info["themes"] = [theme_info(z, t) for t in sorted(
            n for n in names if re.fullmatch(r"ppt/theme/theme\d+\.xml", n))]
        slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda s: int(re.search(r"\d+", s).group()))
        info["slides"] = []
        for s in slides:
            rels = read_rels(z, s.replace("slides/", "slides/_rels/") + ".rels")
            layout_target = next((r["target"] for r in rels.values() if r["type"] == "slideLayout"),
                                 None)
            info["slides"].append({"part": s, "layout": layout_target,
                                   "has_notes": any(r["type"] == "notesSlide" for r in rels.values())})
        info["n_slides"] = len(slides)
        info["n_notes"] = sum(1 for n in names
                              if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", n))
        if template_path:
            with zipfile.ZipFile(template_path) as zt:
                tpl_layouts = {"../slideLayouts/" + n.rsplit("/", 1)[-1] for n in zt.namelist()
                               if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n)}
            for s in info["slides"]:
                s["layout_from_template"] = s["layout"] in tpl_layouts
            info["inheritance_verified"] = all(
                s.get("layout_from_template") for s in info["slides"]) and bool(info["slides"])
    return info


def main():
    ap = argparse.ArgumentParser(description="Inventory a template PPTX or a built deck.")
    ap.add_argument("--template", default=None)
    ap.add_argument("--deck", default=None)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    target = args.deck or args.template
    if not target:
        raise SystemExit("ERROR: give --template and/or --deck")
    info = inspect_package(target, template_path=args.template if args.deck else None)
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=2)
    summary = {"file": target, "size": info.get("slide_size", {}).get("aspect"),
               "masters": len(info["masters"]), "layouts": len(info["layouts"]),
               "slides": info["n_slides"]}
    if args.deck and args.template:
        summary["inheritance_verified"] = info.get("inheritance_verified")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
