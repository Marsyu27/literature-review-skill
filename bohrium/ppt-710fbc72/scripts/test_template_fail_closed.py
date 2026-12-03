#!/usr/bin/env python3
"""Exercise the safe template subset and fail-closed rejection in all builders."""
import base64
import copy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

from reproducibility import write_deterministic_zip

BOHRIUM = Path(__file__).resolve().parents[3]
SKILLS = ("ppt-710fbc72", "ppt-c7b80f0d", "ppt-6ad93034", "challenge-20870c35")
TOOLS = BOHRIUM / "ppt-710fbc72" / "submission" / "scripts"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def read_parts(path):
    with zipfile.ZipFile(path) as zf:
        return {info.filename: zf.read(info) for info in zf.infolist()}


def write_parts(path, parts):
    write_deterministic_zip(str(path), parts)


def run_builder(skill, ledger, style, template, out, report, fingerprint=None, assets=None):
    script = BOHRIUM / skill / "submission" / "scripts" / "pptx_build.py"
    command = [sys.executable, str(script), "--ledger", str(ledger),
               "--style", str(style), "--template", str(template),
               "--out", str(out), "--report", str(report), "--strict-layout"]
    if assets:
        command += ["--assets", str(assets)]
    if fingerprint:
        command += ["--fingerprint-out", str(fingerprint)]
    return subprocess.run(command, capture_output=True, text=True)


class TemplateSafeSubsetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="ppt-template-safe-tests-")
        cls.root = Path(cls.temp.name)
        cls.style = cls.root / "style.json"
        cls.style.write_text("{}\n", encoding="utf-8")
        cls.asset_dir = cls.root / "assets"
        cls.asset_dir.mkdir()
        (cls.asset_dir / "figure.png").write_bytes(PNG)
        cls.ledger = cls.root / "ledger.json"
        cls.ledger.write_text(json.dumps({
            "meta": {"title": "Safe template test"},
            "slides": [
                {"seq": 1, "role": "title", "title": "Safe template test",
                 "notes": "opening"},
                {"seq": 2, "role": "background", "title": "Explicit content",
                 "bullets": [{"text": "Independent text shape",
                              "source": {"file": "paper.txt", "page": 1}}],
                 "figures": [{"file": "figure.png", "caption": "one pixel"}],
                 "notes": "content notes"}
            ]}), encoding="utf-8")
        # Start with a real, renderable scratch PPTX, then give its actual theme
        # a distinctive palette/fonts and its master a real image dependency.
        base = cls.root / "base.pptx"
        script = TOOLS / "pptx_build.py"
        made = subprocess.run([
            sys.executable, str(script), "--ledger", str(cls.ledger),
            "--style", str(cls.style), "--assets", str(cls.asset_dir),
            "--out", str(base), "--report", str(cls.root / "base-report.json")
        ], capture_output=True, text=True)
        if made.returncode:
            raise RuntimeError(made.stdout + made.stderr)
        parts = read_parts(base)
        theme = "ppt/theme/theme1.xml"
        text = parts[theme].decode("utf-8")
        for old, new in (("1F3864", "123456"), ("4C78A8", "234567"),
                         ("54A24B", "345678"), ("F58518", "456789"),
                         ("6B4E9E", "56789A"), ("8A8A8A", "6789AB")):
            text = text.replace('val="%s"' % old, 'val="%s"' % new)
        text = text.replace('typeface="Arial"', 'typeface="Liberation Sans"')
        parts[theme] = text.encode("utf-8")

        master = "ppt/slideMasters/slideMaster1.xml"
        pic = ('<p:sp><p:nvSpPr><p:cNvPr id="50" name="Template marker"/>'
               '<p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm>'
               '<a:off x="0" y="0"/><a:ext cx="1" cy="1"/></a:xfrm>'
               '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
               '<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>')
        # A non-visual marker plus a real related image keeps rendering simple;
        # the relationship is nevertheless part of the preserved dependency graph.
        parts[master] = parts[master].replace(b"</p:spTree>", pic.encode() + b"</p:spTree>")
        master_rels = "ppt/slideMasters/_rels/slideMaster1.xml.rels"
        rel = ('<Relationship Id="rIdTemplateImage" Type="http://schemas.openxmlformats.org/'
               'officeDocument/2006/relationships/image" Target="../media/image1.png"/>')
        parts[master_rels] = parts[master_rels].replace(
            b"</Relationships>", rel.encode() + b"</Relationships>")
        parts["ppt/media/image1.png"] = PNG
        ct = parts["[Content_Types].xml"]
        ct = ct.replace(b'<Default Extension="png"', b'<Default Extension="png"')
        if b'Extension="png"' not in ct:
            ct = ct.replace(b"</Types>",
                            b'<Default Extension="png" ContentType="image/png"/></Types>')
        parts["[Content_Types].xml"] = ct
        cls.template = cls.root / "template.pptx"
        write_parts(cls.template, parts)
        cls.template_parts = parts

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def assert_verified_success(self, skill, run, out, report_path):
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertTrue(out.is_file())
        payload = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["status"], "ok")
        self.assertFalse(payload["partial"])
        self.assertEqual(payload["mode"], "template-safe-subset")
        self.assertEqual(payload["selected_layout"], "ppt/slideLayouts/slideLayout1.xml")
        self.assertEqual(payload["selected_master"], "ppt/slideMasters/slideMaster1.xml")
        self.assertEqual(payload["selected_theme"], "ppt/theme/theme1.xml")
        self.assertEqual(payload["theme_adaptation"]["colors_mapped"]["title"], "123456")
        self.assertEqual(payload["theme_adaptation"]["fonts_mapped"]["latin_font"],
                         "Liberation Sans")
        self.assertTrue(payload["verification"]["layout_from_template"])
        self.assertTrue(payload["verification"]["inheritance_verified"])
        self.assertTrue(payload["verification"]["media_filename_collisions_avoided"])
        self.assertFalse(payload["verification"]["semantic_content_placeholder_filling"])
        built = read_parts(out)
        for name in ("ppt/slideMasters/slideMaster1.xml",
                     "ppt/slideMasters/_rels/slideMaster1.xml.rels",
                     "ppt/slideLayouts/slideLayout1.xml", "ppt/theme/theme1.xml",
                     "ppt/notesMasters/notesMaster1.xml", "ppt/media/image1.png"):
            self.assertEqual(built[name], self.template_parts[name], name)
        self.assertIn("ppt/media/image2.png", built)  # generated figure avoids image1
        for name, data in built.items():
            if re.fullmatch(r"ppt/slides/_rels/slide\d+\.xml\.rels", name):
                self.assertIn(b'Target="../slideLayouts/slideLayout1.xml"', data)
                self.assertNotIn(b'../media/image1.png', data)
        fingerprint = json.loads(Path(str(out) + ".fingerprint.json").read_text(encoding="utf-8"))
        self.assertEqual(fingerprint["template_sha256"], payload["template_sha256"])
        self.assertEqual(fingerprint["effective_style"]["canonical"]["latin_font"],
                         "Liberation Sans")
        self.assertEqual(fingerprint["selected_layout"], payload["selected_layout"])
        self.assertEqual(fingerprint["verification"], payload["verification"])
        return payload

    def test_real_synthetic_template_succeeds_and_is_verified(self):
        for skill in SKILLS:
            with self.subTest(skill=skill):
                case = self.root / ("success-" + skill)
                case.mkdir()
                out, report = case / "deck.pptx", case / "report.json"
                run = run_builder(skill, self.ledger, self.style, self.template, out, report,
                                  assets=self.asset_dir)
                self.assert_verified_success(skill, run, out, report)
                deck_map, tpl_report = case / "map.json", case / "tpl.json"
                inspected = subprocess.run([
                    sys.executable, str(TOOLS / "tpl_inspect.py"), "--deck", str(out),
                    "--template", str(self.template), "--report", str(deck_map)
                ], capture_output=True, text=True)
                self.assertEqual(inspected.returncode, 0, inspected.stdout + inspected.stderr)
                inventory = json.loads(deck_map.read_text(encoding="utf-8"))
                self.assertTrue(inventory["inheritance_verified"])
                self.assertTrue(all(s["layout_from_template"] for s in inventory["slides"]))
                checked = subprocess.run([
                    sys.executable, str(TOOLS / "tpl_check.py"), "--pptx", str(out),
                    "--template", str(self.template), "--style", str(self.style),
                    "--report", str(tpl_report)
                ], capture_output=True, text=True)
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                checks = {item["name"]: item for item in
                          json.loads(tpl_report.read_text(encoding="utf-8"))["checks"]}
                self.assertEqual(checks["layout_from_template"]["status"], "pass")
                self.assertEqual(checks["theme_color_conformance"]["status"], "pass")
                self.assertEqual(checks["fonts_match_template"]["status"], "pass")

    def variant(self, name, mutate):
        parts = copy.deepcopy(self.template_parts)
        mutate(parts)
        path = self.root / (name + ".pptx")
        write_parts(path, parts)
        return path

    def test_unsupported_cases_fail_closed_with_specific_errors(self):
        def add_part(name, data):
            return lambda parts: parts.__setitem__(name, data)

        def slide_size(parts):
            parts["ppt/presentation.xml"] = parts["ppt/presentation.xml"].replace(
                b'<p:sldSz cx="12192000" cy="6858000"',
                b'<p:sldSz cx="9144000" cy="6858000"')

        def no_safe_layout(parts):
            name = "ppt/slideLayouts/slideLayout1.xml"
            data = parts[name].replace(b'type="blank"', b'type="title"')
            ph = (b'<p:sp><p:nvSpPr><p:cNvPr id="8" name="Content"/>'
                  b'<p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr>'
                  b'</p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'
                  b'<a:p/></p:txBody></p:sp>')
            parts[name] = data.replace(b"</p:spTree>", ph + b"</p:spTree>")

        def broken_rel(parts):
            name = "ppt/slideMasters/_rels/slideMaster1.xml.rels"
            parts[name] = parts[name].replace(b'../theme/theme1.xml',
                                               b'../theme/missing.xml')

        def external_rel(parts):
            name = "ppt/slideMasters/_rels/slideMaster1.xml.rels"
            rel = (b'<Relationship Id="rIdExternal" Type="urn:test" '
                   b'Target="https://example.invalid/data" TargetMode="External"/>')
            parts[name] = parts[name].replace(b"</Relationships>", rel + b"</Relationships>")

        cases = {
            "multi-master": (self.variant("multi-master", add_part(
                "ppt/slideMasters/slideMaster2.xml",
                self.template_parts["ppt/slideMasters/slideMaster1.xml"])),
                "unsupported_multi_master"),
            "multi-theme": (self.variant("multi-theme", add_part(
                "ppt/theme/theme2.xml", self.template_parts["ppt/theme/theme1.xml"])),
                "unsupported_multi_theme"),
            "4x3": (self.variant("4x3", slide_size), "unsupported_slide_size"),
            "no-safe-layout": (self.variant("no-safe-layout", no_safe_layout),
                               "unsupported_no_safe_layout"),
            "broken-rel": (self.variant("broken-rel", broken_rel),
                           "unsupported_broken_relationship"),
            "macro": (self.variant("macro", add_part("ppt/vbaProject.bin", b"vba")),
                      "unsupported_macro"),
            "external": (self.variant("external", external_rel),
                         "unsupported_external_relationship"),
            "invalid": (self.root / "invalid.pptx", "unsupported_template_invalid"),
        }
        cases["invalid"][0].write_bytes(b"not a PPTX")
        for skill in SKILLS:
            for label, (template, code) in cases.items():
                with self.subTest(skill=skill, case=label):
                    case = self.root / ("reject-%s-%s" % (skill, label))
                    case.mkdir()
                    out, report = case / "deck.pptx", case / "report.json"
                    run = run_builder(skill, self.ledger, self.style, template, out, report)
                    self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                    self.assertIn(code, run.stderr)
                    self.assertNotIn("OK: wrote", run.stdout)
                    self.assertFalse(out.exists())
                    self.assertFalse(Path(str(out) + ".fingerprint.json").exists())
                    self.assertFalse(Path(str(out) + ".scratch.tmp").exists())
                    self.assertFalse(Path(str(out) + ".fixtmp").exists())
                    payload = json.loads(report.read_text(encoding="utf-8"))
                    self.assertEqual(payload["status"], "error")
                    self.assertEqual(payload["error_code"], code)
                    self.assertTrue(payload["partial"])
                    self.assertEqual(payload["mode"], "template-safe-subset")
                    self.assertIn("one master and one theme", payload["supported_scope"])

    def test_cross_process_byte_determinism_after_two_seconds(self):
        for skill in SKILLS:
            with self.subTest(skill=skill):
                case = self.root / ("determinism-" + skill)
                case.mkdir()
                out, report = case / "deck.pptx", case / "report.json"
                fingerprint = case / "fingerprint.json"
                first = run_builder(skill, self.ledger, self.style, self.template,
                                    out, report, fingerprint, assets=self.asset_dir)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                pptx_bytes = out.read_bytes()
                fingerprint_bytes = fingerprint.read_bytes()
                time.sleep(2.1)
                second = run_builder(skill, self.ledger, self.style, self.template,
                                     out, report, fingerprint, assets=self.asset_dir)
                self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
                self.assertEqual(out.read_bytes(), pptx_bytes)
                self.assertEqual(fingerprint.read_bytes(), fingerprint_bytes)
                with zipfile.ZipFile(out) as zf:
                    self.assertEqual(zf.namelist(), sorted(zf.namelist()))
                    self.assertEqual(len(zf.namelist()), len(set(zf.namelist())))
                    self.assertTrue(all(i.date_time == (1980, 1, 1, 0, 0, 0)
                                        for i in zf.infolist()))

    def test_placeholder_fidelity_claims_and_python_pptx_are_absent(self):
        for skill in SKILLS:
            with self.subTest(skill=skill):
                directory = BOHRIUM / skill / "submission" / "scripts"
                for name in ("pptx_build.py", "template_safe.py"):
                    text = (directory / name).read_text(encoding="utf-8")
                    self.assertNotIn("placeholder" + "-faithful", text)
                    self.assertNotIn("placeholder-level" + " mapping is approximate", text)
                    self.assertNotIn("def template" + "_repack", text)
                    self.assertNotIn("import ppt" + "x", text)
                    self.assertNotIn("python-" + "pptx", text)


class PlaceholderFillTests(unittest.TestCase):
    """Real semantic-placeholder fill: title/content layouts are used and the
    generated slide references them with matching <p:ph> links, while a figure
    slide still falls back to the blank safe-subset layout."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="ppt-placeholder-fill-")
        cls.root = Path(cls.temp.name)
        cls.style = cls.root / "style.json"
        cls.style.write_text("{}\n", encoding="utf-8")
        cls.asset_dir = cls.root / "assets"
        cls.asset_dir.mkdir()
        (cls.asset_dir / "figure.png").write_bytes(PNG)
        # Title slide + a text-only content slide + a figure content slide.
        cls.ledger = cls.root / "ledger.json"
        cls.ledger.write_text(json.dumps({
            "meta": {"title": "Placeholder fill test"},
            "slides": [
                {"seq": 1, "role": "title", "title": "Placeholder fill test",
                 "subtitle": "demo", "notes": "opening"},
                {"seq": 2, "role": "background", "title": "Text slide",
                 "bullets": [{"text": "Body placeholder content",
                              "source": {"file": "paper.txt", "page": 1}}],
                 "notes": "text notes"},
                {"seq": 3, "role": "results", "title": "Figure slide",
                 "bullets": [{"text": "Has a figure",
                              "source": {"file": "paper.txt", "page": 2}}],
                 "figures": [{"file": "figure.png", "caption": "one pixel"}],
                 "notes": "figure notes"}
            ]}), encoding="utf-8")
        # Build a scratch deck, then add title + content placeholder layouts.
        base = cls.root / "base.pptx"
        script = TOOLS / "pptx_build.py"
        made = subprocess.run([
            sys.executable, str(script), "--ledger", str(cls.ledger),
            "--style", str(cls.style), "--assets", str(cls.asset_dir),
            "--out", str(base), "--report", str(cls.root / "base-report.json")
        ], capture_output=True, text=True)
        if made.returncode:
            raise RuntimeError(made.stdout + made.stderr)
        parts = read_parts(base)

        ns = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
              'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
              'relationships" xmlns:p="http://schemas.openxmlformats.org/'
              'presentationml/2006/main"')
        decl = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

        def ph_sp(sid, name, phtype, idx, x, y, cx, cy):
            idx_attr = ' idx="%s"' % idx if idx is not None else ""
            return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/>'
                    '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
                    '<p:nvPr><p:ph type="%s"%s/></p:nvPr></p:nvSpPr>'
                    '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/>'
                    '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                    '<p:txBody><a:bodyPr/><a:p/></p:txBody></p:sp>'
                    % (sid, name, phtype, idx_attr, x, y, cx, cy))

        def layout(name, ltype, shapes):
            return (decl + '<p:sldLayout %s type="%s" preserve="1">'
                    '<p:cSld name="%s"><p:spTree>'
                    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/>'
                    '<p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/>'
                    '<a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" '
                    'cy="0"/></a:xfrm></p:grpSpPr>%s</p:spTree></p:cSld>'
                    '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
                    % (ns, ltype, name, "".join(shapes)))

        title_layout = layout("Title Slide", "title", [
            ph_sp(2, "Title 1", "ctrTitle", None, 915000, 2200000, 10363200, 1500000),
            ph_sp(3, "Subtitle 2", "subTitle", 1, 915000, 3900000, 10363200, 700000)])
        content_layout = layout("Title and Content", "tx", [
            ph_sp(2, "Title 1", "title", None, 460000, 90000, 11292800, 480000),
            ph_sp(3, "Content 2", "body", 1, 460000, 860000, 11292800, 5000000)])
        parts["ppt/slideLayouts/slideLayout2.xml"] = title_layout.encode("utf-8")
        parts["ppt/slideLayouts/slideLayout3.xml"] = content_layout.encode("utf-8")
        layout_rel = (decl + '<Relationships xmlns="http://schemas.openxmlformats.org/'
                      'package/2006/relationships"><Relationship Id="rId1" '
                      'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                      'relationships/slideMaster" Target="../slideMasters/'
                      'slideMaster1.xml"/></Relationships>')
        parts["ppt/slideLayouts/_rels/slideLayout2.xml.rels"] = layout_rel.encode("utf-8")
        parts["ppt/slideLayouts/_rels/slideLayout3.xml.rels"] = layout_rel.encode("utf-8")
        master = "ppt/slideMasters/slideMaster1.xml"
        parts[master] = parts[master].replace(
            b"</p:sldLayoutIdLst>",
            b'<p:sldLayoutId id="2147483650" r:id="rId10"/>'
            b'<p:sldLayoutId id="2147483651" r:id="rId11"/></p:sldLayoutIdLst>')
        master_rels = "ppt/slideMasters/_rels/slideMaster1.xml.rels"
        add = (b'<Relationship Id="rId10" Type="http://schemas.openxmlformats.org/'
               b'officeDocument/2006/relationships/slideLayout" '
               b'Target="../slideLayouts/slideLayout2.xml"/>'
               b'<Relationship Id="rId11" Type="http://schemas.openxmlformats.org/'
               b'officeDocument/2006/relationships/slideLayout" '
               b'Target="../slideLayouts/slideLayout3.xml"/>')
        parts[master_rels] = parts[master_rels].replace(b"</Relationships>",
                                                        add + b"</Relationships>")
        ct = parts["[Content_Types].xml"]
        ct = ct.replace(
            b"</Types>",
            b'<Override PartName="/ppt/slideLayouts/slideLayout2.xml" ContentType='
            b'"application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
            b'<Override PartName="/ppt/slideLayouts/slideLayout3.xml" ContentType='
            b'"application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
            b"</Types>")
        parts["[Content_Types].xml"] = ct
        cls.template = cls.root / "template.pptx"
        write_parts(cls.template, parts)
        cls.template_parts = parts

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_real_placeholder_fill(self):
        # Placeholder fill is implemented only in the template-adaptation skill
        # (ppt-710fbc72); the other three PPT skills keep their existing builders.
        for skill in ("ppt-710fbc72",):
            with self.subTest(skill=skill):
                case = self.root / ("ph-" + skill)
                case.mkdir()
                out, report = case / "deck.pptx", case / "report.json"
                run = run_builder(skill, self.ledger, self.style, self.template,
                                  out, report, assets=self.asset_dir)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                payload = json.loads(report.read_text(encoding="utf-8"))
                self.assertEqual(payload["status"], "ok")
                self.assertFalse(payload["partial"])
                # The headline capability: genuine placeholder filling, reported.
                self.assertTrue(
                    payload["verification"]["semantic_content_placeholder_filling"])
                self.assertEqual(
                    payload["verification"]["placeholder_layouts"]["title"],
                    "ppt/slideLayouts/slideLayout2.xml")
                self.assertEqual(
                    payload["verification"]["placeholder_layouts"]["content"],
                    "ppt/slideLayouts/slideLayout3.xml")
                built = read_parts(out)
                # Title slide -> title layout with ctrTitle/subTitle links.
                s1 = built["ppt/slides/slide1.xml"]
                self.assertIn(b'<p:ph type="ctrTitle"', s1)
                self.assertIn(b'<p:ph type="subTitle" idx="1"', s1)
                self.assertIn(b"Placeholder fill test", s1)
                r1 = built["ppt/slides/_rels/slide1.xml.rels"]
                self.assertIn(b'Target="../slideLayouts/slideLayout2.xml"', r1)
                # Text content slide -> content layout with title+body links.
                s2 = built["ppt/slides/slide2.xml"]
                self.assertIn(b'<p:ph type="title"', s2)
                self.assertIn(b'<p:ph type="body" idx="1"', s2)
                self.assertIn(b"Body placeholder content", s2)
                r2 = built["ppt/slides/_rels/slide2.xml.rels"]
                self.assertIn(b'Target="../slideLayouts/slideLayout3.xml"', r2)
                # Figure slide keeps the blank safe-subset layout (no empty
                # prompt placeholders, image preserved and undistorted).
                r3 = built["ppt/slides/_rels/slide3.xml.rels"]
                self.assertIn(b'Target="../slideLayouts/slideLayout1.xml"', r3)
                self.assertIn(b"<p:pic>", built["ppt/slides/slide3.xml"])
                # Template master/theme/layouts preserved byte-for-byte.
                for name in ("ppt/slideMasters/slideMaster1.xml",
                             "ppt/slideLayouts/slideLayout2.xml",
                             "ppt/slideLayouts/slideLayout3.xml",
                             "ppt/theme/theme1.xml"):
                    self.assertEqual(built[name], self.template_parts[name], name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
