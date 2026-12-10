"""How many findings would the designer reject? ("likely rejected")

Only prompt A run 1 was reviewed, so every other finding needs a probability that the
designer would reject it. Each finding labelled 'other' (neither a planted problem nor a
known rejection) gets one, from the first source that applies:

  designer  the finding itself was reviewed (A run 1): 1 if rejected, else 0.
  transfer  a reviewed 'other' finding sits on the same screen, about the same element (a
            shared quoted label, or boxes with IoU >= transfer_iou) and has the same theme:
            it inherits that verdict (the share rejected, if several match).
  model     the reject rate of its group among the reviewed 'other' findings, shrunk toward
            the overall rate with prior_weight pseudo-observations (small groups stay close
            to the overall rate). The group is set by the model: 'flat' (one group),
            'theme' (config/themes.json) or 'screen_type' (screens with or without planted
            problems).

Known rejections count 1 and planted findings 0, outside this module. Which model is used
is decided by leave-one-screen-out validation on the reviewed run (validate()): the model
with the lowest Brier score, with ties going to 'flat'. The other models are reported too.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import geometry as geo
from .classify import OTHER, Scored, wilson
from .load import Finding, Labels
from .text import alnum_len, norm, phrase_pos, quoted, strip_ellipsis

MODELS = ("flat", "theme", "screen_type")


class Themes:
    def __init__(self, path: str):
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.order: List[str] = cfg["order"]
        self.phrases: Dict[str, List[str]] = cfg["themes"]
        self._memo: Dict[Tuple[str, str], str] = {}

    def theme(self, f: Finding) -> str:
        key = (f.element, f.problem)
        if key not in self._memo:
            self._memo[key] = self._theme(f)
        return self._memo[key]

    def _theme(self, f: Finding) -> str:
        """The theme whose phrase appears EARLIEST in the problem text (critics state the main
        complaint first); ties go to the earlier theme in 'order'. Falls back to the element text."""
        for text in (norm(f.problem), norm(f.element)):
            best = None
            for rank, t in enumerate(self.order):
                hits = [p for p in (phrase_pos(text, ph) for ph in self.phrases[t]) if p is not None]
                if hits and (best is None or (min(hits), rank) < best[0]):
                    best = ((min(hits), rank), t)
            if best:
                return best[1]
        return "other"


def element_labels(f: Finding) -> set:
    return {k for k in (strip_ellipsis(q) for q in quoted(norm(f.element))) if alnum_len(k) >= 3}


def same_element(f: Finding, g: Finding, iou_min: float) -> Optional[str]:
    shared = element_labels(f) & element_labels(g)
    if shared:
        return f'"{sorted(shared)[0]}"'
    if f.bbox is not None and g.bbox is not None and geo.iou(f.bbox, g.bbox) >= iou_min:
        return f"iou {geo.iou(f.bbox, g.bbox):.2f}"
    return None


@dataclass
class Model:
    kind: str
    overall: float
    rates: Dict[str, float]                       # group -> shrunk rate
    counts: Dict[str, Tuple[int, int]]            # group -> (rejected, reviewed)

    def group(self, s: Scored, labels: Labels) -> str:
        if self.kind == "theme":
            return s.theme
        if self.kind == "screen_type":
            return "planted screen" if labels.screens[s.finding.screen].issues else "clean screen"
        return "all"

    def p(self, s: Scored, labels: Labels) -> float:
        return self.rates.get(self.group(s, labels), self.overall)


def fit(kind: str, reviewed: List[Scored], labels: Labels, prior_weight: float) -> Model:
    probe = Model(kind, 0.0, {}, {})
    k = sum(s.review.verdict == "rejected" for s in reviewed)
    overall = k / len(reviewed) if reviewed else 0.0
    counts: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for s in reviewed:
        c = counts[probe.group(s, labels)]
        c[0] += s.review.verdict == "rejected"
        c[1] += 1
    rates = {g: (r + prior_weight * overall) / (n + prior_weight) for g, (r, n) in counts.items()}
    return Model(kind, overall, rates, {g: (r, n) for g, (r, n) in counts.items()})


@dataclass
class Validation:
    kind: str
    brier: float
    per_screen: Dict[str, Tuple[float, int, int]]   # screen -> (predicted rejected, actual, reviewed)

    @property
    def abs_error(self) -> float:
        """Mean absolute error of predicted vs actual rejections per screen."""
        return sum(abs(p - a) for p, a, _ in self.per_screen.values()) / max(1, len(self.per_screen))


def validate(reviewed: List[Scored], labels: Labels, prior_weight: float) -> Dict[str, Validation]:
    """Leave one screen out: fit on the other screens' reviews, predict this screen's."""
    out = {}
    screens = sorted({s.finding.screen for s in reviewed})
    for kind in MODELS:
        sq, per_screen = 0.0, {}
        for sid in screens:
            train = [s for s in reviewed if s.finding.screen != sid]
            test = [s for s in reviewed if s.finding.screen == sid]
            m = fit(kind, train, labels, prior_weight)
            preds = [m.p(s, labels) for s in test]
            ys = [s.review.verdict == "rejected" for s in test]
            sq += sum((p - y) ** 2 for p, y in zip(preds, ys))
            per_screen[sid] = (sum(preds), sum(ys), len(test))
        out[kind] = Validation(kind, sq / len(reviewed) if reviewed else float("nan"), per_screen)
    return out


def choose(validations: Dict[str, Validation]) -> str:
    best = min(MODELS, key=lambda k: (round(validations[k].brier, 4), MODELS.index(k)))
    return best


@dataclass
class NoiseEstimate:
    model: Model
    validations: Dict[str, Validation]
    chosen_by: str
    transfers: Dict[str, List[Tuple[str, str]]] = field(default_factory=dict)   # fid -> [(source fid, evidence)]


def annotate(scored: Dict[Tuple[str, int], List[Scored]], labels: Labels, themes: Themes,
             cfg: dict) -> NoiseEstimate:
    """Set theme, p_reject and p_source on every finding; return the model used."""
    prior = float(cfg.get("prior_weight", 10))
    iou_min = float(cfg.get("transfer_iou", 0.5))
    for rows in scored.values():
        for s in rows:
            s.theme = themes.theme(s.finding)
    reviewed = [s for rows in scored.values() for s in rows if s.label == OTHER and s.review]
    validations = validate(reviewed, labels, prior)
    wanted = cfg.get("model", "auto")
    kind = choose(validations) if wanted == "auto" else wanted
    model = fit(kind, reviewed, labels, prior)
    by_screen: Dict[str, List[Scored]] = defaultdict(list)
    for s in reviewed:
        by_screen[s.finding.screen].append(s)
    transfers: Dict[str, List[Tuple[str, str]]] = {}
    for rows in scored.values():
        for s in rows:
            if s.label != OTHER:
                s.p_reject, s.p_source = 0.0, ""
                continue
            if s.review is not None:
                s.p_reject, s.p_source = float(s.review.verdict == "rejected"), "designer"
                continue
            sources = []
            if cfg.get("transfer", True):
                for g in by_screen.get(s.finding.screen, []):
                    if g.theme == s.theme:
                        ev = same_element(s.finding, g.finding, iou_min)
                        if ev:
                            sources.append((g, ev))
            if sources:
                s.p_reject = sum(g.review.verdict == "rejected" for g, _ in sources) / len(sources)
                s.p_source = "transfer"
                transfers[s.finding.finding_id] = [(g.finding.finding_id, ev) for g, ev in sources]
            else:
                s.p_reject, s.p_source = model.p(s, labels), "model"
    chosen_by = "leave-one-screen-out Brier score" if wanted == "auto" else "config"
    return NoiseEstimate(model, validations, chosen_by, transfers)


def source_counts(rows: List[Scored]) -> Dict[str, Tuple[int, float]]:
    """p_source -> (findings, expected rejections) over 'other' findings."""
    out: Dict[str, List[float]] = defaultdict(lambda: [0, 0.0])
    for s in rows:
        if s.label == OTHER:
            out[s.p_source][0] += 1
            out[s.p_source][1] += s.p_reject
    return {k: (int(v[0]), v[1]) for k, v in out.items()}


def theme_table(scored: Dict[Tuple[str, int], List[Scored]]) -> Dict[str, Tuple[int, int]]:
    """theme -> (rejected, reviewed) among reviewed 'other' findings."""
    out: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for rows in scored.values():
        for s in rows:
            if s.label == OTHER and s.review:
                out[s.theme][0] += s.review.verdict == "rejected"
                out[s.theme][1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}


def recurring_rejections(scored: Dict[Tuple[str, int], List[Scored]], transfers: Dict[str, List[Tuple[str, str]]],
                         prompts: Tuple[str, str], top: int = 10) -> List[Tuple[str, str, int, int]]:
    """Reviewed findings the designer rejected, with how many findings per prompt inherit that verdict."""
    by_id = {s.finding.finding_id: s for rows in scored.values() for s in rows}
    counts: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for fid, sources in transfers.items():
        for gid, _ in sources:
            counts[gid][by_id[fid].finding.prompt] += 1
    out = []
    for s in by_id.values():
        if s.label == OTHER and s.review and s.review.verdict == "rejected":
            c = counts[s.finding.finding_id]
            text = f"{s.finding.element[:45]}: {s.finding.problem[:70]}".replace("|", "/")
            out.append((s.finding.finding_id, text, c[prompts[0]], c[prompts[1]]))
    out.sort(key=lambda r: (-(r[2] + r[3]), r[0]))
    return [r for r in out if r[2] + r[3] > 0][:top]


__all__ = ["Themes", "Model", "fit", "validate", "choose", "annotate", "NoiseEstimate", "source_counts",
           "theme_table", "same_element", "wilson"]
