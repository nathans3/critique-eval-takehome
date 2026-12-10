"""Give every finding exactly one label, and record where the label sources disagree.

Precedence (first that applies wins):
  1. planted          - addresses a planted issue (strong or partial match)
  2. known_rejection  - matches a rule built from known_rejections.json
  3. other            - everything else. If the designer reviewed it, their verdict is
                        kept alongside, but it is NOT used for scoring: only A run 1 was
                        reviewed, so scoring with it would treat A and B differently.

The designer review is used for two things: auditing the other sources
(label_conflicts) and estimating how many "other" findings the designer would reject
(reject_rate), which applies equally to every prompt and run.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .load import Finding, Labels, PromptRuns, Review
from .match import Match, Matcher
from .rejections import RejectionHit, RejectionRules

PLANTED, KNOWN_REJECTION, OTHER = "planted", "known_rejection", "other"


@dataclass
class Scored:
    finding: Finding
    label: str
    matches: List[Match] = field(default_factory=list)
    rejections: List[RejectionHit] = field(default_factory=list)
    review: Optional[Review] = None
    conflicts: List[str] = field(default_factory=list)
    theme: str = ""                 # set by noise.annotate
    p_reject: float = 0.0           # chance the designer rejects it (noise.annotate)
    p_source: str = ""              # designer | transfer | model

    @property
    def tier(self) -> Optional[str]:
        if not self.matches:
            return None
        return "strong" if any(m.tier == "strong" for m in self.matches) else "partial"


def classify(f: Finding, labels: Labels, matcher: Matcher, rules: RejectionRules) -> Scored:
    matches = matcher.match_all(f, labels.screens[f.screen])
    hits = rules.check(f)
    review = labels.reviews.get(f.finding_id)
    label = PLANTED if matches else KNOWN_REJECTION if hits else OTHER
    s = Scored(f, label, matches, hits, review)
    if matches and hits:
        s.conflicts.append("planted_and_known_rejection")
    if review is not None:
        if matches and review.verdict == "rejected":
            s.conflicts.append("designer_rejected_planted")
        if hits and review.verdict == "confirmed":
            s.conflicts.append("designer_confirmed_known_rejection")
    return s


def classify_all(prompts: List[PromptRuns], labels: Labels, matcher: Matcher,
                 rules: RejectionRules) -> Dict[Tuple[str, int], List[Scored]]:
    """(prompt, run) -> scored findings in screen, rank order."""
    out = {}
    for pr in prompts:
        for run in pr.run_ids():
            out[(pr.name, run)] = [classify(f, labels, matcher, rules) for f in pr.findings(run)]
    return out


def wilson(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


@dataclass
class RejectRate:
    rejected: int
    reviewed: int
    rate: float
    low: float
    high: float


def reject_rate(scored: Dict[Tuple[str, int], List[Scored]]) -> RejectRate:
    """Share of reviewed 'other' findings the designer rejected, with a Wilson 95% band."""
    reviewed = [s for rows in scored.values() for s in rows if s.label == OTHER and s.review]
    k = sum(1 for s in reviewed if s.review.verdict == "rejected")
    n = len(reviewed)
    lo, hi = wilson(k, n)
    return RejectRate(k, n, k / n if n else float("nan"), lo, hi)
