#!/usr/bin/env python3
"""Focused regression tests for fail-closed, whole-slide edit invariants."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import deck_edit  # noqa: E402


def sample_ledger():
    return {
        "meta": {"title": "Invariant test", "minutes": 5},
        "slides": [
            {"seq": 1, "id": "s1", "role": "title", "title": "Title",
             "notes": "Opening transition", "geometry": {"x": 1, "y": 2}},
            {"seq": 2, "id": "s2", "role": "results", "title": "Evidence",
             "bullets": [{"text": "A sourced statement",
                          "source": {"file": "paper.pdf", "page": 3, "quote": "statement"}}],
             "figures": [{"file": "figure.png", "caption": "Evidence",
                          "geometry": {"x": 10, "y": 20, "w": 30, "h": 40},
                          "source": {"file": "paper.pdf", "page": 3,
                                     "quote": "figure quote", "figure": "Figure 1"}}],
             "data_claims": [], "notes": "Explain the evidence", "custom_future_field": {"v": 1}},
            {"seq": 3, "id": "s3", "role": "conclusion", "title": "Conclusion",
             "bullets": [{"text": "A conclusion",
                          "source": {"file": "paper.pdf", "page": 4, "quote": "conclusion"}}],
             "data_claims": [], "notes": "Close the talk"},
        ],
    }


class WholeSlideInvariantTests(unittest.TestCase):
    def test_unchanged_nontext_mutations_fail(self):
        mutations = {
            "figure_file": lambda s: s["figures"][0].__setitem__("file", "other.png"),
            "figure_geometry": lambda s: s["figures"][0]["geometry"].__setitem__("x", 11),
            "source_file": lambda s: s["figures"][0]["source"].__setitem__("file", "other.pdf"),
            "source_page": lambda s: s["figures"][0]["source"].__setitem__("page", 9),
            "source_quote": lambda s: s["figures"][0]["source"].__setitem__("quote", "changed"),
            "role": lambda s: s.__setitem__("role", "backup"),
            "notes": lambda s: s.__setitem__("notes", "Changed notes"),
            "future_field": lambda s: s["custom_future_field"].__setitem__("v", 2),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                base = sample_ledger()
                edited = copy.deepcopy(base)
                edited["slides"][0]["title"] = "Declared text edit"
                mutate(edited["slides"][1])
                result = deck_edit.diff_ledgers(base, edited, edited_slide_ids=["id:s1"])
                self.assertFalse(result["edit_invariants"]["valid"])
                errors = result["edit_invariants"]["errors"]
                self.assertTrue(any(e["code"] == "unlisted_slide_modification" and
                                    e["slide_id"] == "id:s2" for e in errors))
                self.assertNotEqual(result["slide_hashes_before"]["id:s2"],
                                    result["slide_hashes_after"]["id:s2"])

    def test_diff_without_edit_declaration_fails_closed(self):
        base = sample_ledger()
        edited = copy.deepcopy(base)
        edited["slides"][0]["title"] = "Unlisted edit"
        result = deck_edit.diff_ledgers(base, edited)
        self.assertFalse(result["edit_invariants"]["valid"])
        self.assertEqual(result["edit_invariants"]["errors"][0]["code"],
                         "unlisted_slide_modification")

    def test_declared_text_edit_preserves_every_other_hash(self):
        base = sample_ledger()
        edited = copy.deepcopy(base)
        edited["slides"][0]["title"] = "Declared text edit"
        result = deck_edit.diff_ledgers(base, edited, edited_slide_ids=["id:s1"])
        self.assertTrue(result["edit_invariants"]["valid"], result["edit_invariants"])
        unchanged = {item["slide_id"]: item for item in result["unchanged_slide_hashes"]}
        self.assertEqual(set(unchanged), {"id:s2", "id:s3"})
        for key in unchanged:
            self.assertTrue(unchanged[key]["canonical_sha256_match"])
            self.assertEqual(result["slide_hashes_before"][key],
                             result["slide_hashes_after"][key])

    def test_merge_names_edited_and_dropped_ids(self):
        base = sample_ledger()
        errors = []
        out, ops, tracking = deck_edit.apply_ops_tracked(
            base, {"ops": [{"op": "merge", "slides": [2, 3]}]}, errors)
        self.assertEqual(errors, [])
        self.assertEqual(ops[0]["edited_slide_ids"], ["id:s2"])
        self.assertEqual(ops[0]["dropped_slide_ids"], ["id:s3"])
        check = deck_edit.verify_edit_invariants(
            base, out, tracking["edited_slide_ids"], tracking["dropped_slide_ids"],
            tracking["base_identities"], tracking["edited_identities"], True)
        self.assertTrue(check["valid"], check)
        self.assertEqual(check["unchanged_slides"][0]["slide_id"], "id:s1")
        self.assertTrue(check["unchanged_slides"][0]["canonical_sha256_match"])


class DeepPptxInvariantTests(unittest.TestCase):
    @staticmethod
    def make_pptx(path, second_xml=b"<slide>two</slide>", media=b"image-v1"):
        presentation = (b'<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                        b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                        b'<p:sldIdLst><p:sldId id="1" r:id="rId1"/><p:sldId id="2" r:id="rId2"/>'
                        b'</p:sldIdLst></p:presentation>')
        presentation_rels = (b'<Relationships><Relationship Id="rId1" Target="slides/slide1.xml"/>'
                             b'<Relationship Id="rId2" Target="slides/slide2.xml"/></Relationships>')
        slide_rels = (b'<Relationships><Relationship Id="rId1" '
                      b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                      b'Target="../media/image1.png"/></Relationships>')
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("ppt/presentation.xml", presentation)
            archive.writestr("ppt/_rels/presentation.xml.rels", presentation_rels)
            archive.writestr("ppt/slides/slide1.xml", b"<slide>one</slide>")
            archive.writestr("ppt/slides/slide2.xml", second_xml)
            archive.writestr("ppt/slides/_rels/slide2.xml.rels", slide_rels)
            archive.writestr("ppt/media/image1.png", media)

    def test_xml_and_media_target_mutations_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_pptx, edited_pptx = root / "base.pptx", root / "edited.pptx"
            self.make_pptx(base_pptx)
            self.make_pptx(edited_pptx)
            ledger = sample_ledger()
            ids = [f"id:s{i}" for i in (1, 2, 3)]
            # Use a two-slide ledger/package pair for this focused package check.
            two_slides = {"slides": ledger["slides"][:2]}
            passed = deck_edit.compare_unchanged_pptx(
                str(base_pptx), str(edited_pptx), two_slides, two_slides,
                {"id:s2"}, ids[:2], ids[:2])
            self.assertEqual(passed["status"], "pass", passed)

            self.make_pptx(edited_pptx, media=b"image-v2")
            media_changed = deck_edit.compare_unchanged_pptx(
                str(base_pptx), str(edited_pptx), two_slides, two_slides,
                {"id:s2"}, ids[:2], ids[:2])
            self.assertEqual(media_changed["status"], "fail")
            self.assertTrue(any(e["code"] == "unedited_slide_relationship_changed"
                                for e in media_changed["errors"]))

            self.make_pptx(edited_pptx, second_xml=b"<slide>mutated</slide>")
            xml_changed = deck_edit.compare_unchanged_pptx(
                str(base_pptx), str(edited_pptx), two_slides, two_slides,
                {"id:s2"}, ids[:2], ids[:2])
            self.assertEqual(xml_changed["status"], "fail")
            self.assertTrue(any(e["code"] == "unedited_slide_xml_changed"
                                for e in xml_changed["errors"]))


class CommandTests(unittest.TestCase):
    def test_unsupported_op_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_path = root / "base.json"
            out_path = root / "out.json"
            changes_path = root / "changes.json"
            base_path.write_text(json.dumps(sample_ledger()), encoding="utf-8")
            edits_path = root / "edits.json"
            edits_path.write_text(json.dumps({
                "base_ledger": str(base_path), "out_ledger": str(out_path),
                "changes_out": str(changes_path),
                "ops": [{"op": "rotate", "slide": 2}]}), encoding="utf-8")
            run = subprocess.run([sys.executable, str(SCRIPT_DIR / "deck_edit.py"), "apply",
                                  "--edits", str(edits_path)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn("unsupported_operation", run.stderr)
            self.assertFalse(out_path.exists())
            payload = json.loads(changes_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["error_code"], "unsupported_operation")
            self.assertEqual(payload["status"], "error")

    def test_valid_real_edit_passes_and_deep_check_is_explicitly_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = sample_ledger()
            # The standard validator requires exactly one title role and sourced notes/bullets.
            base_path = root / "base.json"
            out_path = root / "out.json"
            changes_path = root / "changes.json"
            validation_path = root / "validation.json"
            base_path.write_text(json.dumps(base), encoding="utf-8")
            (root / "figure.png").write_bytes(b"validator presence fixture")
            edits_path = root / "edits.json"
            edits_path.write_text(json.dumps({
                "base_ledger": str(base_path), "out_ledger": str(out_path),
                "changes_out": str(changes_path),
                "ops": [{"op": "rewrite", "slide": 2, "title": "Evidence revised"}]
            }), encoding="utf-8")
            run = subprocess.run([
                sys.executable, str(SCRIPT_DIR / "deck_edit.py"), "apply",
                "--edits", str(edits_path), "--assets", str(root),
                "--skill-dir", str(SCRIPT_DIR.parent), "--report", str(validation_path)
            ], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            result = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(result["slides"][1]["title"], "Evidence revised")
            report = json.loads(changes_path.read_text(encoding="utf-8"))
            self.assertTrue(report["edit_invariants"]["valid"])
            self.assertEqual(report["pptx_deep_check"]["status"], "unavailable")
            self.assertIn("required", report["pptx_deep_check"]["unavailable_reason"])
            self.assertEqual(report["ops"][0]["edited_slide_ids"], ["id:s2"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
