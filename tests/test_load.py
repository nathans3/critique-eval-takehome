"""Loading must survive messy critic output and say what it repaired."""
from __future__ import annotations

import copy
import os
import unittest

from critique_eval.load import DataQuality, check_quotes, load_labels, load_prompt_runs, screen_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")


class RealDataLoads(unittest.TestCase):
    def test_given_runs_load_cleanly(self):
        dq = DataQuality()
        labels = load_labels(os.path.join(ROOT, "labels"), dq)
        a = load_prompt_runs(os.path.join(ROOT, "runs", "a"), labels, dq, os.path.join(ROOT, "prompts"))
        b = load_prompt_runs(os.path.join(ROOT, "runs", "b"), labels, dq, os.path.join(ROOT, "prompts"))
        self.assertEqual((a.cap, b.cap), (6, 10))
        self.assertEqual(sum(len(a.findings(r)) for r in a.run_ids()), 600)
        self.assertEqual(sum(len(b.findings(r)) for r in b.run_ids()), 954)
        self.assertEqual(sum(len(s.issues) for s in labels.screens.values()), 51)
        self.assertEqual(len(labels.reviews), 120)
        self.assertEqual(dq.items, [])
        for pr in (a, b):                                # every quoted on-screen text exists
            check_quotes(pr, os.path.join(ROOT, "screens"), dq)
        self.assertEqual(dq.items, [])

    def test_quote_not_on_screen_is_flagged(self):
        dq = DataQuality()
        labels = load_labels(os.path.join(ROOT, "labels"), dq)
        a = load_prompt_runs(os.path.join(ROOT, "runs", "a"), labels, dq)
        f = copy.copy(a.runs[1]["s01"][0])
        f.element = 'the "Delete workspace" button and the "Export..." button'
        a.runs = {1: {"s01": [f]}}
        check_quotes(a, os.path.join(ROOT, "screens"), dq)
        self.assertEqual([(c, w) for c, w, _ in dq.items], [("quote_not_on_screen", f.finding_id)])
        self.assertIn('"delete workspace"', dq.items[0][2])

    def test_screen_text_reads_text_and_attributes(self):
        html = '<style>.x{}</style><p>Hello &amp; welcome</p><input placeholder="Search invoices">'
        self.assertEqual(screen_text(html), "hello & welcome search invoices")


class MessyRunsLoad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dq = DataQuality()
        cls.labels = load_labels(os.path.join(ROOT, "labels"), cls.dq)
        cls.c = load_prompt_runs(os.path.join(FIX, "messy_c"), cls.labels, cls.dq,
                                 os.path.join(FIX, "prompts"))
        cls.s01 = {f.finding_id: f for f in cls.c.runs[1]["s01"]}

    def test_priority_and_category_normalised(self):
        self.assertEqual(self.s01["c1-s01-1"].priority, "P0")        # "p0 "
        self.assertEqual(self.s01["c1-s01-2"].priority, "hygiene")   # "Hygiene"
        self.assertEqual(self.s01["c1-s01-3"].priority, "unknown")   # "urgent"
        self.assertEqual(self.s01["c1-s01-2"].category, "other")     # "layout"

    def test_bad_bboxes_become_null(self):
        self.assertIsNone(self.s01["c1-s01-1"].bbox)                  # null
        self.assertIsNone(self.s01["c1-s01-3"].bbox)                  # 3 numbers
        self.assertEqual(self.s01["c1-s01-2"].bbox, (844, 115, 272, 119))

    def test_ids_repaired_and_non_objects_skipped(self):
        ids = [f.finding_id for f in self.c.runs[1]["s01"]]
        self.assertEqual(len(ids), 5)                                 # the string entry is skipped
        self.assertEqual(len(set(ids)), 5)                            # duplicate id renamed
        self.assertIn("messy_c1-s01-6", ids)                          # missing id synthesised
        self.assertEqual([f.rank for f in self.c.runs[1]["s01"]], [1, 2, 3, 4, 6])

    def test_missing_and_broken_screens_are_not_zero_findings(self):
        self.assertIsNone(self.c.runs[1]["s02"])                      # unparseable JSON
        self.assertIsNone(self.c.runs[1]["s03"])                      # no file
        self.assertEqual(self.c.runs[1]["s16"], [])                   # genuinely empty
        self.assertIsNone(self.c.runs[2]["s16"])

    def test_every_repair_is_logged(self):
        counts = self.dq.counts()
        for code in ("priority_normalised", "priority_unknown", "category_unknown", "bbox_null",
                     "bbox_invalid", "bbox_out_of_bounds", "finding_id_duplicate",
                     "finding_id_missing", "finding_unparseable", "field_missing",
                     "metadata_mismatch", "file_unparseable", "screen_missing",
                     "unknown_screen", "over_cap"):
            self.assertGreater(counts[code], 0, code)


if __name__ == "__main__":
    unittest.main()
