"""The hand-checked answer key (answer_key/gold_links.json), and how well the matcher agrees with it.

The answer key says, for every planted issue in every list (prompt x run x screen), which
findings address it, strong or partial. It is our judgment, not the designer's.

Two uses:
  1. Scoring. When the key covers EVERY list of BOTH prompts being compared, the key's links
     replace the matcher's (GoldMatcher). If it covers only some lists, the matcher is used for
     both prompts: mixing hand labels for one prompt with matcher labels for the other would
     build the matcher's errors into the difference.
  2. Measuring the matcher. Lists labelled without seeing the matcher's output ('heldout',
     'blind') give an honest estimate of its precision and recall, per prompt.

Each list carries a fingerprint of its findings' text. If the runs are regenerated, the
fingerprints stop matching and those lists stop counting as covered, so stale labels are
never applied to new findings.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .load import DataQuality, Finding, Labels, PromptRuns, Screen
from .match import Match

INDEPENDENT = ("heldout", "blind")      # sources labelled without seeing the matcher's output


def list_key(prompt: str, run: int) -> str:
    return f"{prompt}{run}"


def data_name(pr: PromptRuns) -> str:
    """The prompt's name as its findings were loaded (survives renaming for self-comparison)."""
    return os.path.basename(pr.path.rstrip("/"))


def fingerprint(findings: List[Finding]) -> str:
    h = hashlib.sha1()
    for f in findings:
        h.update(f"{f.finding_id}\x1f{f.element}\x1f{f.problem}\x1e".encode("utf-8"))
    return h.hexdigest()[:12]


@dataclass
class Gold:
    path: str
    sources: Dict[str, Dict[str, str]]                 # list key -> screen -> tuned|heldout|blind
    fingerprints: Dict[str, Dict[str, str]]            # list key -> screen -> fingerprint
    links: Dict[str, Dict[str, Dict[str, str]]]        # list key -> issue -> {finding_id: tier}
    notes: Dict[str, str] = field(default_factory=dict)
    adjudicated: List[dict] = field(default_factory=list)   # labels changed after comparing with the matcher

    def source(self, prompt: str, run: int, screen: str) -> Optional[str]:
        return self.sources.get(list_key(prompt, run), {}).get(screen)

    def list_links(self, prompt: str, run: int, screen: Screen) -> Dict[str, Dict[str, str]]:
        issues = self.links.get(list_key(prompt, run), {})
        return {i.issue_id: issues.get(i.issue_id, {}) for i in screen.issues}

    def uncovered(self, prompts: List[PromptRuns], labels: Labels,
                  dq: Optional[DataQuality] = None) -> List[str]:
        """Lists that need a label but have none, or whose findings changed since labelling."""
        out = []
        for pr in prompts:
            name = data_name(pr)
            for run in pr.run_ids():
                for sid, findings in pr.runs[run].items():
                    screen = labels.screens[sid]
                    if findings is None or not screen.issues:
                        continue                    # missing output, or nothing planted to find
                    where = f"{pr.name}/run_{run}/{sid}"
                    if self.source(name, run, sid) is None:
                        out.append(where)
                        continue
                    want = self.fingerprints.get(list_key(name, run), {}).get(sid)
                    if want != fingerprint(findings):
                        out.append(where)
                        if dq is not None:
                            dq.add("gold_stale", where, "findings changed since the answer key was written; "
                                   "the key is not used for this list")
                        continue
                    ids = {f.finding_id for f in findings}
                    keyed = self.links.get(list_key(name, run), {})
                    if any(i.issue_id not in keyed for i in screen.issues) or any(
                            fid not in ids for i in screen.issues for fid in keyed.get(i.issue_id, {})):
                        out.append(where)
                        if dq is not None:
                            dq.add("gold_incomplete", where, "answer key misses an issue or names an unknown finding")
        return out


def load_gold(path: str) -> Optional[Gold]:
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    return Gold(path, doc.get("sources", {}), doc.get("fingerprints", {}), doc["matches"], doc.get("notes", {}),
                doc.get("adjudicated", []))


class GoldMatcher:
    """Drop-in replacement for Matcher.match_all that answers from the answer key."""

    def __init__(self, gold: Gold):
        self._gold = gold

    def match_all(self, f: Finding, screen: Screen) -> List[Match]:
        links = self._gold.list_links(f.prompt, f.run, screen)
        return [Match(iid, d[f.finding_id], ["gold"]) for iid, d in links.items() if f.finding_id in d]


# -- matcher vs answer key -----------------------------------------------------------------

@dataclass
class Agreement:
    """Matcher vs answer key on one prompt's lists from one label source."""
    lists: int = 0
    gold_links: int = 0
    matcher_links: int = 0
    both: int = 0                      # same (issue, finding) pair, any tier
    same_tier: int = 0
    cells: int = 0                     # list x issue
    found_both: int = 0                # strict (strong) detection, the quantity the metrics use
    found_gold_only: int = 0
    found_matcher_only: int = 0
    misses: List[Tuple[str, str, str]] = field(default_factory=list)     # (issue, finding, gold tier)
    extras: List[Tuple[str, str, str]] = field(default_factory=list)     # (issue, finding, matcher tier)
    tier_diffs: List[Tuple[str, str, str, str]] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.both / self.gold_links if self.gold_links else 1.0

    @property
    def precision(self) -> float:
        return self.both / self.matcher_links if self.matcher_links else 1.0

    @property
    def detection_agreement(self) -> float:
        return 1 - (self.found_gold_only + self.found_matcher_only) / self.cells if self.cells else 1.0


def compare(gold: Gold, prompts: List[PromptRuns], labels: Labels, matcher) -> Dict[Tuple[str, str], Agreement]:
    """(prompt name, source) -> Agreement, over every list the key covers."""
    out: Dict[Tuple[str, str], Agreement] = {}
    for pr in prompts:
        name = data_name(pr)
        for run in pr.run_ids():
            for sid, findings in sorted(pr.runs[run].items()):
                screen = labels.screens[sid]
                src = gold.source(name, run, sid)
                if findings is None or not screen.issues or src is None:
                    continue
                if gold.fingerprints.get(list_key(name, run), {}).get(sid) != fingerprint(findings):
                    continue                        # findings changed since labelling
                a = out.setdefault((pr.name, src), Agreement())
                a.lists += 1
                want = {(iid, fid): t for iid, d in gold.list_links(name, run, screen).items() for fid, t in d.items()}
                got = {(m.issue_id, f.finding_id): m.tier for f in findings for m in matcher.match_all(f, screen)}
                a.gold_links += len(want)
                a.matcher_links += len(got)
                for link, t in sorted(want.items()):
                    if link not in got:
                        a.misses.append((link[0], link[1], t))
                        continue
                    a.both += 1
                    if got[link] == t:
                        a.same_tier += 1
                    else:
                        a.tier_diffs.append((link[0], link[1], t, got[link]))
                a.extras += [(i, fid, t) for (i, fid), t in sorted(got.items()) if (i, fid) not in want]
                for issue in screen.issues:
                    g = any(t == "strong" for (i, _), t in want.items() if i == issue.issue_id)
                    m = any(t == "strong" for (i, _), t in got.items() if i == issue.issue_id)
                    a.cells += 1
                    a.found_both += g and m
                    a.found_gold_only += g and not m
                    a.found_matcher_only += m and not g
    return out


def pool(agreements: Dict[Tuple[str, str], Agreement], prompt: str, sources=INDEPENDENT) -> Agreement:
    """Sum one prompt's agreements over the given sources."""
    total = Agreement()
    for (p, src), a in agreements.items():
        if p != prompt or src not in sources:
            continue
        for k in ("lists", "gold_links", "matcher_links", "both", "same_tier", "cells",
                  "found_both", "found_gold_only", "found_matcher_only"):
            setattr(total, k, getattr(total, k) + getattr(a, k))
        total.misses += a.misses
        total.extras += a.extras
        total.tier_diffs += a.tier_diffs
    return total
