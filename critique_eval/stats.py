"""Is a difference between two prompts bigger than the noise?

Two separate checks, both shown in the report:
  * run-to-run noise: the A/A gap, the largest difference between two runs of the SAME
    prompt. A single-run comparison can move this much with no prompt change at all.
  * a two-level bootstrap. Each resample draws screens with replacement (the same draw
    for both prompts, so screens stay paired) and then, separately for each prompt,
    draws runs with replacement. The candidate-minus-baseline difference is recomputed;
    its 2.5-97.5 percentiles give the 95% interval. Resampling runs matters: an earlier
    screens-only version called half of A's runs "better" than the other half
    (tests/test_stats.py guards against that).
A criterion is "better" or "worse" only if the interval excludes zero.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from typing import Dict, List, Tuple

from .metrics import COMPONENTS, metric_values


def aa_gap(values: List[float]) -> float:
    vals = [v for v in values if not math.isnan(v)]
    return max((abs(a - b) for a, b in combinations(vals, 2)), default=0.0)


def _percentile(sorted_vals: List[float], q: float) -> float:
    if not sorted_vals:
        return float("nan")
    pos = q * (len(sorted_vals) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _resampled_total(matrix: List[List[List[float]]], screen_counts: Counter,
                     rng: random.Random) -> List[float]:
    n_runs = len(matrix)
    run_counts = Counter(rng.randrange(n_runs) for _ in range(n_runs))
    total = [0.0] * len(COMPONENTS)
    for run, rc in run_counts.items():
        row = matrix[run]
        for screen, sc in screen_counts.items():
            w = rc * sc
            total = [t + w * v for t, v in zip(total, row[screen])]
    return total


def paired_bootstrap(base: List[List[List[float]]], cand: List[List[List[float]]], metrics: List[str],
                     reject_rate: float, iterations: int, seed: int,
                     ci: float = 0.95) -> Dict[str, Tuple[float, float]]:
    """metric -> (low, high) interval for candidate - baseline. Inputs are [run][screen] matrices."""
    rng = random.Random(seed)
    n = len(base[0])
    diffs = {m: [] for m in metrics}
    for _ in range(iterations):
        screens = Counter(rng.randrange(n) for _ in range(n))
        b = metric_values(dict(zip(COMPONENTS, _resampled_total(base, screens, rng))), n, reject_rate)
        c = metric_values(dict(zip(COMPONENTS, _resampled_total(cand, screens, rng))), n, reject_rate)
        for m in metrics:
            d = c[m] - b[m]
            if not math.isnan(d):
                diffs[m].append(d)
    tail = (1 - ci) / 2
    out = {}
    for m, ds in diffs.items():
        ds.sort()
        out[m] = (_percentile(ds, tail), _percentile(ds, 1 - tail))
    return out


@dataclass
class Criterion:
    metric: str
    scope: str
    higher_is_better: bool
    label: str


@dataclass
class Result:
    criterion: Criterion
    base_runs: List[float]
    cand_runs: List[float]
    base: float
    cand: float
    diff: float
    ci: Tuple[float, float]
    base_gap: float
    cand_gap: float
    runs_separated: bool
    verdict: str          # better | worse | within noise


def judge(diff_ci: Tuple[float, float], higher_is_better: bool) -> str:
    lo, hi = diff_ci
    if math.isnan(lo) or math.isnan(hi):
        return "n/a"
    if lo > 0:
        return "better" if higher_is_better else "worse"
    if hi < 0:
        return "worse" if higher_is_better else "better"
    return "within noise"


def overall(results: List[Result]) -> str:
    verdicts = {r.verdict for r in results}
    if "better" in verdicts and "worse" not in verdicts:
        return "switch: candidate is better on at least one criterion and worse on none"
    if "worse" in verdicts and "better" not in verdicts:
        return "keep baseline: candidate is worse on at least one criterion and better on none"
    if "worse" in verdicts and "better" in verdicts:
        return "mixed: candidate is better on some criteria and worse on others; a human call"
    return "no detectable difference on any criterion"


def separated(base_runs: List[float], cand_runs: List[float]) -> bool:
    """True if every candidate run is on the same side of every baseline run."""
    if not base_runs or not cand_runs:
        return False
    return min(cand_runs) > max(base_runs) or max(cand_runs) < min(base_runs)
