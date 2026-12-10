"""Analyses beyond the verdict table: where in a list quality drops, what the trade-off costs,
which per-problem differences are real, how consistent each prompt is, and whether the
verdict survives other reasonable choices. Every function takes an Evaluation (see
__main__.evaluate) and returns plain data; report.py renders it.
"""
from __future__ import annotations

import copy
import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from itertools import combinations
from typing import Callable, Dict, List, Optional, Tuple

from .classify import KNOWN_REJECTION, OTHER, PLANTED, Scored
from .load import Labels, PromptRuns

SEVERITIES = ("P0", "P1", "hygiene")
PRIORITIES = ("P0", "P1", "hygiene", "unknown")


def _rows(ev, prompt: str) -> Dict[int, List[Scored]]:
    return {run: rows for (p, run), rows in ev.scored.items() if p == prompt}


def _weights(cfg: dict) -> Dict[str, float]:
    return cfg["severity_weights"]


def _issues(labels: Labels):
    return {i.issue_id: i for s in labels.screens.values() for i in s.issues}


def _first_strong(rows: List[Scored], keep: Callable[[Scored], bool] = lambda s: True) -> Dict[str, Scored]:
    """issue -> the first finding (in list order) that strongly addresses it, per list."""
    out: Dict[str, Scored] = {}
    for s in sorted(rows, key=lambda s: (s.finding.screen, s.finding.rank)):
        if not keep(s):
            continue
        for m in s.matches:
            if m.tier == "strong" and m.issue_id not in out:
                out[m.issue_id] = s
    return out


def _cost(s: Scored) -> float:
    """Expected designer rejections for one finding."""
    return 1.0 if s.label == KNOWN_REJECTION else s.p_reject if s.label == OTHER else 0.0


# -- where quality drops ---------------------------------------------------------------------

def rank_profile(ev, max_rank: int = 10) -> Dict[str, List[dict]]:
    """Per prompt and list position: findings per run, how many find a NEW planted problem
    (the first strong hit for it in that list), known rejections and likely rejected."""
    out = {}
    for pr in (ev.base, ev.cand):
        runs = _rows(ev, pr.name)
        n_runs = len(runs)
        acc = defaultdict(lambda: Counter())
        for rows in runs.values():
            first = Counter(id(s) for s in _first_strong(rows).values())   # a finding can find 2 problems
            for s in rows:
                r = s.finding.rank
                if r > max_rank:
                    continue
                c = acc[r]
                c["n"] += 1
                c["new"] += first[id(s)]
                c["planted"] += s.label == PLANTED
                c["kr"] += s.label == KNOWN_REJECTION
                c["rej"] += _cost(s)
        out[pr.name] = [{"rank": r, **{k: acc[r][k] / n_runs for k in ("n", "new", "planted", "kr", "rej")}}
                        for r in range(1, max_rank + 1) if acc[r]["n"]]
    return out


def cumulative(ev, cfg: dict, ks=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)) -> Dict[str, List[dict]]:
    """Reading only each list's first k findings: problems found, findings read and likely
    rejected, per run."""
    w = _weights(cfg)
    out = {}
    for pr in (ev.base, ev.cand):
        runs = _rows(ev, pr.name)
        rows_out = []
        for k in ks:
            found = wfound = read = rej = 0.0
            for rows in runs.values():
                top = [s for s in rows if s.finding.rank <= k]
                fs = _first_strong(top)
                found += len(fs)
                wfound += sum(w.get(_sev(ev, iid), 0) for iid in fs)
                read += len(top)
                rej += sum(_cost(s) for s in top)
            n = len(runs)
            rows_out.append({"k": k, "found": found / n, "wfound": wfound / n, "read": read / n, "rej": rej / n})
        out[pr.name] = rows_out
    return out


def _sev(ev, issue_id: str) -> str:
    return ev.issue_severity[issue_id]


# -- pricing the trade-off -------------------------------------------------------------------

@dataclass
class Tradeoff:
    scope: str
    base: dict
    cand: dict

    @property
    def d_weight(self) -> float:
        return self.cand["wfound"] - self.base["wfound"]

    @property
    def d_rej(self) -> float:
        return self.cand["rej"] - self.base["rej"]

    @property
    def break_even(self) -> Optional[float]:
        """Severity points the candidate gains per extra likely-rejected finding. The candidate
        comes out ahead only if one rejected finding costs less than this many points."""
        if self.d_rej > 0 and self.d_weight > 0:
            return self.d_weight / self.d_rej
        return None


def tradeoff(ev, cfg: dict) -> List[Tradeoff]:
    """Severity-weighted problems found vs likely-rejected findings, per run, if the host shows
    the first 3, the first 6 or all findings, or only findings the critic labelled P0/P1."""
    w = _weights(cfg)
    scopes: List[Tuple[str, Callable[[Scored], bool]]] = [
        ("first 3", lambda s: s.finding.rank <= 3),
        ("first 6", lambda s: s.finding.rank <= 6),
        ("all", lambda s: True),
        ("only P0/P1-labelled findings", lambda s: s.finding.priority in ("P0", "P1")),
    ]
    out = []
    for name, keep in scopes:
        vals = {}
        for pr in (ev.base, ev.cand):
            runs = _rows(ev, pr.name)
            found = wfound = rej = read = 0.0
            for rows in runs.values():
                kept = [s for s in rows if keep(s)]
                fs = _first_strong(kept)
                found += len(fs)
                wfound += sum(w.get(_sev(ev, iid), 0) for iid in fs)
                rej += sum(_cost(s) for s in kept)
                read += len(kept)
            n = len(runs)
            total_w = ev.total_weight
            vals[pr.name] = {"found": found / n, "wfound": wfound / n, "rej": rej / n, "read": read / n,
                             "recall": wfound / n / total_w if total_w else float("nan")}
        out.append(Tradeoff(name, vals[ev.base.name], vals[ev.cand.name]))
    return out


# -- per-problem significance ----------------------------------------------------------------

def _log_comb(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_exact(a_hit: int, a_n: int, b_hit: int, b_n: int) -> float:
    """Two-sided Fisher exact test for a 2x2 table (found / not found x prompt)."""
    k, n = a_hit + b_hit, a_n + b_n
    lo, hi = max(0, k - b_n), min(k, a_n)
    def p(x):
        return math.exp(_log_comb(k, x) + _log_comb(n - k, a_n - x) - _log_comb(n, a_n))
    obs = p(a_hit)
    return min(1.0, sum(p(x) for x in range(lo, hi + 1) if p(x) <= obs * (1 + 1e-9)))


def per_problem_tests(ev) -> List[dict]:
    """Every planted problem: strict detections out of runs per prompt and a Fisher p-value,
    plus Holm-adjusted p-values across all problems."""
    from .stats import holm
    b, c = ev.base.name, ev.cand.name
    rows = []
    for iid, d in ev.detection.items():
        db, dc = d[b], d[c]
        rows.append({"issue": iid, "base": (db["strict"], db["runs"]), "cand": (dc["strict"], dc["runs"]),
                     "p": fisher_exact(db["strict"], db["runs"], dc["strict"], dc["runs"])})
    adj = holm({r["issue"]: r["p"] for r in rows})
    for r in rows:
        r["p_holm"] = adj[r["issue"]]
    rows.sort(key=lambda r: (r["p"], r["issue"]))
    return rows


def kind_detection(ev, iterations: int = 2000, seed: int = 0) -> List[dict]:
    """Strict detection rate per problem kind, pooled over problems and runs, with a paired
    bootstrap interval for the difference (problems resampled together, runs per prompt)."""
    b, c = ev.base.name, ev.cand.name
    found = {p: {run: set(_first_strong(rows)) for run, rows in _rows(ev, p).items()} for p in (b, c)}
    by_kind = defaultdict(list)
    for iid, kind in sorted(ev.issue_kind.items()):
        by_kind[kind].append(iid)
    rng = random.Random(seed)
    out = []
    for kind, iids in sorted(by_kind.items()):
        def rate(p, issues, runs):
            hits = sum(1 for r in runs for i in issues if i in found[p][r])
            return hits / (len(issues) * len(runs))
        runs = {p: sorted(found[p]) for p in (b, c)}
        base_v, cand_v = rate(b, iids, runs[b]), rate(c, iids, runs[c])
        diffs = []
        for _ in range(iterations):
            sample = [rng.choice(iids) for _ in iids]
            rb = [rng.choice(runs[b]) for _ in runs[b]]
            rc = [rng.choice(runs[c]) for _ in runs[c]]
            diffs.append(rate(c, sample, rc) - rate(b, sample, rb))
        diffs.sort()
        out.append({"kind": kind, "problems": len(iids), "base": base_v, "cand": cand_v,
                    "ci": (diffs[int(0.025 * len(diffs))], diffs[int(0.975 * len(diffs)) - 1])})
    return out


def detectable(ev) -> List[dict]:
    """How precise each criterion is: the interval half-width, and roughly how many screens
    would make the observed difference significant (half-width shrinks like 1/sqrt(screens))."""
    out = []
    n = len(ev.labels.screens)
    for r in ev.results:
        hw = (r.ci[1] - r.ci[0]) / 2
        need = None
        if r.verdict == "within noise" and abs(r.diff) > 1e-9 and hw > 0:
            need = math.ceil(n * (hw / abs(r.diff)) ** 2)
        out.append({"result": r, "half_width": hw, "screens_needed": need})
    return out


# -- priorities and consistency --------------------------------------------------------------

def priority_matrix(ev) -> Dict[str, dict]:
    """Planted severity x the priority the critic gave the first finding that found it."""
    out = {}
    for pr in (ev.base, ev.cand):
        m, under = Counter(), []
        for run, rows in sorted(_rows(ev, pr.name).items()):
            for iid, s in sorted(_first_strong(rows).items()):
                sev = _sev(ev, iid)
                m[(sev, s.finding.priority)] += 1
                if sev == "P0" and s.finding.priority != "P0":
                    under.append((iid, run, s.finding.priority, s.finding.rank))
        out[pr.name] = {"matrix": m, "undercalls": under}
    return out


def consistency(ev) -> Dict[str, dict]:
    """How often each planted problem is found across runs, and how alike runs are (Jaccard)."""
    out = {}
    for pr in (ev.base, ev.cand):
        runs = _rows(ev, pr.name)
        sets = {run: set(_first_strong(rows)) for run, rows in runs.items()}
        counts = Counter()
        for iid in ev.issue_kind:
            counts[iid] = sum(iid in s for s in sets.values())
        n = len(runs)
        jac = [len(a & b) / len(a | b) for a, b in combinations(sets.values(), 2) if a | b]
        out[pr.name] = {"runs": n, "always": sum(1 for v in counts.values() if v == n),
                        "sometimes": sum(1 for v in counts.values() if 0 < v < n),
                        "never": sum(1 for v in counts.values() if v == 0),
                        "jaccard": sum(jac) / len(jac) if jac else float("nan"),
                        "sometimes_ids": sorted(i for i, v in counts.items() if 0 < v < n)}
    return out


# -- re-running the comparison under other choices -------------------------------------------

def subset_runs(pr: PromptRuns, name: str, runs) -> PromptRuns:
    return PromptRuns(name=name, path=pr.path, cap=pr.cap, runs={r: pr.runs[r] for r in runs})


def subset_screens(pr: PromptRuns, labels: Labels, keep) -> Tuple[PromptRuns, Labels]:
    lab = replace(labels, screens={s: v for s, v in labels.screens.items() if s in keep})
    return PromptRuns(pr.name, pr.path, pr.cap, {r: {s: v for s, v in d.items() if s in keep}
                                                  for r, d in pr.runs.items()}), lab


def filtered(pr: PromptRuns, rules, name: str, cap: Optional[int] = None) -> PromptRuns:
    """A virtual prompt: pr's findings minus those a rejection rule flags, re-ranked, capped."""
    runs = {}
    for r, by_screen in pr.runs.items():
        runs[r] = {}
        for sid, findings in by_screen.items():
            if findings is None:
                runs[r][sid] = None
                continue
            kept = [copy.copy(f) for f in findings if not rules.check(f)]
            for i, f in enumerate(kept, 1):
                f.rank = i
            runs[r][sid] = kept[:cap] if cap else kept
    return PromptRuns(name, pr.path, cap or pr.cap, runs)


def verdicts(ev) -> Dict[Tuple[str, str], object]:
    return {(r.criterion.metric, r.criterion.scope): r for r in ev.results}


@dataclass
class Calibration:
    splits: int = 0
    checks: int = 0                                             # splits x criteria
    false_alarms: Counter = field(default_factory=Counter)      # criterion label -> count
    overall_alarms: int = 0
    examples: List[str] = field(default_factory=list)
    closest: List[tuple] = field(default_factory=list)   # (margin, which split, Result): nearest misses


def calibrate(run_eval, base: PromptRuns, cand: PromptRuns) -> Calibration:
    """Compare every 2-run half of each prompt with its other 3 runs. There is no real
    difference, so every 'better' or 'worse' is a false alarm."""
    cal = Calibration()
    for pr in (base, cand):
        ids = pr.run_ids()
        for two in combinations(ids, 2):
            rest = [r for r in ids if r not in two]
            ev = run_eval(subset_runs(pr, pr.name + "_x", two), subset_runs(pr, pr.name + "_y", rest))
            cal.splits += 1
            alarm = False
            for r in ev.results:
                cal.checks += 1
                lo, hi = r.ci
                width = hi - lo
                if width > 0 and lo <= 0 <= hi:
                    margin = min(-lo, hi) / width      # 0 = the interval just touches zero
                    cal.closest.append((margin, f"{pr.name} runs {','.join(map(str, two))} vs "
                                                f"{','.join(map(str, rest))}", r))
                if r.verdict != "within noise":
                    cal.false_alarms[r.criterion.label] += 1
                    alarm = True
                    cal.examples.append(f"{pr.name} runs {','.join(map(str, two))} vs "
                                        f"{','.join(map(str, rest))}: {r.criterion.label} {r.verdict}")
            cal.overall_alarms += alarm
    # nearest to zero first; among ties the larger difference (relative to the interval) first;
    # identical intervals (e.g. 'all' and 'first 6' when the cap is 6) once
    cal.closest.sort(key=lambda x: (round(x[0], 6), -abs(x[2].diff) / (x[2].ci[1] - x[2].ci[0])))
    seen, uniq = set(), []
    for item in cal.closest:
        key = (item[1], item[2].criterion.metric, round(item[2].diff, 9), round(item[2].ci[0], 9))
        if key not in seen:
            seen.add(key)
            uniq.append(item)
    cal.closest = uniq
    return cal
