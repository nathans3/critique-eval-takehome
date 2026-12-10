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


class SavedBySpreadsheetApps(unittest.TestCase):
    """The sheets will be filled in Excel or Numbers, which may save them with a byte-order
    mark, a legacy encoding or semicolons. The answers must still be read."""

    def test_excel_style_save_scores_the_same(self):
        d = tempfile.mkdtemp()
        try:
            with redirect_stdout(io.StringIO()):
                sheets.make(d)
            labels, runs, gold, rules, _ = sheets._load()
            links = sheets._gold_links(gold, runs, labels)
            findings = {f.finding_id: f for pr in runs for r in pr.run_ids() for f in pr.findings(r)}
            rows = sheets._read_rows(os.path.join(d, sheets.LINKS))
            for i, r in enumerate(rows):
                r["your_label"] = "" if i == 0 else links.get((r["planted_id"], r["finding_id"]), "none")[0].upper()
            rej = sheets._read_rows(os.path.join(d, sheets.REJECTIONS))
            for r in rej:
                hits = rules.check(findings[r["finding_id"]])
                r["your_rule"] = str(int(hits[0].rule_id[3:])) if hits else "none"
            for name, cols, data in ((sheets.LINKS, sheets.LINK_COLS, rows), (sheets.REJECTIONS, sheets.REJ_COLS, rej)):
                buf = io.StringIO()
                w = csv.DictWriter(buf, fieldnames=cols, delimiter=";")
                w.writeheader()
                w.writerows(data)
                with open(os.path.join(d, name), "wb") as fh:             # BOM-less legacy encoding
                    fh.write(buf.getvalue().encode("cp1252", errors="replace"))
            report = sheets.score(d)
            self.assertIn("| answer key vs second labeller | 49/49 | 1.00 | 1.00 |", report)
            self.assertIn("left blank: L01", report)
            self.assertNotIn("unreadable", report)
            self.assertIn("Known rejections (30 findings answered", report)
        finally:
            shutil.rmtree(d)

    def test_utf8_with_byte_order_mark(self):
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, "x.csv")
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write("item,your_label\nL01,s\n")
            self.assertEqual(sheets._read_rows(path), [{"item": "L01", "your_label": "s"}])
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
