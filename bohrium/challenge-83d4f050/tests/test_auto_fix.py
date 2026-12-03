#!/usr/bin/env python3
"""Synthetic tests for safe --auto-fix layout repair in pathway_build.py.

Run: python3 -m unittest discover -s tests -v   (from the submission/ directory)
or:  python3 tests/test_auto_fix.py
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
sys.path.insert(0, SCRIPTS)

import pathway_build as pb  # noqa: E402

FONT = "Arial, Helvetica, sans-serif"

# geometry-only keys auto-fix may touch; everything else is scientific content
GEO_NODE_KEYS = {"x", "y"}
GEO_EDGE_KEYS = {"_route_points", "_label_xy"}
GEO_TOP_KEYS = {}


def out_of_bounds_spec():
    """Node 'a' and the legend both extend outside the 400x300 canvas."""
    return {
        "canvas": {"width": 400, "height": 300},
        "nodes": [
            {"id": "a", "label": "KinA", "x": -60, "y": 40, "w": 100, "h": 40,
             "entity_class": "protein", "source_id": "E1"},
            {"id": "b", "label": "KinB", "x": 250, "y": 40, "w": 100, "h": 40,
             "entity_class": "protein", "source_id": "E2"},
        ],
        "edges": [{"from": "a", "to": "b", "kind": "flow", "label": "signal",
                   "source_id": "R1"}],
        "legend": {"x": 380, "y": 250, "title": "Legend",
                   "items": [{"kind": "flow", "label": "flow of stuff"}]},
    }


def overlap_spec():
    """Two nodes overlap; auto-fix must not (and cannot safely) separate them."""
    return {
        "canvas": {"width": 400, "height": 300},
        "nodes": [
            {"id": "a", "label": "KinA", "x": 100, "y": 100, "w": 100, "h": 50},
            {"id": "b", "label": "KinB", "x": 120, "y": 110, "w": 100, "h": 50},
        ],
    }


def crossing_spec():
    """Straight flow edge a->b passes through the unrelated node 'mid'."""
    return {
        "canvas": {"width": 400, "height": 300},
        "nodes": [
            {"id": "a", "label": "KinA", "x": 20, "y": 100, "w": 80, "h": 40},
            {"id": "mid", "label": "Mid", "x": 160, "y": 100, "w": 80, "h": 40},
            {"id": "b", "label": "KinB", "x": 300, "y": 100, "w": 80, "h": 40},
        ],
        "edges": [{"from": "a", "to": "b", "kind": "flow", "source_id": "R1"}],
    }


def strip_geometry(spec):
    """Deep copy without geometry keys, leaving only scientific content."""
    s = copy.deepcopy(spec)
    for n in s.get("nodes", []):
        for k in GEO_NODE_KEYS:
            n.pop(k, None)
    for e in s.get("edges", []):
        for k in GEO_EDGE_KEYS:
            e.pop(k, None)
    for p in s.get("panels", []):
        p.pop("x", None)
        p.pop("y", None)
    if s.get("legend"):
        s["legend"].pop("x", None)
        s["legend"].pop("y", None)
    return s


def run_cli(spec, extra):
    tmp = tempfile.mkdtemp(prefix="pw_autofix_")
    spec_path = os.path.join(tmp, "spec.json")
    with open(spec_path, "w", encoding="utf-8") as fh:
        json.dump(spec, fh)
    out = os.path.join(tmp, "fig.svg")
    warn = os.path.join(tmp, "warn.json")
    cmd = [sys.executable, os.path.join(SCRIPTS, "pathway_build.py"),
           "--spec", spec_path, "--out", out, "--warnings-out", warn] + extra
    proc = subprocess.run(cmd, capture_output=True, text=True)
    report = {}
    if os.path.exists(warn):
        with open(warn, encoding="utf-8") as fh:
            report = json.load(fh)
    return proc, report


def auto_fix_entries(report):
    return [w for w in report.get("warnings", [])
            if isinstance(w, dict) and "auto_fix" in w]


class TestAutoFixCli(unittest.TestCase):
    def test_out_of_bounds_repaired_strict_exit0(self):
        proc, report = run_cli(out_of_bounds_spec(),
                               ["--auto-fix", "--strict-layout"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(report["delivery_errors"], [])
        self.assertEqual(report["layout_status"], "pass")
        fixes = auto_fix_entries(report)
        actions = {f["auto_fix"] for f in fixes}
        self.assertIn("clamp_node", actions)
        self.assertIn("clamp_legend", actions)
        for f in fixes:
            self.assertIn("before", f)
            self.assertIn("after", f)
            self.assertIn("x", f["before"])
            self.assertIn("y", f["before"])
            self.assertIn("x", f["after"])
            self.assertIn("y", f["after"])

    def test_irreparable_overlap_remains_strict2(self):
        proc, report = run_cli(overlap_spec(), ["--auto-fix", "--strict-layout"])
        self.assertEqual(proc.returncode, 2, proc.stderr)
        codes = {d["code"] for d in report["delivery_errors"]}
        self.assertIn("node_overlap", codes)

    def test_default_still_reports_issue(self):
        proc, report = run_cli(out_of_bounds_spec(), ["--strict-layout"])
        self.assertEqual(proc.returncode, 2, proc.stderr)
        codes = {d["code"] for d in report["delivery_errors"]}
        self.assertIn("canvas_out_of_bounds", codes)
        self.assertIn("legend_out_of_bounds", codes)
        self.assertEqual(auto_fix_entries(report), [])

    def test_edge_through_node_rerouted(self):
        proc, report = run_cli(crossing_spec(), ["--auto-fix", "--strict-layout"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(report["delivery_errors"], [])
        fixes = auto_fix_entries(report)
        self.assertIn("reroute_edge", {f["auto_fix"] for f in fixes})
        reroute = next(f for f in fixes if f["auto_fix"] == "reroute_edge")
        self.assertGreater(len(reroute["after"]), 2)  # gained detour waypoints


class TestContentUnchanged(unittest.TestCase):
    def test_content_fields_unchanged(self):
        original = out_of_bounds_spec()
        repaired = copy.deepcopy(original)
        _svg, warnings = pb.build_svg(repaired, FONT, auto_fix=True)
        self.assertTrue(any(isinstance(w, dict) and "auto_fix" in w
                            for w in warnings))
        self.assertEqual(strip_geometry(repaired), strip_geometry(original))

    def test_default_build_does_not_mutate_spec(self):
        spec = out_of_bounds_spec()
        snapshot = copy.deepcopy(spec)
        pb.build_svg(spec, FONT)
        self.assertEqual(spec, snapshot)


if __name__ == "__main__":
    unittest.main()
