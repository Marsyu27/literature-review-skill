#!/usr/bin/env python3
"""Synthetic tests for safe --auto-fix layout repair in route_build.py.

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

import route_build as rb  # noqa: E402

FONT = "Arial, Helvetica, sans-serif"

GEO_NODE_KEYS = {"x", "y"}
GEO_EDGE_KEYS = {"_route_points", "_label_xy"}


def out_of_bounds_spec():
    """Node 'reactor' and the legend both extend outside the 400x300 canvas."""
    return {
        "canvas": {"width": 400, "height": 300},
        "nodes": [
            {"id": "reactor", "label": "Reactor", "x": -70, "y": 40, "w": 110,
             "h": 50, "step": 1, "source_id": "S1"},
            {"id": "column", "label": "Column", "x": 240, "y": 40, "w": 100,
             "h": 50, "step": 2, "source_id": "S2"},
        ],
        "edges": [{"from": "reactor", "to": "column", "medium": "material",
                   "label": "crude", "source_id": "C1"}],
        "legend": {"x": 390, "y": 280,
                   "items": [{"medium": "material", "label": "material flow"}]},
    }


def overlap_spec():
    """Two nodes overlap; auto-fix must not (and cannot safely) separate them."""
    return {
        "canvas": {"width": 400, "height": 300},
        "nodes": [
            {"id": "a", "label": "UnitA", "x": 100, "y": 100, "w": 100, "h": 50},
            {"id": "b", "label": "UnitB", "x": 120, "y": 110, "w": 100, "h": 50},
        ],
    }


def crossing_spec():
    """Straight material edge feed->product passes through unrelated 'pump'."""
    return {
        "canvas": {"width": 400, "height": 300},
        "nodes": [
            {"id": "feed", "label": "Feed", "x": 20, "y": 100, "w": 80, "h": 40},
            {"id": "pump", "label": "Pump", "x": 160, "y": 100, "w": 80, "h": 40},
            {"id": "product", "label": "Product", "x": 300, "y": 100, "w": 80,
             "h": 40},
        ],
        "edges": [{"from": "feed", "to": "product", "medium": "material",
                   "route": "straight", "source_id": "C1"}],
        "legend": {"x": 20, "y": 240,
                   "items": [{"medium": "material", "label": "material"}]},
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
    tmp = tempfile.mkdtemp(prefix="rt_autofix_")
    spec_path = os.path.join(tmp, "spec.json")
    with open(spec_path, "w", encoding="utf-8") as fh:
        json.dump(spec, fh)
    out = os.path.join(tmp, "fig.svg")
    warn = os.path.join(tmp, "warn.json")
    cmd = [sys.executable, os.path.join(SCRIPTS, "route_build.py"),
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
        _svg, warnings = rb.build_svg(repaired, FONT, auto_fix=True)
        self.assertTrue(any(isinstance(w, dict) and "auto_fix" in w
                            for w in warnings))
        self.assertEqual(strip_geometry(repaired), strip_geometry(original))

    def test_default_build_does_not_mutate_spec(self):
        spec = out_of_bounds_spec()
        snapshot = copy.deepcopy(spec)
        rb.build_svg(spec, FONT)
        self.assertEqual(spec, snapshot)


if __name__ == "__main__":
    unittest.main()
