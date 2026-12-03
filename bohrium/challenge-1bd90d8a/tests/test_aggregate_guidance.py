#!/usr/bin/env python3
"""Focused tests for plotting-context profiling (data_profile.py) and
aggregate data_quality reporting (chart_build.py).

Run from anywhere:  python3 -m unittest discover -s tests -v   (cwd = submission/)
All fixtures are synthetic and created in temp dirs; no case data is touched.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
DATA_PROFILE = os.path.join(SCRIPT_DIR, "data_profile.py")
CHART_BUILD = os.path.join(SCRIPT_DIR, "chart_build.py")

GROUPED_BAR_CSV = """\
dose,cell_line,response,sem
0,LineA,2.1,0.4
0,LineA,2.4,0.4
0,LineA,2.2,0.4
10,LineA,18.6,1.2
10,LineA,17.9,1.2
10,LineA,19.1,1.2
0,LineB,2.3,0.5
0,LineB,2.0,0.5
0,LineB,2.6,0.5
10,LineB,9.8,0.9
10,LineB,10.4,0.9
10,LineB,9.1,0.9
"""

XY_REPLICATES_CSV = """\
time_h,condition,level
0,treated,1.1
0,treated,1.3
0,treated,1.2
1,treated,2.2
1,treated,2.5
1,treated,2.1
2,treated,3.4
2,treated,3.1
2,treated,3.6
"""

HEATMAP_DUP_CSV = """\
gene,sample,log2fc
g1,s1,1.0
g1,s1,1.4
g1,s2,0.3
g2,s1,-0.5
g2,s2,0.8
g2,s2,0.6
"""

MISSING_CAT_CSV = """\
dose,cell_line,response
0,LineA,2.1
10,LineA,18.6
0,LineB,2.3
"""


def run_profile(tmp, csv_text, *extra):
    data = os.path.join(tmp, "table.csv")
    report = os.path.join(tmp, "report.json")
    with open(data, "w", encoding="utf-8") as fh:
        fh.write(csv_text)
    proc = subprocess.run([sys.executable, DATA_PROFILE, "--data", data,
                           "--report", report, *extra],
                          capture_output=True, text=True)
    assert proc.returncode == 0, f"data_profile failed: {proc.stderr}"
    with open(report, encoding="utf-8") as fh:
        return json.load(fh), proc


class TestDataProfilePlottingContext(unittest.TestCase):
    def test_duplicate_grouped_bar_recommends_mean_with_sem(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep, proc = run_profile(
                tmp, GROUPED_BAR_CSV,
                "--chart", "grouped_bar", "--x", "dose", "--y", "response",
                "--series", "cell_line", "--error", "sem")
            p = rep["plotting"]
            self.assertEqual(len(p["duplicates"]), 4)          # 2 series x 2 doses
            self.assertEqual(p["replicates"]["min_n"], 3)
            self.assertEqual(p["replicates"]["max_n"], 3)
            self.assertEqual(p["recommended_spec_fields"].get("aggregate"), "mean")
            self.assertIn("mean", p["figure_note"])
            self.assertIn("n=3", p["figure_note"])
            self.assertIn("SEM", p["figure_note"])
            self.assertIn("sem", p["figure_note"])
            self.assertTrue(p["error_check"]["consistent_within_duplicate_keys"])
            self.assertIn("RECOMMEND", proc.stderr)

    def test_repeated_xy_recommends_scatter_no_silent_mean(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep, _ = run_profile(tmp, XY_REPLICATES_CSV,
                                 "--chart", "line", "--x", "time_h", "--y", "level",
                                 "--series", "condition")
            p = rep["plotting"]
            self.assertEqual(len(p["duplicates"]), 3)
            rec = p["recommended_spec_fields"]
            self.assertNotIn("aggregate", rec)                 # no silent mean
            self.assertEqual(rec.get("chart"), "scatter")      # show individual points
            self.assertIn("scatter", p["recommendation_reason"])
            self.assertIn("no aggregation", (p["figure_note"] or "").lower())

    def test_heatmap_duplicate_suggests_aggregate(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep, _ = run_profile(tmp, HEATMAP_DUP_CSV,
                                 "--chart", "heatmap", "--row", "gene",
                                 "--col", "sample", "--value", "log2fc")
            p = rep["plotting"]
            self.assertEqual(len(p["duplicates"]), 2)          # g1|s1 and g2|s2
            self.assertEqual(p["recommended_spec_fields"].get("aggregate"), "mean")
            self.assertIn("Cell values show mean", p["figure_note"])
            self.assertTrue(any("duplicate_keys" in w for w in rep["warnings"]))

    def test_missing_category_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep, _ = run_profile(tmp, MISSING_CAT_CSV,
                                 "--chart", "grouped_bar", "--x", "dose", "--y", "response",
                                 "--series", "cell_line",
                                 "--expected-categories", "0,10,100")
            p = rep["plotting"]
            self.assertEqual(p["expected_categories_missing"], ["100"])
            gaps = {(g["series"], g["missing_category"]) for g in p["series_category_gaps"]}
            self.assertIn(("LineB", "10"), gaps)               # series gap inside data
            self.assertTrue(any("missing_category" in w for w in rep["warnings"]))
            self.assertTrue(any("series gaps" in w for w in rep["warnings"]))


class TestChartBuildDataQuality(unittest.TestCase):
    def _spec(self, tmp, aggregate_marker):
        spec = {"figure": {"style": "default"},
                "panels": [{"chart": "grouped_bar", "data": "table.csv",
                            "x": "dose", "y": "response", "series": "cell_line",
                            "error": "sem"}]}
        if aggregate_marker:
            spec["panels"][0]["aggregate"] = aggregate_marker
        path = os.path.join(tmp, "spec.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(spec, fh)
        return path

    def test_mapping_includes_figure_note_and_replicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "table.csv"), "w", encoding="utf-8") as fh:
                fh.write(GROUPED_BAR_CSV)
            spec = self._spec(tmp, "mean")
            out = os.path.join(tmp, "fig")
            proc = subprocess.run([sys.executable, CHART_BUILD, "--spec", spec,
                                   "--data-dir", tmp, "--out-prefix", out],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out + ".mapping.json", encoding="utf-8") as fh:
                mapping = json.load(fh)
            dq = mapping["panels"][0]["data_quality"]
            self.assertEqual(dq["aggregate"], "mean")
            self.assertEqual(dq["replicates"]["min_n"], 3)
            self.assertEqual(dq["replicates"]["max_n"], 3)
            self.assertEqual(dq["replicates"]["n_keys"], 4)
            note = dq["figure_note"]
            self.assertIn("mean", note)
            self.assertIn("n=3", note)
            self.assertIn("sem", note)

    def test_duplicate_keys_default_to_mean_no_deadlock(self):
        # The 12-02 build hard-failed any panel with duplicate keys unless
        # 'aggregate' was declared, which deadlocked real fixed cases on the
        # first build.  The faithful default now aggregates with 'mean', keeps
        # every source row, and records it -- it must NOT hard-fail, and must
        # NOT silently drop replicates (the pre-12-02 baseline bug).
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "table.csv"), "w", encoding="utf-8") as fh:
                fh.write(GROUPED_BAR_CSV)
            spec = self._spec(tmp, None)
            out = os.path.join(tmp, "fig")
            proc = subprocess.run([sys.executable, CHART_BUILD, "--spec", spec,
                                   "--data-dir", tmp, "--out-prefix", out],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out + ".mapping.json", encoding="utf-8") as fh:
                mapping = json.load(fh)
            dq = mapping["panels"][0]["data_quality"]
            self.assertEqual(dq["aggregate"], "mean")
            # GROUPED_BAR_CSV has 12 data rows; all must be retained, not just
            # the 4 aggregate keys -- guarding against silent first-row drop.
            plotted = sum(len(s["data_rows"]) for s in mapping["panels"][0]["series"])
            self.assertEqual(plotted, 12)
            self.assertTrue(any("default method 'mean'" in w for w in mapping["warnings"]))

    def test_differing_error_column_no_deadlock(self):
        # Replicate rows whose per-row error values differ previously made
        # EVERY aggregation method hard-fail -- an unbreakable deadlock.  Now the
        # conservative maximum is plotted and the reconciliation is recorded.
        csv_text = "dose,cell_line,response,sem\n" \
                   "0,A,1.0,0.1\n0,A,1.2,0.3\n10,A,2.0,0.2\n10,A,2.4,0.5\n"
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "table.csv"), "w", encoding="utf-8") as fh:
                fh.write(csv_text)
            spec = self._spec(tmp, "mean")
            out = os.path.join(tmp, "fig")
            proc = subprocess.run([sys.executable, CHART_BUILD, "--spec", spec,
                                   "--data-dir", tmp, "--out-prefix", out],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out + ".mapping.json", encoding="utf-8") as fh:
                mapping = json.load(fh)
            dq = mapping["panels"][0]["data_quality"]
            self.assertIn("error_reconciliation", dq)
            self.assertEqual(dq["error_reconciliation"]["groups"]["A|0"], [0.1, 0.3])
            self.assertTrue(any("conservative maximum" in w for w in mapping["warnings"]))


if __name__ == "__main__":
    unittest.main()
