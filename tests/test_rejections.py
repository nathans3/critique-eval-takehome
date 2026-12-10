"""Known-rejection rules: they must catch everything the designer rejected with a known
rejection note, and must not fire on findings the designer accepted (except the two
cases where the designer's verdict contradicts their own rejection list)."""
from __future__ import annotations

import os
import unittest

from critique_eval.load import DataQuality, Finding, load_labels, load_prompt_runs
from critique_eval.rejections import RejectionRules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DQ = DataQuality()
LABELS = load_labels(os.path.join(ROOT, "labels"), DQ)
RUNS = {p: load_prompt_runs(os.path.join(ROOT, "runs", p), LABELS, DQ) for p in "ab"}
RULES = RejectionRules(os.path.join(ROOT, "config", "rejection_rules.json"), LABELS.rejections, DQ)
FINDINGS = {f.finding_id: f for pr in RUNS.values() for r in pr.run_ids() for f in pr.findings(r)}

# The designer's review notes quote the known-rejection wording; map each to its rule.
NOTE_TO_RULE = {
    "The pale bars": "kr-10", "Empty space is fine": "kr-12", "The colour blocks": "kr-11",
    "Carousel dots": "kr-06", "Small uppercase": "kr-13", "Bold, italic": "kr-07",
}


def rules_for(fid):
    return {h.rule_id for h in RULES.check(FINDINGS[fid])}


class DesignerAgreement(unittest.TestCase):
    def test_every_rule_has_a_rejection_and_vice_versa(self):
        self.assertEqual(DQ.counts(), {})

    def test_catches_all_designer_known_rejection_notes(self):
        expected = {}
        for fid, review in LABELS.reviews.items():
            for prefix, rule in NOTE_TO_RULE.items():
                if review.note and review.note.startswith(prefix):
                    expected[fid] = rule
        self.assertEqual(len(expected), 14)
        missed = {fid: rule for fid, rule in expected.items() if rule not in rules_for(fid)}
        self.assertEqual(missed, {})

    def test_fires_on_confirmed_findings_only_where_designer_contradicts_the_list(self):
        fired_on_confirmed = {fid for fid, r in LABELS.reviews.items()
                              if r.verdict == "confirmed" and rules_for(fid)}
        # a1-s01-6 asks to fill empty space (kr-12); a1-s17-5 flags pale bottom-nav
        # labels and carousel dots (kr-09, kr-06). Both confirmed anyway: label conflicts.
        self.assertEqual(fired_on_confirmed, {"a1-s01-6", "a1-s17-5"})


class Scope(unittest.TestCase):
    """The rule is about what the designer refused, not every mention of the element."""

    def test_empty_area_complaining_about_pagination(self):
        self.assertEqual(rules_for("a1-s02-6"), set())

    def test_empty_space_inside_a_card(self):
        self.assertEqual(rules_for("a1-s03-4"), set())

    def test_kebab_hit_area(self):
        self.assertEqual(rules_for("a1-s04-5"), set())      # size, not meaning: designer confirmed

    def test_word_label_is_not_a_request_for_a_label(self):
        self.assertEqual(rules_for("a5-s12-3"), set())      # "the Saved label sits tight"

    def test_password_dots_are_not_an_overflow_menu(self):
        self.assertEqual(rules_for("b2-s16-1"), set())

    def test_desktop_tabs_are_not_the_bottom_tab_bar(self):
        self.assertEqual(rules_for("a3-s10-6"), set())

    def test_profile_avatar_is_not_a_collaborator_avatar(self):
        self.assertEqual(rules_for("a2-s08-6"), set())

    def test_pale_bars_only_on_s01(self):
        f = FINDINGS["b1-s01-1"]
        self.assertEqual(rules_for("b1-s01-1"), {"kr-10"})
        moved = Finding(**dict(f.__dict__, screen="s14"))
        self.assertEqual([h.rule_id for h in RULES.check(moved)], [])

    def test_b_icon_clarity_findings_are_caught(self):
        self.assertIn("kr-01", rules_for("b1-s12-9"))                # hamburger
        self.assertEqual(rules_for("b1-s12-2"), {"kr-03"})            # share icon
        self.assertEqual(rules_for("b1-s17-4"), {"kr-04"})            # heart
        self.assertEqual(rules_for("b1-s12-4"), {"kr-08"})            # collaborator avatars


class Config(unittest.TestCase):
    def test_rejection_without_rule_is_reported(self):
        dq = DataQuality()
        RejectionRules(os.path.join(ROOT, "config", "rejection_rules.json"),
                       LABELS.rejections + [{"rejection_id": "kr-99"}], dq)
        self.assertEqual(dq.counts(), {"rejection_without_rule": 1})


if __name__ == "__main__":
    unittest.main()
