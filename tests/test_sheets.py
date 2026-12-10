"""The second-labeller sheets: the right mix of cases, no answers leaked, and correct agreement maths."""
from __future__ import annotations

import csv
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout

from critique_eval import sheets


class Kappa(unittest.TestCase):
    def test_values(self):
        self.assertEqual(sheets.kappa(list("ssnn"), list("ssnn")), 1.0)
        # po = 0.75, pe = 0.5*0.25 + 0.5*0.75 = 0.5  ->  kappa = 0.5
        self.assertAlmostEqual(sheets.kappa(list("ssnn"), list("snnn")), 0.5)

    def test_answer_spellings(self):
        self.assertEqual(sheets._norm_label(" S "), "strong")
        self.assertEqual(sheets._norm_rule("KR 2"), "kr-02")
        self.assertEqual(sheets._norm_rule("none"), "none")
        self.assertIsNone(sheets._norm_label("maybe"))


class Sheets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        sheets.make(cls.dir)
        labels, runs, gold, rules, _ = sheets._load()
        cls.links = sheets._gold_links(gold, runs, labels)
        cls.rules = rules
        cls.findings = {f.finding_id: f for pr in runs for r in pr.run_ids() for f in pr.findings(r)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def _rows(self, name):
        with open(os.path.join(self.dir, name), encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def test_mix_and_no_answers(self):
        rows = self._rows(sheets.LINKS)
        tiers = [self.links.get((r["planted_id"], r["finding_id"]), "none") for r in rows]
        self.assertEqual((tiers.count("strong"), tiers.count("partial"), tiers.count("none")), (20, 10, 20))
        self.assertTrue(all(r["your_label"] == "" for r in rows))
        rej = self._rows(sheets.REJECTIONS)
        fired = [bool(self.rules.check(self.findings[r["finding_id"]])) for r in rej]
        self.assertEqual((len(rej), sum(fired)), (30, 15))

    def test_score_when_answers_equal_the_key(self):
        rows = self._rows(sheets.LINKS)
        for r in rows:
            r["your_label"] = self.links.get((r["planted_id"], r["finding_id"]), "none")
        with open(os.path.join(self.dir, sheets.LINKS), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=sheets.LINK_COLS)
            w.writeheader()
            w.writerows(rows)
        report = sheets.score(self.dir)
        self.assertIn("| answer key vs second labeller | 50/50 | 1.00 | 1.00 |", report)
        with redirect_stdout(io.StringIO()):
            kept = sheets.make(self.dir)
        self.assertEqual(kept, [os.path.join(self.dir, sheets.REJECTIONS)])   # the answered sheet is kept


if __name__ == "__main__":
    unittest.main()
