#!/usr/bin/env python3
"""export_check.py -- compliance check and real export of an editable SVG figure.

Part of the sci-schematic-studio skill. Pure stdlib for checks; export uses whatever
renderer the runtime actually provides, probed in this order:
  rsvg-convert -> inkscape -> python cairosvg -> LibreOffice (office-renderer)
PDF -> PNG preview uses pdftoppm / pdftocairo (pdf-render-tool) when present.

Checks (see references/export-compliance.md):
  * SVG well-formed XML; real <text> elements present (text not outlined)
  * font-family declarations; requested font availability via fc-list (font-discovery)
  * stroke widths >= 0.5 pt equivalent (0.67 px) -- journal minimum line weight
  * canvas size vs target width (if --target-width-mm given; 96 px/in assumed)
  * export actually succeeds for every requested format

Exit codes: 0 ok (warnings allowed), 2 check failure, 3 export failure (no renderer /
renderer error). On failure the JSON report still records exactly what was tried;
never fabricate an export artifact.
"""
import argparse
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

SVG_NS = "{http://www.w3.org/2000/svg}"
MIN_STROKE_PX = 0.67  # 0.5 pt at 96 dpi


def run(cmd, timeout=180):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stderr or p.stdout or "")[-400:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)


def check_svg(svg_path, font_req, target_width_mm, report):
    checks = report["checks"]
    try:
        tree = ET.parse(svg_path)
    except ET.ParseError as exc:
        checks.append({"name": "svg_wellformed", "status": "fail", "detail": str(exc)})
        return None
    root = tree.getroot()
    checks.append({"name": "svg_wellformed", "status": "pass"})

    texts = list(root.iter(SVG_NS + "text")) or list(root.iter("text"))
    checks.append({"name": "editable_text", "status": "pass" if texts else "fail",
                   "detail": f"{len(texts)} real <text> element(s)"})

    families = set()
    for el in root.iter():
        ff = el.get("font-family")
        if ff:
            families.update(f.strip().strip("'\"") for f in ff.split(","))
    root_ff = root.get("font-family")
    if root_ff:
        families.update(f.strip().strip("'\"") for f in root_ff.split(","))
    checks.append({"name": "font_declared", "status": "pass" if families else "warn",
                   "detail": ", ".join(sorted(families)) or "no font-family declaration"})

    if font_req and shutil.which("fc-list"):
        rc, out = run(["fc-list", ":", "family"])
        installed = out.lower()
        ok = font_req.lower() in installed
        checks.append({"name": "font_available", "status": "pass" if ok else "warn",
                       "detail": f"'{font_req}' {'found' if ok else 'NOT found'} by fc-list; "
                                 f"renderer will substitute if missing"})

    thin = []
    for el in root.iter():
        sw = el.get("stroke-width")
        if sw:
            try:
                if float(sw) < MIN_STROKE_PX:
                    thin.append(f"{el.tag.replace(SVG_NS, '')} sw={sw}")
            except ValueError:
                pass
    checks.append({"name": "min_stroke_width",
                   "status": "pass" if not thin else "warn",
                   "detail": "all >= 0.5 pt" if not thin else "; ".join(thin[:6])})

    w_attr = root.get("width", "")
    try:
        w_px = float(str(w_attr).replace("px", ""))
        width_mm = w_px / 96.0 * 25.4
        detail = f"{w_px:.0f}px = {width_mm:.1f} mm"
        status = "pass"
        if target_width_mm and abs(width_mm - float(target_width_mm)) > 3:
            status = "warn"
            detail += f" (target {target_width_mm} mm)"
        checks.append({"name": "canvas_width", "status": status, "detail": detail})
    except ValueError:
        checks.append({"name": "canvas_width", "status": "warn",
                       "detail": f"unparsed width '{w_attr}'"})
    return root


def export(svg_path, stem, formats, dpi, report):
    """Try real renderers in order; record every attempt honestly."""
    tried = []
    renderer = None

    def attempt(name, cmd, out_paths):
        rc, err = run(cmd)
        tried.append({"renderer": name, "rc": rc, "note": err.strip()[:200]})
        return rc == 0 and all(shutil.os.path.exists(p) for p in out_paths)

    want_pdf, want_png = "pdf" in formats, "png" in formats
    pdf, png = stem + ".pdf", stem + ".png"

    if shutil.which("rsvg-convert"):
        renderer = "rsvg-convert"
        if want_pdf and not attempt(renderer, ["rsvg-convert", "-f", "pdf", "-o", pdf, svg_path], [pdf]):
            renderer = None
        if want_png and not attempt(renderer, ["rsvg-convert", "-f", "png", "-d", str(dpi),
                                               "-o", png, svg_path], [png]):
            renderer = None
    if renderer is None and shutil.which("inkscape"):
        renderer = "inkscape"
        if want_pdf and not attempt(renderer, ["inkscape", svg_path, "--export-type=pdf",
                                               "--export-filename=" + pdf], [pdf]):
            renderer = None
        if want_png and not attempt(renderer, ["inkscape", svg_path, "--export-type=png",
                                               f"--export-dpi={dpi}",
                                               "--export-filename=" + png], [png]):
            renderer = None
    if renderer is None:
        try:
            import cairosvg  # type: ignore
            renderer = "cairosvg"
            if want_pdf:
                cairosvg.svg2pdf(url=svg_path, write_to=pdf)
            if want_png:
                cairosvg.svg2png(url=svg_path, write_to=png, dpi=dpi)
            tried.append({"renderer": "cairosvg", "rc": 0, "note": "python module"})
        except ImportError:
            renderer = None
        except Exception as exc:  # renderer present but failed
            tried.append({"renderer": "cairosvg", "rc": 1, "note": str(exc)[:200]})
            renderer = None
    if renderer is None:
        for soffice in ("soffice", "libreoffice"):
            if shutil.which(soffice):
                renderer = "libreoffice"
                outdir = shutil.os.path.dirname(shutil.os.path.abspath(stem)) or "."
                # LibreOffice names the output after the INPUT basename, not the target stem
                lo_pdf = shutil.os.path.join(
                    outdir, shutil.os.path.splitext(shutil.os.path.basename(svg_path))[0] + ".pdf")
                if want_pdf:
                    ok = attempt(renderer, [soffice, "--headless", "--convert-to",
                                            "pdf", "--outdir", outdir, svg_path], [lo_pdf])
                    if ok and lo_pdf != pdf:
                        shutil.os.replace(lo_pdf, pdf)
                    if not (ok and shutil.os.path.exists(pdf)):
                        renderer = None
                break
    # PDF -> PNG preview chain via pdf-render-tool
    if want_png and not shutil.os.path.exists(png) and shutil.os.path.exists(pdf):
        for tool in ("pdftoppm", "pdftocairo"):
            if shutil.which(tool):
                ok = attempt(tool, [tool, "-png", "-r", str(dpi), "-singlefile", pdf, stem],
                             [png])
                if ok:
                    renderer = renderer or tool
                break

    report["export"] = {"renderer": renderer, "tried": tried, "artifacts": {}}
    ok = True
    for fmt, path in (("pdf", pdf), ("png", png)):
        if fmt in formats:
            exists = shutil.os.path.exists(path)
            report["export"]["artifacts"][fmt] = path if exists else None
            ok = ok and exists
    return ok


def main():
    ap = argparse.ArgumentParser(description="Compliance check + real export of an SVG figure.")
    ap.add_argument("--svg", required=True)
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--formats", default="pdf,png")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--font", default=None, help="requested font to verify via fc-list")
    ap.add_argument("--target-width-mm", type=float, default=None,
                    help="journal column width the canvas should match, e.g. 85 or 178")
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    formats = {f.strip().lower() for f in args.formats.split(",") if f.strip()}
    report = {"svg": args.svg, "checks": [], "export": {}}
    root = check_svg(args.svg, args.font, args.target_width_mm, report)
    hard_fail = root is None or any(c["status"] == "fail" for c in report["checks"])

    export_ok = False
    if not hard_fail:
        export_ok = export(args.svg, args.out_prefix, formats, args.dpi, report)

    report["status"] = ("failed_checks" if hard_fail else
                        "export_failed" if not export_ok else
                        "ok_with_warnings" if any(c["status"] == "warn" for c in report["checks"])
                        else "ok")
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"status": report["status"],
                      "renderer": report["export"].get("renderer"),
                      "report": args.report}, ensure_ascii=False))
    sys.exit(2 if hard_fail else (0 if export_ok else 3))


if __name__ == "__main__":
    main()
