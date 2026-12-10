"""The extra analyses: exact statistics on known values, and bookkeeping that must add up to
the headline numbers (a rank profile that does not sum to the totals would be misleading)."""
from __future__ import annotations

import json
import os
import unittest

from critique_eval import analysis as an
from critique_eval.__main__ import Checks, choose_links, evaluate
from critique_eval.classify import KNOWN_REJECTION
from critique_eval.gold import load_gold
from critique_eval.load import DataQuality, load_labels, load_prompt_runs
from critique_eval.rejections import RejectionRules
from critique_eval.stats import holm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config")
with open(os.path.join(CONFIG, "eval.json"), encoding="utf-8") as fh:
    CFG = json.load(fh)
CFG_FAST = dict(CFG, bootstrap=dict(CFG["bootstrap"], iterations=300), check_iterations=300)
DQ = DataQuality()
LABELS = load_labels(os.path.join(ROOT, "labels"), DQ)
A = load_prompt_runs(os.path.join(ROOT, "runs", "a"), LABELS, DQ, prompts_dir=os.path.join(ROOT, "prompts"))
B = load_prompt_runs(os.path.join(ROOT, "runs", "b"), LABELS, DQ, prompts_dir=os.path.join(ROOT, "prompts"))
GOLD = load_gold(os.path.join(ROOT, "answer_key", "gold_links.json"))
LINKS, SOURCE, _ = choose_links(GOLD, [A, B], LABELS, CONFIG)
RULES = RejectionRules(os.path.join(CONFIG, "rejection_rules.json"), LABELS.rejections, DataQuality())


class ExactStatistics(unittest.TestCase):
    def test_fisher_known_values(self):
        # 0/5 vs 3/5: P = C(3,0)C(7,5)/C(10,5) + the equally or less likely tables = 0.1667 (R: fisher.test)
        self.assertAlmostEqual(an.fisher_exact(0, 5, 3, 5), 0.16667, places=4)
        self.assertAlmostEqual(an.fisher_exact(5, 5, 0, 5), 2 / 252, places=6)
        self.assertAlmostEqual(an.fisher_exact(3, 5, 3, 5), 1.0)
        self.assertAlmostEqual(an.fisher_exact(1, 10, 6, 10), 0.05728, places=4)

    def test_holm(self):
        adj = holm({"a": 0.01, "b": 0.04, "c": 0.03})
        self.assertAlmostEqual(adj["a"], 0.03)
        self.assertAlmostEqual(adj["c"], 0.06)     # 2 x 0.03
        self.assertAlmostEqual(adj["b"], 0.06)     # 1 x 0.04, raised to keep the order
        self.assertEqual(holm({"x": 0.6, "y": 0.7}), {"x": 1.0, "y": 1.0})

    def test_break_even(self):
        t = an.Tradeoff("toy", {"wfound": 10.0, "rej": 2.0}, {"wfound": 12.0, "rej": 6.0})
        self.assertAlmostEqual(t.break_even, 0.5)  # 2 extra points for 4 extra rejections
        self.assertIsNone(an.Tradeoff("toy", {"wfound": 10.0, "rej": 2.0}, {"wfound": 9.0, "rej": 6.0}).break_even)


class Bookkeeping(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ev = evaluate(A, B, LABELS, CFG_FAST, CONFIG, DataQuality(), LINKS, SOURCE, RULES)

    def test_rank_profile_adds_up_to_the_totals(self):
        profile = an.rank_profile(self.ev)
        for p in ("a", "b"):
            pooled = self.ev.pooled[(p, "all")]
            self.assertAlmostEqual(sum(r["n"] for r in profile[p]), pooled["findings"], places=6)
            self.assertAlmostEqual(sum(r["new"] for r in profile[p]), pooled["issues_found_strict"], places=6)
            self.assertAlmostEqual(sum(r["kr"] for r in profile[p]), pooled["kr_hits"], places=6)
            self.assertAlmostEqual(sum(r["rej"] for r in profile[p]), pooled["est_rejected"], places=6)

    def test_cumulative_ends_at_the_totals(self):
        cum = an.cumulative(self.ev, CFG)
        for p in ("a", "b"):
            last = cum[p][-1]
            self.assertAlmostEqual(last["found"], self.ev.pooled[(p, "all")]["issues_found_strict"], places=6)
            k6 = [r for r in cum[p] if r["k"] == 6][0]
            self.assertAlmostEqual(k6["found"], self.ev.pooled[(p, "@6")]["issues_found_strict"], places=6)

    def test_tradeoff_all_matches_the_criteria(self):
        t = {x.scope: x for x in an.tradeoff(self.ev, CFG)}["all"]
        self.assertAlmostEqual(t.base["recall"], self.ev.pooled[("a", "all")]["sev_recall_strict"], places=6)
        self.assertAlmostEqual(t.cand["rej"], self.ev.pooled[("b", "all")]["est_rejected"], places=6)

    def test_consistency_counts_every_problem_once(self):
        for p, k in an.consistency(self.ev).items():
            self.assertEqual(k["always"] + k["sometimes"] + k["never"], 51)

    def test_priority_matrix_counts_every_detection(self):
        pm = an.priority_matrix(self.ev)
        for p in ("a", "b"):
            n = sum(pm[p]["matrix"].values())
            self.assertAlmostEqual(n / 5, self.ev.pooled[(p, "all")]["issues_found_strict"], places=6)


class Variants(unittest.TestCase):
    def test_filter_drops_exactly_the_flagged_findings(self):
        fb = an.filtered(B, RULES, "b+filter")
        for r in B.run_ids():
            before = B.findings(r)
            after = fb.findings(r)
            flagged = [f for f in before if RULES.check(f)]
            self.assertEqual(len(after), len(before) - len(flagged))
            self.assertFalse(any(RULES.check(f) for f in after))
            for sid in {f.screen for f in after}:
                self.assertEqual([f.rank for f in after if f.screen == sid],
                                 list(range(1, sum(f.screen == sid for f in after) + 1)))
        self.assertEqual(B.findings(1)[0].rank, 1)   # the original findings are untouched
        ev = evaluate(A, fb, LABELS, CFG_FAST, CONFIG, DataQuality(), LINKS, SOURCE, RULES)
        self.assertEqual(ev.pooled[("b+filter", "all")]["kr_hits"], 0)
        self.assertFalse(any(s.label == KNOWN_REJECTION for (p, _), rows in ev.scored.items()
                             if p == "b+filter" for s in rows))


class Calibration(unittest.TestCase):
    def test_false_alarms_between_halves_of_one_prompt_stay_under_5_percent(self):
        # Not "exactly zero": one split of b (runs 1,2 vs 3,4,5) differs by 4.8 points of recall with an
        # interval that ends right at zero, so the count at 300 resamples is 0-2 depending on the seed.
        checks = Checks(A, B, LABELS, CFG_FAST, CONFIG, LINKS, SOURCE, RULES)
        cal = an.calibrate(checks.run, A, B)
        self.assertEqual((cal.splits, cal.checks), (20, 120))
        self.assertLessEqual(sum(cal.false_alarms.values()), 0.05 * cal.checks, cal.examples)
        self.assertTrue(cal.closest and cal.closest[0][0] >= 0)


if __name__ == "__main__":
    unittest.main()
