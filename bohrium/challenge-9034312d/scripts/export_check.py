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
  * every requested artifact is newly rendered in a private temporary directory,
    is a nonempty regular file, and has the correct PDF/PNG magic
  * PNG IHDR dimensions match the SVG canvas at the requested DPI, and pHYs
    pixels/metre metadata matches the requested DPI on both axes

Integrity and tolerance rules:
  * Renderers never write final paths. All checks, including PDF font checks, finish
    before each verified temporary artifact is published with os.replace. A failed
    run leaves preexisting outputs untouched and reports no new artifact.
  * Expected PNG dimensions are round(SVG_CSS_px * dpi / 96). The per-axis tolerance
    is max(4 pixels, ceil(0.5% of expected)); this accommodates renderer page rounding
    without accepting a wrong canvas or resolution.
  * PNG DPI is read only from pHYs (unit=1), never inferred from pixels. Missing DPI
    fails. Both axes must be within max(0.02 DPI, 0.1% of requested) of the request;
    the absolute allowance covers integer pixels/metre rounding (e.g. 300 DPI).
  * With pdffonts available, SVG text requires at least one PDF font and every listed
    font must have emb=yes. Unembedded fonts are a hard failure for portable archival
    export. sub=yes/no is reported but subsetting is not required. If pdffonts is
    unavailable, font presence/embedding is explicitly warn/cannot-verify.

Exit codes: 0 ok (warnings allowed), 2 check failure, 3 export failure (no renderer /
renderer error or publication error). On failure the JSON report records what was
tried; preexisting files are never counted as products of the current run.
"""
import argparse
import json
import math
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib

from delivery_policy import cjk_font_warning, delivery_fields
from reproducibility import file_record, make_delivery_fingerprint, probe_renderer

SVG_NS = "{http://www.w3.org/2000/svg}"
MIN_STROKE_PX = 0.67  # 0.5 pt at 96 dpi
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_MIN_PIXEL_TOLERANCE = 4
PNG_REL_PIXEL_TOLERANCE = 0.005
DPI_MIN_TOLERANCE = 0.02
DPI_REL_TOLERANCE = 0.001


def run(cmd, timeout=180):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stderr or p.stdout or "")[-400:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)


def run_full(cmd, timeout=60):
    """Untruncated stdout for probes whose answer depends on the whole output."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout or "", (p.stderr or "")[-200:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def svg_length_px(value):
    """Convert an absolute SVG length to CSS pixels (96 px/in)."""
    if value is None:
        return None
    match = re.fullmatch(
        r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
        r"(px|pt|pc|mm|cm|in|q)?\s*", str(value), re.I)
    if not match:
        return None
    number = float(match.group(1))
    if not math.isfinite(number) or number <= 0:
        return None
    factors = {
        None: 1.0, "px": 1.0, "pt": 96.0 / 72.0, "pc": 16.0,
        "mm": 96.0 / 25.4, "cm": 96.0 / 2.54, "in": 96.0,
        "q": 96.0 / 101.6,
    }
    unit = match.group(2).lower() if match.group(2) else None
    return number * factors[unit]


def svg_canvas_px(root):
    """Return CSS-pixel canvas width/height, using viewBox only as a fallback."""
    width = svg_length_px(root.get("width"))
    height = svg_length_px(root.get("height"))
    if width is not None and height is not None:
        return width, height
    view_box = (root.get("viewBox") or "").replace(",", " ").split()
    if len(view_box) == 4:
        try:
            vb_width, vb_height = float(view_box[2]), float(view_box[3])
            if vb_width > 0 and vb_height > 0:
                return width if width is not None else vb_width, \
                    height if height is not None else vb_height
        except ValueError:
            pass
    return width, height


def check_svg(svg_path, font_req, target_width_mm, report):
    checks = report["checks"]
    try:
        tree = ET.parse(svg_path)
    except (ET.ParseError, OSError) as exc:
        checks.append({"name": "svg_wellformed", "status": "fail", "detail": str(exc)})
        return None
    root = tree.getroot()
    checks.append({"name": "svg_wellformed", "status": "pass"})

    texts = list(root.iter(SVG_NS + "text")) or list(root.iter("text"))
    checks.append({"name": "editable_text", "status": "pass" if texts else "fail",
                   "detail": f"{len(texts)} real <text> element(s)"})
    font_warning = cjk_font_warning("".join(root.itertext()))
    if font_warning:
        checks.append({"name": "cjk_font_missing", "status": "warn",
                       "detail": font_warning})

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
        rc, out, err = run_full(["fc-list", ":", "family"])
        if rc != 0:
            checks.append({"name": "font_available", "status": "warn",
                           "detail": f"cannot verify: fc-list failed (rc={rc}): "
                                     f"{err.strip() or 'no error output'}"})
        else:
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
    w_px, _ = svg_canvas_px(root)
    if w_px is not None:
        width_mm = w_px / 96.0 * 25.4
        detail = f"{w_px:.0f}px = {width_mm:.1f} mm"
        status = "pass"
        if target_width_mm and abs(width_mm - float(target_width_mm)) > 3:
            status = "warn"
            detail += f" (target {target_width_mm} mm)"
        checks.append({"name": "canvas_width", "status": status, "detail": detail})
    else:
        checks.append({"name": "canvas_width", "status": "warn",
                       "detail": f"unparsed width '{w_attr}' and no usable viewBox"})
    return root


def fresh_regular_file(path):
    """Accept only a nonempty regular file, never a symlink/hardlink to old output."""
    try:
        info = os.lstat(path)
        return stat.S_ISREG(info.st_mode) and info.st_size > 0 and info.st_nlink == 1
    except OSError:
        return False


def read_png_metadata(path):
    """Read IHDR and pHYs directly from PNG chunks and validate every chunk CRC."""
    width = height = None
    dpi_x = dpi_y = None
    pHYs = None
    saw_ihdr = saw_iend = False
    file_size = os.path.getsize(path)
    with open(path, "rb") as fh:
        if fh.read(8) != PNG_SIGNATURE:
            raise ValueError("bad PNG signature")
        index = 0
        while True:
            header = fh.read(8)
            if len(header) != 8:
                raise ValueError("truncated PNG chunk header (missing IEND)")
            length, chunk_type = struct.unpack(">I4s", header)
            if length > file_size:
                raise ValueError(f"impossible {chunk_type!r} chunk length {length}")
            data = fh.read(length)
            crc_raw = fh.read(4)
            if len(data) != length or len(crc_raw) != 4:
                raise ValueError(f"truncated {chunk_type!r} chunk")
            expected_crc = struct.unpack(">I", crc_raw)[0]
            actual_crc = zlib.crc32(data, zlib.crc32(chunk_type)) & 0xffffffff
            if actual_crc != expected_crc:
                raise ValueError(f"CRC mismatch in {chunk_type!r} chunk")
            if index == 0 and chunk_type != b"IHDR":
                raise ValueError("first PNG chunk is not IHDR")
            if chunk_type == b"IHDR":
                if index != 0 or length != 13 or saw_ihdr:
                    raise ValueError("invalid IHDR chunk")
                width, height = struct.unpack(">II", data[:8])
                if width == 0 or height == 0:
                    raise ValueError("zero PNG canvas dimension")
                saw_ihdr = True
            elif chunk_type == b"pHYs":
                if length != 9 or pHYs is not None:
                    raise ValueError("invalid or duplicate pHYs chunk")
                x_ppm, y_ppm, unit = struct.unpack(">IIB", data)
                pHYs = {"x_ppm": x_ppm, "y_ppm": y_ppm, "unit": unit}
                if unit == 1:
                    dpi_x, dpi_y = x_ppm * 0.0254, y_ppm * 0.0254
            elif chunk_type == b"IEND":
                if length != 0:
                    raise ValueError("nonempty IEND chunk")
                saw_iend = True
                break
            index += 1
    if not saw_ihdr or not saw_iend:
        raise ValueError("PNG lacks required IHDR/IEND chunks")
    return {"width": width, "height": height, "dpi_x": dpi_x, "dpi_y": dpi_y,
            "pHYs": pHYs}


def validate_pdf_fonts(path, svg_has_text, report):
    """Apply the documented hard embedding rule when pdffonts is available."""
    tool = shutil.which("pdffonts")
    font_report = {"tool_available": bool(tool), "fonts": []}
    report["export"]["pdf_fonts"] = font_report
    if not tool:
        font_report["verification"] = "cannot_verify"
        report["checks"].append({
            "name": "pdf_fonts", "status": "warn",
            "detail": "cannot verify PDF font presence/embedding: pdffonts unavailable"})
        return
    rc, out, err = run_full([tool, path])
    if rc != 0:
        report["checks"].append({
            "name": "pdf_fonts", "status": "fail",
            "detail": f"pdffonts failed (rc={rc}): {err.strip() or 'no error output'}"})
        return
    lines = out.splitlines()
    separator = next((i for i, line in enumerate(lines) if line.startswith("---")), None)
    data_lines = lines[separator + 1:] if separator is not None else []
    fonts = []
    malformed = []
    for line in data_lines:
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) < 8:
            malformed.append(line.strip())
            continue
        fonts.append({"name": fields[0], "embedded": fields[-5].lower(),
                      "subset": fields[-4].lower(), "unicode": fields[-3].lower()})
    font_report["fonts"] = fonts
    if malformed:
        font_report["unparsed_lines"] = malformed
    if separator is None or malformed:
        report["checks"].append({
            "name": "pdf_fonts", "status": "fail",
            "detail": "cannot parse pdffonts output; font integrity is unverified"})
        return
    if not fonts and svg_has_text:
        report["checks"].append({
            "name": "pdf_fonts", "status": "fail",
            "detail": "SVG contains text but pdffonts lists no PDF fonts"})
    else:
        report["checks"].append({
            "name": "pdf_fonts", "status": "pass",
            "detail": f"{len(fonts)} font(s); SVG text present={svg_has_text}"})
    if fonts:
        unembedded = [f["name"] for f in fonts if f["embedded"] != "yes"]
        report["checks"].append({
            "name": "pdf_font_embedding", "status": "fail" if unembedded else "pass",
            "detail": ("unembedded fonts (hard failure): " + ", ".join(unembedded)
                       if unembedded else
                       "all fonts embedded (emb=yes); subset status: " + ", ".join(
                           f"{f['name']}:sub={f['subset']}" for f in fonts))})


def validate_artifacts(candidate_paths, formats, dpi, expected_px, svg_has_text, report):
    """Validate only this run's temporary files; no final path is inspected here."""
    for fmt in sorted(formats):
        path = candidate_paths[fmt]
        produced = fresh_regular_file(path)
        size = os.lstat(path).st_size if produced else 0
        report["checks"].append({
            "name": f"{fmt}_produced_this_run", "status": "pass" if produced else "fail",
            "detail": (f"new private-temporary regular file, {size} bytes"
                       if produced else "missing, empty, symlink/hardlink, or not regular")})
        if not produced:
            continue
        try:
            with open(path, "rb") as fh:
                prefix = fh.read(8)
        except OSError as exc:
            report["checks"].append({"name": f"{fmt}_magic", "status": "fail",
                                     "detail": str(exc)})
            continue
        magic_ok = prefix.startswith(b"%PDF") if fmt == "pdf" else prefix == PNG_SIGNATURE
        report["checks"].append({
            "name": f"{fmt}_magic", "status": "pass" if magic_ok else "fail",
            "detail": "expected %PDF" if fmt == "pdf" else "expected 8-byte PNG signature"})

    if "pdf" in formats and fresh_regular_file(candidate_paths["pdf"]):
        with open(candidate_paths["pdf"], "rb") as fh:
            if fh.read(8).startswith(b"%PDF"):
                validate_pdf_fonts(candidate_paths["pdf"], svg_has_text, report)

    if "png" in formats and fresh_regular_file(candidate_paths["png"]):
        try:
            metadata = read_png_metadata(candidate_paths["png"])
            report["export"]["png_metadata"] = metadata
        except (OSError, ValueError, struct.error) as exc:
            report["checks"].append({"name": "png_metadata", "status": "fail",
                                     "detail": f"cannot read IHDR/pHYs: {exc}"})
            return
        report["checks"].append({"name": "png_metadata", "status": "pass",
                                 "detail": "IHDR dimensions and chunk CRCs read from PNG"})
        if expected_px[0] is None or expected_px[1] is None:
            report["checks"].append({
                "name": "png_dimensions", "status": "fail",
                "detail": "cannot derive expected canvas: SVG width/height/viewBox unusable"})
        else:
            expected_w = max(1, round(expected_px[0] * dpi / 96.0))
            expected_h = max(1, round(expected_px[1] * dpi / 96.0))
            tol_w = max(PNG_MIN_PIXEL_TOLERANCE,
                        math.ceil(expected_w * PNG_REL_PIXEL_TOLERANCE))
            tol_h = max(PNG_MIN_PIXEL_TOLERANCE,
                        math.ceil(expected_h * PNG_REL_PIXEL_TOLERANCE))
            delta_w = abs(metadata["width"] - expected_w)
            delta_h = abs(metadata["height"] - expected_h)
            ok = delta_w <= tol_w and delta_h <= tol_h
            report["checks"].append({
                "name": "png_dimensions", "status": "pass" if ok else "fail",
                "detail": (f"actual={metadata['width']}x{metadata['height']} px; "
                           f"expected={expected_w}x{expected_h} px from SVG at {dpi} DPI; "
                           f"per-axis tolerance=({tol_w},{tol_h}) px "
                           "[max(4 px, ceil(0.5% expected))]")})
        dpi_x, dpi_y = metadata["dpi_x"], metadata["dpi_y"]
        if dpi_x is None or dpi_y is None:
            report["checks"].append({
                "name": "png_dpi", "status": "fail",
                "detail": "missing pHYs pixels/metre DPI metadata (unit=1 required)"})
        else:
            tolerance = max(DPI_MIN_TOLERANCE, dpi * DPI_REL_TOLERANCE)
            ok = abs(dpi_x - dpi) <= tolerance and abs(dpi_y - dpi) <= tolerance
            report["checks"].append({
                "name": "png_dpi", "status": "pass" if ok else "fail",
                "detail": (f"pHYs actual=({dpi_x:.4f},{dpi_y:.4f}) DPI; requested={dpi}; "
                           f"tolerance=+/-{tolerance:.4f} DPI; values below request "
                           "beyond tolerance fail")})


def render_candidates(svg_path, workdir, formats, dpi, tried):
    """Try renderers, with each attempt isolated from all other attempts."""
    want_pdf, want_png = "pdf" in formats, "png" in formats
    attempt_number = 0

    def new_candidate(name):
        nonlocal attempt_number
        attempt_number += 1
        path = os.path.join(workdir, f"attempt-{attempt_number:02d}-{name}")
        os.mkdir(path)
        return path, os.path.join(path, "figure.pdf"), os.path.join(path, "figure.png")

    def output_facts(paths):
        result = []
        for path in paths:
            try:
                info = os.lstat(path)
                result.append({"file": os.path.basename(path), "bytes": info.st_size,
                               "regular": stat.S_ISREG(info.st_mode),
                               "links": info.st_nlink})
            except OSError:
                result.append({"file": os.path.basename(path), "bytes": None})
        return result

    def attempt(name, cmd, outputs):
        rc, err = run(cmd)
        tried.append({"renderer": name, "rc": rc, "note": err.strip()[:200],
                      "outputs": output_facts(outputs)})
        return rc == 0 and all(fresh_regular_file(path) for path in outputs)

    def pdf_to_png(pdf, png):
        if not fresh_regular_file(pdf):
            return False
        prefix = os.path.splitext(png)[0]
        for tool in ("pdftoppm", "pdftocairo"):
            if shutil.which(tool):
                if attempt(tool, [tool, "-png", "-r", str(dpi), "-singlefile", pdf, prefix],
                           [png]):
                    return True
        return False

    def complete(pdf_ok, png_ok, pdf, png):
        if want_png and not png_ok and pdf_ok:
            png_ok = pdf_to_png(pdf, png)
        return ((not want_pdf or (pdf_ok and fresh_regular_file(pdf))) and
                (not want_png or (png_ok and fresh_regular_file(png))))

    if shutil.which("rsvg-convert"):
        candidate, pdf, png = new_candidate("rsvg-convert")
        pdf_ok = not want_pdf or attempt(
            "rsvg-convert", ["rsvg-convert", "-f", "pdf", "-o", pdf, svg_path], [pdf])
        png_ok = not want_png or attempt(
            "rsvg-convert", ["rsvg-convert", "-f", "png", "-d", str(dpi),
                             "-o", png, svg_path], [png])
        if complete(pdf_ok, png_ok, pdf, png):
            return candidate, "rsvg-convert"

    if shutil.which("inkscape"):
        candidate, pdf, png = new_candidate("inkscape")
        pdf_ok = not want_pdf or attempt(
            "inkscape", ["inkscape", svg_path, "--export-type=pdf",
                         "--export-filename=" + pdf], [pdf])
        png_ok = not want_png or attempt(
            "inkscape", ["inkscape", svg_path, "--export-type=png",
                         f"--export-dpi={dpi}", "--export-filename=" + png], [png])
        if complete(pdf_ok, png_ok, pdf, png):
            return candidate, "inkscape"

    try:
        import cairosvg  # type: ignore
    except ImportError:
        cairosvg = None
    if cairosvg is not None:
        candidate, pdf, png = new_candidate("cairosvg")
        pdf_ok = not want_pdf
        png_ok = not want_png
        if want_pdf:
            try:
                cairosvg.svg2pdf(url=svg_path, write_to=pdf)
                rc, note = 0, "python module"
            except Exception as exc:  # renderer present but failed
                rc, note = 1, str(exc)[:200]
            tried.append({"renderer": "cairosvg:pdf", "rc": rc, "note": note,
                          "outputs": output_facts([pdf])})
            pdf_ok = rc == 0 and fresh_regular_file(pdf)
        if want_png:
            try:
                cairosvg.svg2png(url=svg_path, write_to=png, dpi=dpi)
                rc, note = 0, "python module"
            except Exception as exc:
                rc, note = 1, str(exc)[:200]
            tried.append({"renderer": "cairosvg:png", "rc": rc, "note": note,
                          "outputs": output_facts([png])})
            png_ok = rc == 0 and fresh_regular_file(png)
        if complete(pdf_ok, png_ok, pdf, png):
            return candidate, "cairosvg"

    for soffice in ("soffice", "libreoffice"):
        if not shutil.which(soffice):
            continue
        candidate, pdf, png = new_candidate("libreoffice")
        # LibreOffice names output after the input basename, not our target name.
        lo_pdf = os.path.join(
            candidate, os.path.splitext(os.path.basename(svg_path))[0] + ".pdf")
        pdf_ok = attempt(soffice, [soffice, "--headless", "--convert-to", "pdf",
                                   "--outdir", candidate, svg_path], [lo_pdf])
        if pdf_ok and lo_pdf != pdf:
            os.replace(lo_pdf, pdf)  # still wholly inside the temporary attempt
        pdf_ok = pdf_ok and fresh_regular_file(pdf)
        png_ok = not want_png
        if complete(pdf_ok, png_ok, pdf, png):
            return candidate, "libreoffice"
        break
    return None, None


def publish_artifacts(candidate_paths, final_paths, workdir, formats):
    """Atomically replace only after validation; roll back a partial publish on error."""
    backups = {}
    for fmt in sorted(formats):
        if os.path.exists(final_paths[fmt]):
            backup = os.path.join(workdir, f"preexisting-{fmt}")
            shutil.copy2(final_paths[fmt], backup)
            backups[fmt] = backup
    published = []
    try:
        for fmt in sorted(formats):
            os.replace(candidate_paths[fmt], final_paths[fmt])
            published.append(fmt)
    except Exception:
        rollback_errors = []
        for fmt in reversed(published):
            try:
                if fmt in backups:
                    os.replace(backups[fmt], final_paths[fmt])
                else:
                    os.unlink(final_paths[fmt])
            except OSError as exc:
                rollback_errors.append(f"{fmt}: {exc}")
        if rollback_errors:
            raise OSError("publication failed; rollback also failed: " +
                          "; ".join(rollback_errors))
        raise


def export(svg_path, stem, formats, dpi, report, root=None):
    """Render privately, validate everything, then atomically publish final paths."""
    final_paths = {fmt: stem + "." + fmt for fmt in ("pdf", "png") if fmt in formats}
    report["export"] = {
        "renderer": None,
        "renderer_info": {"name": "unavailable", "version": "unavailable"},
        "renderer_version": "unavailable",
        "tried": [], "artifacts": {fmt: None for fmt in final_paths},
        "fresh_private_temporary_directory": True, "published": False,
        "publication": "os.replace only after all requested artifacts pass validation",
    }
    if root is None:
        try:
            root = ET.parse(svg_path).getroot()
        except (ET.ParseError, OSError) as exc:
            report["export"]["error"] = f"cannot read SVG for canvas checks: {exc}"
            return False
    expected_px = svg_canvas_px(root)
    svg_has_text = bool(list(root.iter(SVG_NS + "text")) or list(root.iter("text")))
    outdir = os.path.dirname(os.path.abspath(stem)) or "."
    try:
        os.makedirs(outdir, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".export-check-", dir=outdir) as workdir:
            candidate, renderer = render_candidates(
                svg_path, workdir, formats, dpi, report["export"]["tried"])
            report["export"]["renderer"] = renderer
            if renderer:
                info = probe_renderer(renderer)
                report["export"]["renderer_info"] = info
                report["export"]["renderer_version"] = info["version"]
            if candidate is None:
                report["export"]["error"] = (
                    "no renderer produced every requested artifact as a nonempty "
                    "fresh regular file; preexisting outputs were not inspected")
                return False
            candidate_paths = {fmt: os.path.join(candidate, "figure." + fmt)
                               for fmt in final_paths}
            validate_artifacts(candidate_paths, formats, dpi, expected_px,
                               svg_has_text, report)
            if any(check["status"] == "fail" for check in report["checks"]):
                report["export"]["error"] = (
                    "artifact validation failed; no final output was published")
                return False
            internal_finals = {fmt: os.path.abspath(path)
                               for fmt, path in final_paths.items()}
            publish_artifacts(candidate_paths, internal_finals, workdir, formats)
            report["export"]["artifacts"] = final_paths
            report["export"]["published"] = True
            return True
    except Exception as exc:
        report["export"]["error"] = f"export/publication failed: {exc}"
        report["export"]["artifacts"] = {fmt: None for fmt in final_paths}
        report["export"]["published"] = False
        return False


def read_ledger_constraints(path):
    """Extract export constraints from ledger constraints[] so the agent need not
    remember to transcribe e.g. '单栏 85 mm, PDF+PNG 300 dpi' into CLI flags."""
    if not path:
        return {}
    with open(path, encoding="utf-8") as fh:
        ledger = json.load(fh)
    out = {"ledger": path, "constraints_used": []}
    for c in ledger.get("constraints", []) or []:
        if c.get("kind") != "export":
            continue
        detail = str(c.get("detail", ""))
        used = {"id": c.get("id"), "detail": detail}
        mm = re.search(r"(\d+(?:\.\d+)?)\s*mm\b", detail, re.I)
        if mm:
            out["target_width_mm"] = float(mm.group(1))
            used["target_width_mm"] = out["target_width_mm"]
        dpi = re.search(r"(\d{2,4})\s*dpi\b", detail, re.I)
        if dpi:
            out["dpi"] = int(dpi.group(1))
            used["dpi"] = out["dpi"]
        formats = []
        if re.search(r"\bpdf\b", detail, re.I):
            formats.append("pdf")
        if re.search(r"\bpng\b", detail, re.I):
            formats.append("png")
        if formats:
            out["formats"] = ",".join(formats)
            used["formats"] = out["formats"]
        out["constraints_used"].append(used)
    return out


def main():
    ap = argparse.ArgumentParser(description="Compliance check + real export of an SVG figure.")
    ap.add_argument("--svg", required=True)
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--formats", default=None)
    ap.add_argument("--dpi", type=int, default=None)
    ap.add_argument("--font", default=None, help="requested font to verify via fc-list")
    ap.add_argument("--ledger", default=None,
                    help="ledger JSON; kind=export constraints supply width/dpi/formats "
                         "unless explicitly overridden on the CLI")
    ap.add_argument("--target-width-mm", type=float, default=None,
                    help="journal column width the canvas should match, e.g. 85 or 178")
    ap.add_argument("--report", required=True)
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 when delivery-blocking layout warnings exist; "
                         "hard export integrity failures are unchanged")
    args = ap.parse_args()

    constraints = read_ledger_constraints(args.ledger)
    applied = {}
    if args.target_width_mm is None and "target_width_mm" in constraints:
        args.target_width_mm = constraints["target_width_mm"]
        applied["target_width_mm"] = args.target_width_mm
    if args.dpi is None:
        args.dpi = constraints.get("dpi", 300)
        if "dpi" in constraints:
            applied["dpi"] = args.dpi
    if args.formats is None:
        args.formats = constraints.get("formats", "pdf,png")
        if "formats" in constraints:
            applied["formats"] = args.formats

    formats = {f.strip().lower() for f in args.formats.split(",") if f.strip()}
    report = {"svg": args.svg, "checks": [], "export": {}}
    if constraints:
        report["constraints"] = constraints
        report["constraints"]["applied_from_ledger"] = applied
        report["checks"].append({
            "name": "ledger_constraints", "status": "pass",
            "detail": f"export constraints parsed from ledger; auto-applied: {applied}; "
                      f"effective target_width_mm={args.target_width_mm}, dpi={args.dpi}, "
                      f"formats={sorted(formats)}"})
    root = check_svg(args.svg, args.font, args.target_width_mm, report)
    svg_hard_fail = root is None or any(c["status"] == "fail" for c in report["checks"])

    export_ok = False
    if not svg_hard_fail:
        export_ok = export(args.svg, args.out_prefix, formats, args.dpi, report, root)

    report["delivery_fingerprint"] = None
    if export_ok:
        export_parameters = {
            "formats": sorted(formats), "dpi": args.dpi,
            "font": args.font, "target_width_mm": args.target_width_mm,
            "strict_layout": bool(args.strict_layout),
            "ledger_sha256": (file_record(args.ledger, "ledger")["sha256"]
                              if args.ledger else None),
            "constraints_applied": applied,
        }
        report["delivery_fingerprint"] = make_delivery_fingerprint(
            args.svg, report["export"]["renderer_info"], export_parameters,
            report["export"]["artifacts"])
        report["export"]["delivery_fingerprint"] = \
            report["delivery_fingerprint"]["fingerprint"]

    hard_fail = any(c["status"] == "fail" for c in report["checks"])
    report.update(delivery_fields(report["checks"]))
    report["status"] = ("failed_checks" if hard_fail else
                        "export_failed" if not export_ok else
                        "ok_with_warnings" if any(c["status"] == "warn" for c in report["checks"])
                        else "ok")
    layout_blocked = args.strict_layout and bool(report["delivery_errors"])
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"status": "layout_blocked" if layout_blocked and not hard_fail
                      else report["status"],
                      "layout_status": report["layout_status"],
                      "n_delivery_errors": len(report["delivery_errors"]),
                      "renderer": report["export"].get("renderer"),
                      "renderer_version": report["export"].get("renderer_version"),
                      "delivery_fingerprint": (report["delivery_fingerprint"] or {}).get("fingerprint"),
                      "report": args.report}, ensure_ascii=False))
    sys.exit(2 if hard_fail or layout_blocked else (0 if export_ok else 3))


if __name__ == "__main__":
    main()
