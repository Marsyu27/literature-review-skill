#!/usr/bin/env python3
"""deck_check.py -- structural check + fresh, complete rendered PPTX previews.

Part of the paper-to-deck-studio skill. Pure stdlib for package checks;
rendering uses LibreOffice and Poppler (pdftoppm/pdftocairo plus pdfinfo),
probed at run time.

Steps:
  1. package check: PPTX is a valid zip with presentation.xml, slide count and
     notes count match the ledger, every slide part parses as XML
  2. font check: requested fonts visible to fc-list (font-discovery) -- recorded
  3. render into a fresh temporary directory, validate the PDF and every PNG,
     and require PPTX slide/PDF page/PNG preview counts to be identical
  4. only after complete validation, atomically replace the final PDF/previews
     and remove stale numbered previews; report counts, artifacts and commands

All pages are always rendered. --max-previews is retained for CLI compatibility
but is intentionally not used to truncate the required complete page set.

Exit 0 ok (warnings allowed), 2 structural failure, 3 render failure.
On render failure old artifacts are never reported as belonging to this run.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET

from delivery_policy import cjk_font_issue, pptx_layout_issues, split_issues
from reproducibility import combined_fingerprint, renderer_inventory, sha256_file, tool_identity

DECK_CHECK_VERSION = "2.0.0"

PDF_MAGIC = b"%PDF-"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def run(cmd, timeout=300):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stderr or p.stdout or "")[-300:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)


def run_full(cmd, timeout=60):
    """Untruncated stdout for probes that need the whole output (fc-list/pdfinfo)."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout or "", (p.stderr or "")[-200:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def valid_signature_file(path, magic):
    """Return (ok, detail, size); existence by itself is never sufficient."""
    try:
        size = os.path.getsize(path)
        if not os.path.isfile(path) or size <= 0:
            return False, "missing, non-file, or empty", size
        with open(path, "rb") as fh:
            actual = fh.read(len(magic))
        if actual != magic:
            return False, f"bad signature {actual!r}", size
        return True, "", size
    except OSError as exc:
        return False, str(exc), 0


def pdf_has_eof(path):
    """Reject the common truncated-PDF case before invoking page/render tools."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            fh.seek(max(0, size - 4096))
            return b"%%EOF" in fh.read()
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser(description="Check PPTX structure and render real previews.")
    ap.add_argument("--pptx", required=True)
    ap.add_argument("--ledger", default=None, help="ledger JSON for slide/notes count check")
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--fingerprint", default=None,
                    help="build fingerprint JSON (default: <pptx>.fingerprint.json)")
    ap.add_argument("--max-previews", type=int, default=None,
                    help="deprecated compatibility option; all pages are always rendered")
    ap.add_argument("--strict-layout", action="store_true",
                    help="exit 2 for delivery-blocking layout warnings")
    args = ap.parse_args()

    tools = renderer_inventory()
    soffice = tools["libreoffice"]["path"]
    renderer = tools["pdftoppm"]["path"] or tools["pdftocairo"]["path"]
    pdfinfo = tools["pdfinfo"]["path"]
    try:
        pptx_sha256 = sha256_file(args.pptx)
    except OSError:
        pptx_sha256 = None
    fingerprint_path = args.fingerprint or args.pptx + ".fingerprint.json"
    check_parameters = {
        "checker_version": DECK_CHECK_VERSION, "strict_layout": bool(args.strict_layout),
        "max_previews_parameter": args.max_previews,
        "complete_page_set_required": True, "render_dpi": 110,
        "ledger_count_check": bool(args.ledger),
        "ledger_raw_sha256": (sha256_file(args.ledger)
                              if args.ledger and os.path.isfile(args.ledger) else None),
        "png_renderer": (tools["pdftoppm"]["name"] if tools["pdftoppm"]["available"]
                         else tools["pdftocairo"]["name"]),
    }
    report = {"pptx": args.pptx, "checks": [], "delivery_errors": [],
              "layout_status": "pass",
              "reproducibility": {
                  "pptx_sha256": pptx_sha256,
                  "build_fingerprint_file": fingerprint_path,
                  "build_fingerprint": None, "build_fingerprint_pptx_match": None,
                  "check_parameters": check_parameters,
              },
              "render": {
        "tried": [], "errors": [], "published": False,
        "counts": {"pptx_slides": 0, "pdf_pages": 0, "preview_pngs": 0},
        "pdf": None, "previews": [], "artifacts": [],
        "removed_stale_previews": [],
        "tools": tools,
        "libreoffice_version": tools["libreoffice"].get("version"),
        "renderer_version": (tools["pdftoppm"].get("version")
                             if tools["pdftoppm"]["available"]
                             else tools["pdftocairo"].get("version")),
    }}
    if args.max_previews is not None:
        report["render"]["max_previews_ignored"] = args.max_previews

    def add(name, status, detail=""):
        report["checks"].append({"name": name, "status": status, "detail": detail})

    def attach_delivery_fingerprint():
        artifacts = []
        if report["render"]["published"]:
            for item in report["render"]["artifacts"]:
                try:
                    artifacts.append({"kind": item["kind"], "sha256": sha256_file(item["path"]),
                                      "size_bytes": item["bytes"]})
                except OSError as exc:
                    artifacts.append({"kind": item["kind"], "sha256": None,
                                      "error": str(exc)})
        payload = {
            "pptx_sha256": pptx_sha256,
            "build_fingerprint": report["reproducibility"]["build_fingerprint"],
            "build_fingerprint_pptx_match":
                report["reproducibility"]["build_fingerprint_pptx_match"],
            "renderers": {name: tool_identity(record) for name, record in tools.items()},
            "check_parameters": check_parameters,
            "page_counts": report["render"]["counts"],
            "artifacts": artifacts,
        }
        report["reproducibility"]["renderers"] = payload["renderers"]
        report["reproducibility"]["delivery_artifacts"] = artifacts
        report["reproducibility"]["delivery_fingerprint_payload"] = payload
        report["reproducibility"]["delivery_fingerprint"] = combined_fingerprint(payload)
        report["delivery_fingerprint"] = report["reproducibility"]["delivery_fingerprint"]

    # A build fingerprint is optional for legacy decks, but when supplied it must
    # be self-consistent and must identify the exact PPTX bytes being checked.
    if os.path.isfile(fingerprint_path):
        try:
            with open(fingerprint_path, encoding="utf-8") as fh:
                build_fp = json.load(fh)
            actual_build_fp = build_fp.get("fingerprint")
            report["reproducibility"]["build_fingerprint"] = actual_build_fp
            matches = bool(pptx_sha256 and build_fp.get("pptx_sha256") == pptx_sha256)
            report["reproducibility"]["build_fingerprint_pptx_match"] = matches
            add("build_fingerprint_pptx", "pass" if matches else "fail",
                "build fingerprint identifies these PPTX bytes" if matches else
                "PPTX sha256 differs from the build fingerprint")
            self_consistent = (isinstance(build_fp.get("components"), dict) and
                               combined_fingerprint(build_fp["components"]) == actual_build_fp)
            add("build_fingerprint_components", "pass" if self_consistent else "fail",
                "combined fingerprint matches canonical components" if self_consistent else
                "combined fingerprint does not match its components")
        except (OSError, ValueError, TypeError) as exc:
            add("build_fingerprint", "fail", f"invalid fingerprint JSON: {exc}")
    else:
        add("build_fingerprint", "warn", f"not available: {fingerprint_path}")

    # ---- 1. package structure (unchanged checks) ----
    try:
        z = zipfile.ZipFile(args.pptx)
        names = z.namelist()
    except (zipfile.BadZipFile, OSError) as exc:
        add("pptx_zip", "fail", str(exc))
        report["status"] = "failed_checks"
        attach_delivery_fingerprint()
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        print(json.dumps({"status": "failed_checks"}))
        sys.exit(2)
    add("pptx_zip", "pass", f"{len(names)} parts")
    slides = sorted(nm for nm in names if nm.startswith("ppt/slides/slide") and nm.endswith(".xml"))
    notes = sorted(nm for nm in names if nm.startswith("ppt/notesSlides/notesSlide")
                   and nm.endswith(".xml"))
    report["render"]["counts"]["pptx_slides"] = len(slides)
    add("presentation_part", "pass" if "ppt/presentation.xml" in names else "fail")
    bad = []
    for nm in slides + ["ppt/presentation.xml"]:
        try:
            ET.fromstring(z.read(nm))
        except ET.ParseError as exc:
            bad.append(f"{nm}: {exc}")
    add("slide_xml_parse", "pass" if not bad else "fail", "; ".join(bad[:3]))
    add("slide_count", "pass", f"{len(slides)} slides, {len(notes)} notes")
    if len(notes) < len(slides):
        add("notes_coverage", "fail", f"{len(slides) - len(notes)} slide(s) without notes")
    else:
        add("notes_coverage", "pass")
    if args.ledger and os.path.exists(args.ledger):
        with open(args.ledger, encoding="utf-8") as fh:
            ledger = json.load(fh)
        expected = len(ledger.get("slides", []))
        add("ledger_count_match", "pass" if expected == len(slides) else "fail",
            f"ledger {expected} vs package {len(slides)}")

    # Delivery layout warnings do not replace or suppress structural failures.
    # They are separate warnings in non-strict mode and become exit 2 only on
    # explicit request after the same fresh full-deck render has completed.
    for issue in pptx_layout_issues(z):
        add("layout_issue", "warn", issue)
    slide_text_parts = []
    for nm in slides:
        try:
            root = ET.fromstring(z.read(nm))
            slide_text_parts.extend(t.text or "" for t in root.iter(
                "{http://schemas.openxmlformats.org/drawingml/2006/main}t"))
        except ET.ParseError:
            pass  # the existing slide_xml_parse failure remains authoritative
    slide_text = "\n".join(slide_text_parts)
    z.close()

    # ---- 2. fonts (unchanged checks plus positive CJK glyph evidence) ----
    if shutil.which("fc-list"):
        rc, out, err = run_full(["fc-list", ":", "family"])
        if rc != 0:
            add("fonts_visible", "warn", f"cannot verify fonts: fc-list failed "
                f"(rc={rc}): {err.strip() or 'no error output'}")
        else:
            families = {ln.split(",")[0].strip() for ln in out.splitlines() if ln.strip()}
            add("fonts_visible", "pass", f"{len(families)} families visible; "
                f"Arial={'Arial' in families}, YaHei={'Microsoft YaHei' in families}")
            if "Arial" not in families:
                add("font_arial", "warn", "Arial not installed; renderer will substitute "
                    "(deck keeps the declaration, recorded)")
    else:
        add("fonts_visible", "warn", "fc-list unavailable; cannot verify fonts")
    font_issue = cjk_font_issue(slide_text)
    if font_issue:
        add("cjk_font_missing", "warn", font_issue)

    # ---- 3. fresh render, complete validation, then atomic publication ----
    hard_fail = any(c["status"] == "fail" for c in report["checks"])
    render_ok = False
    pdf = args.out_prefix + ".pdf"
    counts = report["render"]["counts"]
    errors = report["render"]["errors"]
    tried = report["render"]["tried"]
    outdir = os.path.dirname(os.path.abspath(pdf)) or "."
    tempdir = None
    temp_pdf = None
    rendered = []
    final_previews = []

    def fail(message):
        errors.append(message)

    def record(tool, rc, note):
        tried.append({"tool": tool, "rc": rc, "note": (note or "").strip()[:200]})

    if not hard_fail:
        try:
            os.makedirs(outdir, exist_ok=True)
            # Same parent filesystem as the destination makes os.replace atomic.
            tempdir = tempfile.mkdtemp(prefix=".deck_check-", dir=outdir)
        except OSError as exc:
            fail(f"cannot create fresh render directory: {exc}")

        if not soffice:
            record("libreoffice", 127, "soffice/libreoffice not found")
            fail("LibreOffice is unavailable")
        if not renderer:
            record("pdftoppm/pdftocairo", 127, "neither pdftoppm nor pdftocairo found")
            fail("no PNG renderer: pdftoppm/pdftocairo is required")
        if not pdfinfo:
            record("pdfinfo", 127, "pdfinfo not found; cannot count generated PDF pages")
            fail("pdfinfo is required to verify PDF page count")

        if tempdir and soffice and renderer and pdfinfo:
            rc, err = run([soffice, "--headless", "--convert-to", "pdf",
                           "--outdir", tempdir, os.path.abspath(args.pptx)])
            record("libreoffice", rc, err)
            lo_pdf = os.path.join(
                tempdir, os.path.splitext(os.path.basename(args.pptx))[0] + ".pdf")
            if rc != 0:
                fail(f"LibreOffice conversion failed (rc={rc})")
            elif not os.path.exists(lo_pdf):
                fail("LibreOffice returned success but generated no new PDF")
            else:
                ok, detail, _ = valid_signature_file(lo_pdf, PDF_MAGIC)
                if not ok:
                    fail(f"generated PDF is invalid: {detail}")
                elif not pdf_has_eof(lo_pdf):
                    fail("generated PDF has no %%EOF marker (truncated/corrupt)")
                else:
                    temp_pdf = lo_pdf
                    rc_info, info_out, info_err = run_full([pdfinfo, temp_pdf])
                    record("pdfinfo", rc_info, info_err or info_out[-200:])
                    match = re.search(r"^Pages:\s+(\d+)\s*$", info_out, re.MULTILINE)
                    if rc_info != 0 or not match:
                        fail(f"cannot read generated PDF page count (rc={rc_info})")
                    else:
                        counts["pdf_pages"] = int(match.group(1))
                        if counts["pdf_pages"] <= 0:
                            fail("generated PDF reports zero pages")

        if temp_pdf and not errors:
            renderer_name = os.path.basename(renderer)
            temp_prefix = os.path.join(tempdir, "deck_preview")
            # No -f/-l or page cap: the complete PDF page set is rendered.
            rc_png, err_png = run([renderer, "-png", "-r", "110", temp_pdf, temp_prefix])
            record(renderer_name, rc_png, err_png)
            if rc_png != 0:
                fail(f"{renderer_name} failed (rc={rc_png})")
            else:
                pattern = re.compile(r"^deck_preview-(\d+)\.png$")
                numbered = []
                try:
                    for name in os.listdir(tempdir):
                        match = pattern.fullmatch(name)
                        if match:
                            numbered.append((int(match.group(1)), os.path.join(tempdir, name)))
                except OSError as exc:
                    fail(f"cannot enumerate fresh previews: {exc}")
                rendered = [path for _, path in sorted(numbered)]
                counts["preview_pngs"] = len(rendered)
                expected_numbers = list(range(1, counts["pdf_pages"] + 1))
                actual_numbers = [number for number, _ in sorted(numbered)]
                if actual_numbers != expected_numbers:
                    fail(f"preview page set mismatch: expected {expected_numbers}, got {actual_numbers}")
                for preview in rendered:
                    ok, detail, _ = valid_signature_file(preview, PNG_MAGIC)
                    if not ok:
                        fail(f"invalid fresh PNG {os.path.basename(preview)}: {detail}")

        if not errors and (counts["pdf_pages"] != len(slides) or
                           counts["preview_pngs"] != len(slides)):
            fail("page-count mismatch: PPTX={0}, PDF={1}, PNG={2}".format(
                len(slides), counts["pdf_pages"], counts["preview_pngs"]))

        if not errors:
            # Nothing in the destination is touched until every fresh artifact passes.
            final_previews = [
                args.out_prefix + "_preview-" + os.path.basename(path).rsplit("-", 1)[1]
                for path in rendered
            ]
            expected_names = {os.path.basename(path) for path in final_previews}
            stale_pattern = re.compile(
                r"^" + re.escape(os.path.basename(args.out_prefix) + "_preview") +
                r"-\d+\.png$")
            try:
                for name in os.listdir(outdir):
                    if stale_pattern.fullmatch(name) and name not in expected_names:
                        stale_path = os.path.join(outdir, name)
                        os.remove(stale_path)
                        report["render"]["removed_stale_previews"].append(stale_path)
                os.replace(temp_pdf, pdf)
                for source, destination in zip(rendered, final_previews):
                    os.replace(source, destination)
                render_ok = True
                report["render"]["published"] = True
                report["render"]["pdf"] = pdf
                report["render"]["previews"] = final_previews
                report["render"]["artifacts"] = [
                    {"kind": "pdf", "path": pdf, "bytes": os.path.getsize(pdf)}
                ] + [
                    {"kind": "png", "path": path, "bytes": os.path.getsize(path)}
                    for path in final_previews
                ]
            except OSError as exc:
                render_ok = False
                report["render"]["published"] = False
                report["render"]["pdf"] = None
                report["render"]["previews"] = []
                report["render"]["artifacts"] = []
                fail(f"atomic publication/stale-preview cleanup failed: {exc}")

    if tempdir:
        shutil.rmtree(tempdir, ignore_errors=True)

    if not hard_fail:
        detail = ("PPTX={0}, PDF={1}, PNG={2}; fresh nonempty signed artifacts published".format(
            len(slides), counts["pdf_pages"], counts["preview_pngs"])
            if render_ok else "; ".join(errors) or "rendering did not complete")
        add("render_integrity", "pass" if render_ok else "fail", detail)

    warning_checks = [{"name": c["name"], "detail": c["detail"]}
                      for c in report["checks"] if c["status"] == "warn"]
    delivery_errors, _ = split_issues(warning_checks)
    report["delivery_errors"] = delivery_errors
    report["layout_status"] = "fail" if delivery_errors else "pass"
    strict_block = args.strict_layout and bool(delivery_errors)
    report["status"] = ("failed_checks" if hard_fail else
                        "render_failed" if not render_ok else
                        "layout_failed" if strict_block else
                        "ok_with_warnings" if warning_checks else "ok")
    attach_delivery_fingerprint()
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"status": report["status"], "slides": len(slides),
                      "pdf_pages": counts["pdf_pages"],
                      "previews": counts["preview_pngs"] if render_ok else 0,
                      "layout_status": report["layout_status"],
                      "delivery_errors": len(delivery_errors),
                      "delivery_fingerprint": report["delivery_fingerprint"],
                      "report": args.report}, ensure_ascii=False))
    sys.exit(2 if hard_fail or strict_block else (0 if render_ok else 3))


if __name__ == "__main__":
    main()
