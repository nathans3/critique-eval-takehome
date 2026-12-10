"""The answer key may replace the matcher only when it is safe: it must cover every list of
both prompts (else one prompt is scored by hand and the other by the matcher, and the
matcher's errors become a difference), and it must never be applied to findings that have
changed since they were labelled."""
from __future__ import annotations

import copy
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from critique_eval.__main__ import choose_links, main
from critique_eval.gold import GoldMatcher, fingerprint, load_gold
from critique_eval.load import DataQuality, PromptRuns, load_labels, load_prompt_runs
from critique_eval.match import Matcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config")
FIX = os.path.join(ROOT, "tests", "fixtures")
DQ = DataQuality()
LABELS = load_labels(os.path.join(ROOT, "labels"), DQ)
A = load_prompt_runs(os.path.join(ROOT, "runs", "a"), LABELS, DQ)
B = load_prompt_runs(os.path.join(ROOT, "runs", "b"), LABELS, DQ)
C = load_prompt_runs(os.path.join(FIX, "messy_c"), LABELS, DataQuality())
GOLD = load_gold(os.path.join(ROOT, "answer_key", "gold_links.json"))


class CoverageRule(unittest.TestCase):
    def test_key_used_when_it_covers_both_prompts(self):
        linker, source, reason = choose_links(GOLD, [A, B], LABELS, CONFIG)
        self.assertIsInstance(linker, GoldMatcher)
        self.assertEqual(source, "answer key")
        self.assertIn("180 lists", reason)

    def test_matcher_for_both_when_one_prompt_is_unlabelled(self):
        linker, source, reason = choose_links(GOLD, [A, C], LABELS, CONFIG)
        self.assertIsInstance(linker, Matcher)
        self.assertEqual(source, "matcher")
        self.assertIn("does not cover", reason)

    def test_self_comparison_keeps_the_key(self):
        # Comparing a prompt with itself renames the copy; the key is looked up by the
        # folder the findings came from, so it still applies.
        twin = PromptRuns(name="a_2", path=A.path, cap=A.cap, runs=A.runs)
        self.assertEqual(choose_links(GOLD, [A, twin], LABELS, CONFIG)[1], "answer key")

    def test_no_key(self):
        self.assertEqual(choose_links(None, [A, B], LABELS, CONFIG)[1], "matcher")


class StaleLabels(unittest.TestCase):
    def test_changed_findings_are_not_scored_from_the_key(self):
        stale = copy.deepcopy(GOLD)
        stale.fingerprints["a3"]["s05"] = "000000000000"
        dq = DataQuality()
        self.assertEqual(stale.uncovered([A, B], LABELS, dq), ["a/run_3/s05"])
        self.assertIn("gold_stale", dq.counts())
        self.assertEqual(choose_links(stale, [A, B], LABELS, CONFIG)[1], "matcher")

    def test_fingerprint_sees_text_changes(self):
        findings = copy.deepcopy(A.runs[1]["s05"])
        before = fingerprint(findings)
        findings[0].problem += " (edited)"
        self.assertNotEqual(fingerprint(findings), before)

    def test_unknown_finding_in_key_is_caught(self):
        broken = copy.deepcopy(GOLD)
        broken.links["b2"]["s05-p1"] = {"b2-s05-99": "strong"}
        dq = DataQuality()
        self.assertEqual(broken.uncovered([B], LABELS, dq), ["b/run_2/s05"])
        self.assertIn("gold_incomplete", dq.counts())


class KeyLinks(unittest.TestCase):
    def test_gold_matcher_returns_the_keys_links(self):
        gm = GoldMatcher(GOLD)
        f = {x.finding_id: x for x in B.findings(1)}["b1-s13-3"]
        self.assertEqual([(m.issue_id, m.tier, m.evidence) for m in gm.match_all(f, LABELS.screens["s13"])],
                         [("s13-p2", "partial", ["gold"])])
        g = {x.finding_id: x for x in A.findings(2)}["a2-s13-3"]          # the adjudicated link
        self.assertEqual([m.issue_id for m in gm.match_all(g, LABELS.screens["s13"])], ["s13-p1"])

    def test_cli_no_gold_flag(self):
        with tempfile.TemporaryDirectory() as out:
            with redirect_stdout(io.StringIO()):
                main(["--no-gold", "--no-checks", "--out", out])
            with open(os.path.join(out, "summary.md"), encoding="utf-8") as fh:
                self.assertIn("Links came from the **matcher**: no answer key was given", fh.read())


if __name__ == "__main__":
    unittest.main()
