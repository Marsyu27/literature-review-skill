#!/usr/bin/env python3
"""deck_check.py -- structural check + real rendered preview of a PPTX deck.

Part of the paper-to-deck-studio skill. Pure stdlib for package checks;
rendering uses the runtime's office-renderer (LibreOffice) and pdf-render-tool
(pdftoppm), probed at run time.

Steps:
  1. package check: PPTX is a valid zip with presentation.xml, slide count and
     notes count match the ledger, every slide part parses as XML
  2. font check: requested fonts visible to fc-list (font-discovery) -- recorded
  3. real render: soffice --headless --convert-to pdf, then pdftoppm per-slide
     PNG previews (first N slides)
  4. report JSON with per-check pass/warn/fail and every command tried

Exit 0 ok (warnings allowed), 2 structural failure, 3 render failure.
On render failure the deck is still delivered; the report records exactly what
was tried -- never fabricate a preview.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET


def run(cmd, timeout=300):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stderr or p.stdout or "")[-300:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)


def main():
    ap = argparse.ArgumentParser(description="Check PPTX structure and render real previews.")
    ap.add_argument("--pptx", required=True)
    ap.add_argument("--ledger", default=None, help="ledger JSON for slide/notes count check")
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--max-previews", type=int, default=12)
    args = ap.parse_args()

    report = {"pptx": args.pptx, "checks": [], "render": {"tried": []}}

    def add(name, status, detail=""):
        report["checks"].append({"name": name, "status": status, "detail": detail})

    # ---- 1. package structure ----
    try:
        z = zipfile.ZipFile(args.pptx)
        names = z.namelist()
    except (zipfile.BadZipFile, OSError) as exc:
        add("pptx_zip", "fail", str(exc))
        report["status"] = "failed_checks"
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        print(json.dumps({"status": "failed_checks"}))
        sys.exit(2)
    add("pptx_zip", "pass", f"{len(names)} parts")
    slides = sorted(nm for nm in names if nm.startswith("ppt/slides/slide") and nm.endswith(".xml"))
    notes = sorted(nm for nm in names if nm.startswith("ppt/notesSlides/notesSlide")
                   and nm.endswith(".xml"))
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
    z.close()

    # ---- 2. fonts ----
    if shutil.which("fc-list"):
        rc, out = run(["fc-list", ":", "family"])
        families = {ln.split(",")[0].strip() for ln in out.splitlines() if ln.strip()}
        add("fonts_visible", "pass", f"{len(families)} families visible; "
            f"Arial={'Arial' in families}, YaHei={'Microsoft YaHei' in families}")
        if "Arial" not in families:
            add("font_arial", "warn", "Arial not installed; renderer will substitute "
                "(deck keeps the declaration, recorded)")
    else:
        add("fonts_visible", "warn", "fc-list unavailable; cannot verify fonts")

    # ---- 3. real render ----
    hard_fail = any(c["status"] == "fail" for c in report["checks"])
    render_ok = False
    pdf = args.out_prefix + ".pdf"
    if not hard_fail:
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice:
            outdir = os.path.dirname(os.path.abspath(pdf)) or "."
            rc, err = run([soffice, "--headless", "--convert-to", "pdf",
                           "--outdir", outdir, args.pptx])
            # LibreOffice names output after the input basename
            lo_pdf = os.path.join(outdir, os.path.splitext(os.path.basename(args.pptx))[0] + ".pdf")
            report["render"]["tried"].append({"tool": "libreoffice", "rc": rc,
                                              "note": err.strip()[:200]})
            if rc == 0 and os.path.exists(lo_pdf):
                if lo_pdf != pdf:
                    os.replace(lo_pdf, pdf)
                render_ok = True
            if render_ok and shutil.which("pdftoppm"):
                rc2, err2 = run(["pdftoppm", "-png", "-r", "110",
                                 "-f", "1", "-l", str(args.max_previews),
                                 pdf, args.out_prefix + "_preview"])
                report["render"]["tried"].append({"tool": "pdftoppm", "rc": rc2,
                                                  "note": err2.strip()[:200]})
                render_ok = rc2 == 0
        else:
            report["render"]["tried"].append({"tool": "libreoffice", "rc": 127,
                                              "note": "soffice/libreoffice not found"})

    previews = sorted(f for f in os.listdir(os.path.dirname(os.path.abspath(args.out_prefix)) or ".")
                      if os.path.basename(f).startswith(os.path.basename(args.out_prefix) + "_preview"))
    report["render"]["pdf"] = pdf if os.path.exists(pdf) else None
    report["render"]["previews"] = previews[:args.max_previews]
    report["status"] = ("failed_checks" if hard_fail else
                        "render_failed" if not render_ok else
                        "ok_with_warnings" if any(c["status"] == "warn"
                                                  for c in report["checks"]) else "ok")
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"status": report["status"],
                      "slides": len(slides), "previews": len(previews),
                      "report": args.report}, ensure_ascii=False))
    sys.exit(2 if hard_fail else (0 if render_ok else 3))


if __name__ == "__main__":
    main()
