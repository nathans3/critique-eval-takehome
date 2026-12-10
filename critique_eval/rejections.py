"""Flag findings that match something the designer has said is NOT a problem.

labels/known_rejections.json holds the designer's words; config/rejection_rules.json
turns each one into a small rule (see the "_doc" there). Rules are data so a new
rejection can be added without touching code, plus a test case in
tests/test_rejections.py.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, List

from .load import DataQuality, Finding
from .text import first_phrase, norm


@dataclass
class RejectionHit:
    rule_id: str
    evidence: List[str]


class RejectionRules:
    def __init__(self, rules_path: str, known_rejections: List[dict], dq: DataQuality, drop=()):
        """drop: rule ids to leave out (for robustness checks)."""
        with open(rules_path, encoding="utf-8") as fh:
            self.rules = [r for r in json.load(fh)["rules"] if r["id"] not in drop]
        self._memo: Dict[tuple, List[RejectionHit]] = {}
        rule_ids = {r["id"] for r in self.rules}
        known_ids = {k.get("rejection_id") for k in known_rejections}
        for missing in sorted(known_ids - rule_ids - set(drop)):
            dq.add("rejection_without_rule", missing,
                   "known rejection has no rule in config/rejection_rules.json; it is not being checked")
        for orphan in sorted(rule_ids - known_ids):
            dq.add("rule_without_rejection", orphan, "rule has no entry in known_rejections.json")

    @staticmethod
    def _fields(f: Finding) -> Dict[str, str]:
        return {"element": norm(f.element),
                "text": norm(f.element + " || " + f.problem),
                "all": norm(f.element + " || " + f.problem + " || " + f.fix)}

    def check(self, f: Finding) -> List[RejectionHit]:
        key = (f.finding_id, f.screen, f.element, f.problem, f.fix)
        if key not in self._memo:
            self._memo[key] = self._check(f)
        return list(self._memo[key])

    def _check(self, f: Finding) -> List[RejectionHit]:
        fields = self._fields(f)
        hits = []
        for rule in self.rules:
            screens = rule.get("screens", "any")
            if screens != "any" and f.screen not in screens:
                continue
            if first_phrase(fields["all"], rule.get("unless", [])):
                continue
            for alternative in rule["when"]:
                evidence = []
                for cond in alternative:
                    hit = first_phrase(fields[cond["field"]], cond["any"])
                    if hit is None:
                        break
                    evidence.append(f"{cond['field']}:{hit}")
                else:
                    hits.append(RejectionHit(rule["id"], evidence))
                    break
        return hits
