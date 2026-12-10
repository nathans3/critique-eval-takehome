"""Decide whether a critic finding addresses a planted issue.

A finding addresses an issue only if it points at the right PLACE and describes the
right PROBLEM. Either alone is not enough: a finding about the right button can
complain about the wrong thing, and the right complaint can sit on the wrong element.

Place (any one is enough):
  text   the issue's visible label ("Partially paid") appears in the finding's element
         or problem text, or the finding shows a truncated form of it ("Partiall...")
  iou    bboxes overlap with IoU >= iou_min
  cover  the finding's bbox covers >= cover_min of the issue's bbox and is at most
         max_area_ratio times its size (a box around the whole form doesn't count)
  near   bboxes sit edge to edge (gap <= neighbour_gap_px, scaled for 2x mobile
         screenshots). Only for kinds listed in "near_ok" (spacing and alignment
         defects, where critics often blame the neighbouring row), and only for
         partial credit.

One-word labels ("Failed", "Pro") count as text evidence only when the boxes touch,
because the same word appears in findings about other elements.

Problem: a phrase from config/kinds.json for the issue's kind ("exact"), or from a
kind listed as compatible with it ("compatible").

Tiers:
  strong   place + exact problem
  partial  place + compatible problem, or near + exact problem
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import geometry as geo
from .load import Finding, Issue, Screen
from .text import element_keys, first_phrase, has_phrase, norm, truncation_hit

DEFAULT_PARAMS = {"iou_min": 0.3, "cover_min": 0.7, "max_area_ratio": 10.0,
                  "neighbour_gap_px": 32}


@dataclass
class Match:
    issue_id: str
    tier: str                       # "strong" | "partial"
    evidence: List[str] = field(default_factory=list)


class Matcher:
    def __init__(self, kinds_path: str, params: Optional[dict] = None):
        with open(kinds_path, encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.kinds: Dict[str, List[str]] = cfg["kinds"]
        self.compatible: Dict[str, List[str]] = cfg.get("compatible", {})
        self.near_ok = set(cfg.get("near_ok", []))
        self.p = dict(DEFAULT_PARAMS, **(params or {}))

    # -- signals ---------------------------------------------------------------
    def _place(self, f: Finding, issue: Issue, text: str, dpr: float):
        """Return (kind, evidence) where kind is 'place', 'near' or None."""
        gap = self.p["neighbour_gap_px"] * dpr
        # A one-word label ("Failed", "Pro", "Export") also turns up in findings about
        # other elements, so it only locates the finding if the boxes touch (or a box
        # is missing and we can't tell).
        boxes_touch = (f.bbox is None or issue.bbox is None
                       or geo.intersection(f.bbox, issue.bbox) > 0
                       or geo.is_neighbour(f.bbox, issue.bbox, gap))
        for key in element_keys(issue.element):
            if " " not in key and not boxes_touch:
                continue
            if has_phrase(text, key):
                return "place", f"text:'{key}'"
            frag = truncation_hit(text, key)
            if frag:
                return "place", f"trunc:'{frag}...'~'{key}'"
        if f.bbox is not None and issue.bbox is not None:
            iou = geo.iou(f.bbox, issue.bbox)
            if iou >= self.p["iou_min"]:
                return "place", f"iou:{iou:.2f}"
            cover = geo.coverage(issue.bbox, f.bbox)
            ratio = geo.area(f.bbox) / max(1, geo.area(issue.bbox))
            if cover >= self.p["cover_min"] and ratio <= self.p["max_area_ratio"]:
                return "place", f"cover:{cover:.2f}(x{ratio:.1f})"
            if issue.kind in self.near_ok and geo.is_neighbour(f.bbox, issue.bbox, gap):
                return "near", "near:bbox"
        return None, ""

    def _problem(self, issue: Issue, text: str):
        """Return (kind, evidence) where kind is 'exact', 'compatible' or None."""
        hit = first_phrase(text, self.kinds.get(issue.kind, []))
        if hit:
            return "exact", f"kind:{hit}"
        for other in self.compatible.get(issue.kind, []):
            hit = first_phrase(text, self.kinds.get(other, []))
            if hit:
                return "compatible", f"compat:{other}:{hit}"
        return None, ""

    # -- public ----------------------------------------------------------------
    def match(self, f: Finding, issue: Issue, screen: Screen) -> Optional[Match]:
        text = norm(f.element + " || " + f.problem)
        dpr = 2.0 if screen.viewport == "mobile" else 1.0
        place, place_ev = self._place(f, issue, text, dpr)
        if place is None:
            return None
        problem, problem_ev = self._problem(issue, text)
        if problem is None:
            return None
        if place == "place" and problem == "exact":
            tier = "strong"
        elif (place == "place" and problem == "compatible") or (place == "near" and problem == "exact"):
            tier = "partial"
        else:
            return None
        return Match(issue.issue_id, tier, [place_ev, problem_ev])

    def match_all(self, f: Finding, screen: Screen) -> List[Match]:
        """Every planted issue on the finding's screen that it addresses."""
        out = []
        for issue in screen.issues:
            m = self.match(f, issue, screen)
            if m:
                out.append(m)
        return out
