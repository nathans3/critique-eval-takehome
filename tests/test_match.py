"""The planted-issue matcher is the part of the evaluation we'd least want to get wrong:
every recall number depends on it whenever a prompt has no hand-labelled answer key (prompt
C next week). These tests pin it to the answer key (answer_key/gold_links.json): the run-1
lists it was tuned on, a held-out sample and 136 blind lists it was never tuned on, and the
specific traps found in the data."""
from __future__ import annotations

import os
import unittest

from critique_eval import geometry as geo
from critique_eval.gold import compare, load_gold, pool
from critique_eval.load import DataQuality, Finding, load_labels, load_prompt_runs
from critique_eval.match import Matcher
from critique_eval.text import element_keys, has_phrase, norm, truncation_hit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")


def _setup():
    dq = DataQuality()
    labels = load_labels(os.path.join(ROOT, "labels"), dq)
    runs = {p: load_prompt_runs(os.path.join(ROOT, "runs", p), labels, dq) for p in "ab"}
    matcher = Matcher(os.path.join(ROOT, "config", "kinds.json"))
    return labels, runs, matcher


LABELS, RUNS, MATCHER = _setup()
FINDINGS = {f.finding_id: f for pr in RUNS.values() for r in pr.run_ids() for f in pr.findings(r)}


def matches_of(fid):
    f = FINDINGS[fid]
    return {m.issue_id: m.tier for m in MATCHER.match_all(f, LABELS.screens[f.screen])}


GOLD = load_gold(os.path.join(ROOT, "answer_key", "gold_links.json"))
AGREEMENT = compare(GOLD, list(RUNS.values()), LABELS, MATCHER)


class AnswerKeyAgreement(unittest.TestCase):
    """The matcher against the hand-labelled answer key, split by how each list was labelled."""

    def test_tuned_run1(self):
        # The matcher was built on these lists, so this only shows it still fits them.
        for p in "ab":
            a = pool(AGREEMENT, p, ("tuned",))
            self.assertEqual((a.lists, a.misses, a.extras), (18, [], []), p)
        # Known, explained disagreement: b1-s13-3 says the pricing cards "differ in top
        # offset" without naming the Pro card. The key says partial; the matcher sees the
        # word "Pro" in its element list plus "offset" and says strong.
        self.assertEqual(pool(AGREEMENT, "b", ("tuned",)).tier_diffs,
                         [("s13-p2", "b1-s13-3", "partial", "strong")])

    def test_heldout_sample(self):
        # Known error found on the held-out sample and deliberately not tuned away:
        # b3-s01-5 (the "Recent transactions" title "sits at a different offset") is next
        # to the Outstanding card, so it earns a partial s01-p2 link.
        a, b = pool(AGREEMENT, "a", ("heldout",)), pool(AGREEMENT, "b", ("heldout",))
        self.assertEqual((a.misses, a.extras, b.misses), ([], [], []))
        self.assertEqual(b.extras, [("s01-p2", "b3-s01-5", "partial")])

    def test_blind_lists_both_prompts(self):
        # 136 lists labelled without seeing the matcher's output. Thresholds sit just under
        # the measured values (A 97.8%/96.8%, B 96.8%/93.3%); a matcher change that drops
        # below them needs a look at results/summary.md, not a new threshold.
        for p in "ab":
            a = pool(AGREEMENT, p)
            self.assertEqual(a.lists, 72, p)
            self.assertGreaterEqual(a.recall, 0.95, p)
            self.assertGreaterEqual(a.precision, 0.92, p)
            self.assertGreaterEqual(a.detection_agreement, 0.97, p)

    def test_matcher_does_not_favour_either_prompt(self):
        # The quantity the metrics use is strict detection per (list, problem). If the
        # matcher's errors leaned toward one prompt, the comparison would inherit them.
        net = {p: pool(AGREEMENT, p).found_matcher_only - pool(AGREEMENT, p).found_gold_only for p in "ab"}
        self.assertLessEqual(abs(net["a"] - net["b"]), 6, net)


class Traps(unittest.TestCase):
    """Each case is a way a simpler matcher gets the answer wrong."""

    def test_truncated_label_still_matches(self):
        self.assertEqual(matches_of("a1-s02-1"), {"s02-p2": "strong"})       # "Partiall..."
        self.assertEqual(matches_of("a1-s13-2"), {"s13-p4": "strong"})       # "Unlimit..."

    def test_right_text_with_bad_bbox_matches(self):
        f = FINDINGS["a1-s10-1"]
        issue = LABELS.screens["s10"].issues[1]
        self.assertLess(geo.iou(f.bbox, issue.bbox), 0.05)
        self.assertEqual(matches_of("a1-s10-1"), {"s10-p2": "strong"})

    def test_right_element_wrong_problem_does_not_match(self):
        self.assertEqual(matches_of("a1-s08-4"), {})                          # "Skip for now" too heavy
        self.assertEqual(matches_of("b1-s18-4"), {})                          # minus button, no remove

    def test_big_box_with_other_problem_does_not_match(self):
        self.assertNotIn("s05-p2", matches_of("a1-s05-3"))                    # placeholder contrast

    def test_same_defect_different_words(self):
        self.assertEqual(matches_of("a1-s09-2"), {"s09-p2": "strong"})        # "sits 26px lower"

    def test_neighbouring_row_is_partial(self):
        self.assertEqual(matches_of("a1-s15-3"), {"s15-p1": "partial"})
        self.assertEqual(matches_of("b1-s15-3"), {"s15-p1": "partial"})       # 1px overlap

    def test_generic_word_on_another_element_does_not_match(self):
        self.assertEqual(matches_of("a1-s15-5"), {})                          # "failed build" in activity
        self.assertEqual(matches_of("a1-s01-5"), {})                          # rows beside the heading
        self.assertEqual(matches_of("b1-s11-6"), {})                          # icon "in Payment method"

    def test_buried_p0_is_still_found(self):
        f = FINDINGS["b1-s01-9"]
        self.assertEqual((f.rank, f.priority), (9, "hygiene"))
        self.assertEqual(matches_of("b1-s01-9"), {"s01-p1": "strong"})

    def test_one_finding_can_cover_two_issues(self):
        self.assertEqual(matches_of("b1-s06-3"), {"s06-p1": "strong", "s06-p2": "strong"})

    def test_null_bbox_falls_back_to_text(self):
        f = FINDINGS["a1-s02-1"]
        nulled = Finding(**dict(f.__dict__, bbox=None))
        got = MATCHER.match_all(nulled, LABELS.screens["s02"])
        self.assertEqual([(m.issue_id, m.tier) for m in got], [("s02-p2", "strong")])


class TextAndGeometry(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(norm("  \u201cFood &\u2026\u201d  body\u2011size "), '"food &..." body size')
        self.assertEqual(norm("regular-weight \u2014 Maya"), "regular weight maya")

    def test_element_keys_drop_symbols(self):
        self.assertEqual(element_keys('the "+" add button on "Heirloom tomatoes"'), ["heirloom tomatoes"])
        self.assertEqual(element_keys('the "Pick at least 3…" helper text'), ["pick at least 3"])

    def test_word_boundaries_and_prefixes(self):
        self.assertTrue(has_phrase("the due dates", "due"))
        self.assertFalse(has_phrase("overdue invoices", "due"))
        self.assertTrue(has_phrase("they compete", "compet*"))
        self.assertTrue(has_phrase("menu ⋮ here", "⋮"))

    def test_truncation(self):
        self.assertEqual(truncation_hit(norm('"Partiall..." tab'), "partially paid"), "partiall")
        self.assertEqual(truncation_hit(norm("Pro feature Unlimit..."), "unlimited preview deployments"),
                         "unlimit")
        self.assertIsNone(truncation_hit(norm("Partially paid tab"), "partially paid"))

    def test_geometry_null_safe(self):
        self.assertEqual(geo.iou(None, (0, 0, 10, 10)), 0.0)
        self.assertEqual(geo.coverage((0, 0, 10, 10), None), 0.0)
        self.assertFalse(geo.is_neighbour(None, (0, 0, 10, 10), 30))
        self.assertAlmostEqual(geo.iou((0, 0, 10, 10), (5, 0, 10, 10)), 50 / 150)
        self.assertTrue(geo.is_neighbour((0, 0, 100, 50), (0, 49, 100, 20), 30))   # 1px overlap
        self.assertFalse(geo.is_neighbour((0, 0, 100, 50), (0, 200, 100, 20), 30))


if __name__ == "__main__":
    unittest.main()
