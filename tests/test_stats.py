"""The comparison must not invent differences: a prompt compared with itself (or one
half of its runs against the other half) has to come out as 'within noise', results
must be reproducible, and swapping baseline and candidate must flip the sign."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from critique_eval.__main__ import evaluate, main
from critique_eval.load import DataQuality, PromptRuns, load_labels, load_prompt_runs
from critique_eval.classify import wilson
from critique_eval.stats import aa_gap, judge, overall

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config")
with open(os.path.join(CONFIG, "eval.json"), encoding="utf-8") as fh:
    CFG = json.load(fh)
CFG_FAST = dict(CFG, bootstrap=dict(CFG["bootstrap"], iterations=1000))
DQ = DataQuality()
LABELS = load_labels(os.path.join(ROOT, "labels"), DQ)
A = load_prompt_runs(os.path.join(ROOT, "runs", "a"), LABELS, DQ, prompts_dir=os.path.join(ROOT, "prompts"))
B = load_prompt_runs(os.path.join(ROOT, "runs", "b"), LABELS, DQ, prompts_dir=os.path.join(ROOT, "prompts"))


def subset(pr: PromptRuns, name: str, runs) -> PromptRuns:
    return PromptRuns(name=name, path=pr.path, cap=pr.cap, runs={r: pr.runs[r] for r in runs})


class NoFalseDifferences(unittest.TestCase):
    def test_prompt_against_itself(self):
        ev = evaluate(A, subset(A, "a_again", A.run_ids()), LABELS, CFG_FAST, CONFIG, DataQuality())
        for r in ev.results:
            self.assertEqual(r.diff, 0.0, r.criterion.metric)
            self.assertEqual(r.verdict, "within noise")

    def test_half_of_a_against_the_other_half(self):
        for base, cand in [((1, 2), (3, 4, 5)), ((3, 4, 5), (1, 2))]:
            ev = evaluate(subset(A, "a_x", base), subset(A, "a_y", cand), LABELS, CFG_FAST, CONFIG, DataQuality())
            self.assertEqual({r.verdict for r in ev.results}, {"within noise"},
                             [(r.criterion.metric, r.ci) for r in ev.results])

    def test_swapping_flips_the_sign(self):
        ab = evaluate(A, B, LABELS, CFG_FAST, CONFIG, DataQuality())
        ba = evaluate(B, A, LABELS, CFG_FAST, CONFIG, DataQuality())
        flip = {"better": "worse", "worse": "better", "within noise": "within noise"}
        for r1, r2 in zip(ab.results, ba.results):
            self.assertAlmostEqual(r1.diff, -r2.diff)
            self.assertEqual(r2.verdict, flip[r1.verdict], r1.criterion.metric)

    def test_reproducible(self):
        e1 = evaluate(A, B, LABELS, CFG_FAST, CONFIG, DataQuality())
        e2 = evaluate(A, B, LABELS, CFG_FAST, CONFIG, DataQuality())
        self.assertEqual([r.ci for r in e1.results], [r.ci for r in e2.results])

    def test_budget_is_the_smaller_cap(self):
        ev = evaluate(A, B, LABELS, CFG_FAST, CONFIG, DataQuality())
        self.assertEqual(ev.budget, 6)
        self.assertEqual(ev.pooled[("b", "@6")]["findings"], 120)


class Helpers(unittest.TestCase):
    def test_judge(self):
        self.assertEqual(judge((0.1, 0.3), True), "better")
        self.assertEqual(judge((0.1, 0.3), False), "worse")
        self.assertEqual(judge((-0.1, 0.3), True), "within noise")
        self.assertEqual(judge((0.0, 0.3), True), "within noise")

    def test_overall(self):
        self.assertTrue(overall([]).startswith("no detectable"))

    def test_aa_gap(self):
        self.assertEqual(aa_gap([3, 7, 5]), 4)
        self.assertEqual(aa_gap([3]), 0)

    def test_wilson(self):
        lo, hi = wilson(20, 60)
        self.assertAlmostEqual(lo, 0.2273, places=3)
        self.assertAlmostEqual(hi, 0.4594, places=3)
        self.assertEqual(wilson(0, 0), (0.0, 1.0))


class EndToEnd(unittest.TestCase):
    def test_run_selection_flags(self):
        # a's runs 1,2 against a's runs 3,4,5 through the CLI: no difference, and the summary says which runs
        with tempfile.TemporaryDirectory() as out:
            with redirect_stdout(io.StringIO()) as buf:
                main(["--candidate", os.path.join(ROOT, "runs", "a"), "--baseline-runs", "1,2",
                      "--candidate-runs", "3,4,5", "--no-checks", "--out", out])
            self.assertIn("no detectable difference", buf.getvalue())
            with open(os.path.join(out, "summary.md"), encoding="utf-8") as fh:
                self.assertIn("Runs: a = 2, a_2 = 3", fh.read())
        with self.assertRaises(SystemExit):
            main(["--candidate-runs", "9", "--no-checks", "--out", out])

    def test_messy_candidate_runs_with_warnings(self):
        fixtures = os.path.join(ROOT, "tests", "fixtures")
        with tempfile.TemporaryDirectory() as out:
            with redirect_stdout(io.StringIO()):
                rc = main(["--candidate", os.path.join(fixtures, "messy_c"), "--out", out,
                           "--prompts", os.path.join(fixtures, "prompts")])
            self.assertEqual(rc, 0)
            self.assertEqual(sorted(os.listdir(out)), ["findings_scored.csv", "issue_detection.csv",
                                                       "label_conflicts.csv", "review_queue.csv", "summary.md"])
            with open(os.path.join(out, "summary.md"), encoding="utf-8") as fh:
                summary = fh.read()
            for code in ("screen_missing", "file_unparseable", "priority_unknown", "over_cap"):
                self.assertIn(code, summary)
            self.assertIn("`@4`", summary)       # budget = messy_c's cap of 4 (a's prompt file not given)
            # messy_c has no answer key, so the matcher labels both prompts.
            self.assertIn("Links came from the **matcher**: the answer key does not cover", summary)


if __name__ == "__main__":
    unittest.main()
