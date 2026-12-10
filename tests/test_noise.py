"""'Likely rejected' is the noise criterion B fails on, so its parts are pinned: how findings
get a theme, when a reviewed verdict may transfer to another finding, the shrinkage, the
leave-one-screen-out model choice, and the bookkeeping on the run the designer reviewed."""
from __future__ import annotations

import copy
import json
import os
import unittest

from critique_eval.classify import KNOWN_REJECTION, OTHER, PLANTED, Scored, classify_all
from critique_eval.gold import GoldMatcher, load_gold
from critique_eval.load import DataQuality, Review, load_labels, load_prompt_runs
from critique_eval.metrics import Table
from critique_eval.noise import Themes, annotate, fit, same_element, validate
from critique_eval.rejections import RejectionRules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DQ = DataQuality()
LABELS = load_labels(os.path.join(ROOT, "labels"), DQ)
RUNS = [load_prompt_runs(os.path.join(ROOT, "runs", p), LABELS, DQ) for p in "ab"]
RULES = RejectionRules(os.path.join(ROOT, "config", "rejection_rules.json"), LABELS.rejections, DQ)
THEMES = Themes(os.path.join(ROOT, "config", "themes.json"))
SCORED = classify_all(RUNS, LABELS, GoldMatcher(load_gold(os.path.join(ROOT, "answer_key", "gold_links.json"))),
                      RULES)
NOISE = annotate(SCORED, LABELS, THEMES, {})
BY_ID = {s.finding.finding_id: s for rows in SCORED.values() for s in rows}


class ThemeTags(unittest.TestCase):
    def test_named_examples(self):
        for fid, theme in [("a1-s17-4", "low_contrast"),       # light grey weight text
                           ("a1-s08-4", "hierarchy"),          # Skip competes with Finish
                           ("a2-s05-6", "spacing_alignment"),  # hero copy doesn't align (mentions "headline")
                           ("a3-s07-3", "affordance"),         # plain text with no button affordance
                           ("b1-s05-3", "missing_info"),       # no show/hide toggle
                           ("b1-s17-6", "low_contrast")]:      # contrast first, "not tappable" later
            self.assertEqual(THEMES.theme(BY_ID[fid].finding), theme, fid)


class SpotChecksStillApply(unittest.TestCase):
    """answer_key/spot_checks.json judged specific theme tags and transfers by hand. If a change
    to config/themes.json or the transfer rule alters them, the stored judgments no longer
    describe the tool: this fails so they get re-checked (and the report's figures updated)."""

    def test_sampled_items_unchanged(self):
        with open(os.path.join(ROOT, "answer_key", "spot_checks.json"), encoding="utf-8") as fh:
            spot = json.load(fh)
        for i in spot["themes"]["items"]:
            self.assertEqual(BY_ID[i["finding"]].theme, i["theme"], i["finding"])
        for i in spot["transfers"]["items"]:
            self.assertIn(i["source"], [g for g, _ in NOISE.transfers.get(i["finding"], [])], i["finding"])


class Transfer(unittest.TestCase):
    def test_same_screen_element_and_theme_inherits_the_verdict(self):
        s = BY_ID["b4-s16-7"]                                  # "or" divider, very faint
        self.assertEqual((s.p_source, s.p_reject), ("transfer", 1.0))
        self.assertEqual([g for g, _ in NOISE.transfers["b4-s16-7"]], ["a1-s16-4"])

    def test_same_element_different_complaint_does_not(self):
        g = BY_ID["a1-s07-3"].finding                          # sign-in link: no affordance (confirmed)
        f = copy.deepcopy(g)
        f.finding_id, f.problem = "x", "The link text is light grey with low contrast against white."
        self.assertIsNotNone(same_element(f, g, 0.5))
        self.assertNotEqual(THEMES.theme(f), THEMES.theme(g))

    def test_reviewed_and_planted_findings(self):
        self.assertEqual(BY_ID["a1-s20-2"].p_source, "designer")
        for s in BY_ID.values():
            if s.label != OTHER:
                self.assertEqual(s.p_reject, 0.0)


class Model(unittest.TestCase):
    def _reviewed(self, verdicts):
        out = []
        for i, (screen, verdict, theme) in enumerate(verdicts):
            f = copy.deepcopy(BY_ID["a1-s01-3"].finding)
            f.finding_id, f.screen = f"t{i}", screen
            s = Scored(f, OTHER, review=Review(f.finding_id, verdict, None))
            s.theme = theme
            out.append(s)
        return out

    def test_shrinkage(self):
        rows = self._reviewed([("s01", "rejected", "x")] * 2 + [("s01", "confirmed", "y")] * 8)
        m = fit("theme", rows, LABELS, prior_weight=10)
        self.assertAlmostEqual(m.overall, 0.2)
        self.assertAlmostEqual(m.rates["x"], (2 + 10 * 0.2) / 12)    # 2/2 rejected, pulled to 33%
        self.assertAlmostEqual(m.rates["y"], (0 + 10 * 0.2) / 18)

    def test_leave_one_screen_out_choice(self):
        # Measured on the review: findings on the two screens with no planted problem were
        # rejected far more often (8/11 vs 12/49). The screen-type model wins out of sample;
        # themes do no better than one flat rate.
        reviewed = [s for s in BY_ID.values() if s.label == OTHER and s.review]
        v = validate(reviewed, LABELS, 10)
        self.assertEqual(NOISE.model.kind, "screen_type")
        self.assertLess(v["screen_type"].brier, v["flat"].brier)
        self.assertGreaterEqual(v["theme"].brier, v["flat"].brier)


class Bookkeeping(unittest.TestCase):
    def test_reviewed_run_estimate_is_the_actual_count(self):
        # On A run 1 every 'other' finding was reviewed, so 'likely rejected' must equal
        # known rejections + the designer's actual rejections of 'other' findings.
        rows = SCORED[("a", 1)]
        table = Table(RUNS, SCORED, LABELS, 6, {"P0": 3, "P1": 2, "hygiene": 1})
        est = table.per_run("a", "all", 0.0)[1]["est_rejected"]
        actual = (sum(s.label == KNOWN_REJECTION for s in rows)
                  + sum(s.label == OTHER and s.review.verdict == "rejected" for s in rows))
        self.assertEqual(est, actual)
        self.assertTrue(all(s.review for s in rows if s.label == OTHER))


if __name__ == "__main__":
    unittest.main()
