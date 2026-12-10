"""Turn scored findings into comparable numbers.

Every metric is built from per-screen counts ("components") so that the same code
gives the per-run numbers and the screen-level bootstrap in stats.py. Two scopes:
"all" (every finding) and "@k" (only each list's first k findings, k = the smaller
prompt's cap), so a prompt cannot win just by being allowed to say more.

Runs are pooled: a prompt's value is computed over all its runs together, and counts
are reported per run (per 20-screen pass). Missing screen files are left out of both
numerator and denominator, never counted as "no findings".
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from .classify import KNOWN_REJECTION, OTHER, PLANTED, Scored
from .load import Labels, PromptRuns

COMPONENTS = [
    "present", "issues", "weight", "p0", "n", "kr", "other", "planted_findings", "clean",
    "found_s", "found_l", "wfound_s", "wfound_l", "p0_found_s", "p0_top3",
    "rank_sum", "rank_n", "rank_sum_p0", "rank_n_p0", "prio_ok", "p0_undercall", "p_rej",
]

# name: (formula, kind). kind "count" = per run; "rate" = share; "rank" = mean position.
METRICS = {
    "findings": "count", "kr_hits": "count", "other": "count", "est_rejected": "count",
    "est_rejected_flat": "count", "kr_share": "rate", "est_rejected_share": "rate",
    "clean_findings": "count", "issues_found_strict": "count", "issues_found_lenient": "count",
    "recall_strict": "rate", "recall_lenient": "rate",
    "sev_recall_strict": "rate", "sev_recall_lenient": "rate",
    "p0_recall": "rate", "p0_top3": "rate", "priority_match": "rate", "p0_undercalls": "count",
    "mean_rank": "rank", "mean_rank_p0": "rank",
}


def screen_components(rows: Optional[List[Scored]], screen, k: Optional[int],
                      weights: Dict[str, float]) -> Dict[str, float]:
    """Counts for one prompt, one run, one screen, looking only at the first k findings."""
    c = dict.fromkeys(COMPONENTS, 0.0)
    if rows is None:                                  # screen file missing in this run
        return c
    issues = {i.issue_id: i for i in screen.issues}
    c["present"] = 1
    c["issues"] = len(issues)
    c["weight"] = sum(weights.get(i.severity, 0) for i in issues.values())
    c["p0"] = sum(1 for i in issues.values() if i.severity == "P0")
    rows = [s for s in rows if k is None or s.finding.rank <= k]
    c["n"] = len(rows)
    c["kr"] = sum(1 for s in rows if s.label == KNOWN_REJECTION)
    c["other"] = sum(1 for s in rows if s.label == OTHER)
    c["planted_findings"] = sum(1 for s in rows if s.label == PLANTED)
    c["clean"] = len(rows) if not issues else 0
    c["p_rej"] = sum(s.p_reject for s in rows if s.label == OTHER)

    first_strong, lenient = {}, set()
    for s in rows:                                     # rows are in rank order
        for m in s.matches:
            lenient.add(m.issue_id)
            if m.tier == "strong" and m.issue_id not in first_strong:
                first_strong[m.issue_id] = s.finding
    for iid, f in first_strong.items():
        issue = issues[iid]
        w = weights.get(issue.severity, 0)
        c["found_s"] += 1
        c["wfound_s"] += w
        c["rank_sum"] += f.rank
        c["rank_n"] += 1
        c["prio_ok"] += f.priority == issue.severity
        if issue.severity == "P0":
            c["p0_found_s"] += 1
            c["p0_top3"] += f.rank <= 3
            c["rank_sum_p0"] += f.rank
            c["rank_n_p0"] += 1
            c["p0_undercall"] += f.priority != "P0"
    c["found_l"] = len(lenient)
    c["wfound_l"] = sum(weights.get(issues[i].severity, 0) for i in lenient)
    return c


def _div(a: float, b: float) -> float:
    return a / b if b else float("nan")


def metric_values(c: Dict[str, float], n_screens: int, reject_rate: float) -> Dict[str, float]:
    """Metrics from components summed over screens and runs (n_screens = screens summed)."""
    per_run = _div(n_screens, c["present"])          # converts totals to "per 20-screen run"
    return {
        "findings": c["n"] * per_run,
        "kr_hits": c["kr"] * per_run,
        "other": c["other"] * per_run,
        "est_rejected": (c["kr"] + c["p_rej"]) * per_run,
        "est_rejected_flat": (c["kr"] + c["other"] * reject_rate) * per_run,
        "kr_share": _div(c["kr"], c["n"]),
        "est_rejected_share": _div(c["kr"] + c["p_rej"], c["n"]),
        "clean_findings": c["clean"] * per_run,
        "issues_found_strict": c["found_s"] * per_run,
        "issues_found_lenient": c["found_l"] * per_run,
        "recall_strict": _div(c["found_s"], c["issues"]),
        "recall_lenient": _div(c["found_l"], c["issues"]),
        "sev_recall_strict": _div(c["wfound_s"], c["weight"]),
        "sev_recall_lenient": _div(c["wfound_l"], c["weight"]),
        "p0_recall": _div(c["p0_found_s"], c["p0"]),
        "p0_top3": _div(c["p0_top3"], c["p0"]),
        "priority_match": _div(c["prio_ok"], c["found_s"]),
        "p0_undercalls": c["p0_undercall"] * per_run,
        "mean_rank": _div(c["rank_sum"], c["rank_n"]),
        "mean_rank_p0": _div(c["rank_sum_p0"], c["rank_n_p0"]),
    }


def add(a: Dict[str, float], b: Dict[str, float]) -> Dict[str, float]:
    return {key: a[key] + b[key] for key in COMPONENTS}


def zero() -> Dict[str, float]:
    return dict.fromkeys(COMPONENTS, 0.0)


class Table:
    """components[prompt][scope][run][screen] -> dict, plus helpers to aggregate."""

    def __init__(self, prompts: List[PromptRuns], scored: Dict[Tuple[str, int], List[Scored]],
                 labels: Labels, budget: int, weights: Dict[str, float]):
        self.screens = sorted(labels.screens)
        self.scopes = {"all": None, f"@{budget}": budget}
        self.comp = defaultdict(lambda: defaultdict(dict))
        for pr in prompts:
            for scope, k in self.scopes.items():
                for run in pr.run_ids():
                    rows_by_screen = defaultdict(list)
                    for s in scored[(pr.name, run)]:
                        rows_by_screen[s.finding.screen].append(s)
                    self.comp[pr.name][scope][run] = {
                        sid: screen_components(
                            None if pr.runs[run].get(sid) is None else rows_by_screen[sid],
                            labels.screens[sid], k, weights)
                        for sid in self.screens}

    def per_run(self, prompt: str, scope: str, reject_rate: float) -> Dict[int, Dict[str, float]]:
        out = {}
        for run, by_screen in self.comp[prompt][scope].items():
            total = zero()
            for sid in self.screens:
                total = add(total, by_screen[sid])
            out[run] = metric_values(total, len(self.screens), reject_rate)
        return out

    def screen_totals(self, prompt: str, scope: str) -> List[Dict[str, float]]:
        """Per screen, components summed over all runs (input to the bootstrap)."""
        out = []
        for sid in self.screens:
            total = zero()
            for by_screen in self.comp[prompt][scope].values():
                total = add(total, by_screen[sid])
            out.append(total)
        return out


    def matrix(self, prompt: str, scope: str) -> List[List[List[float]]]:
        """[run][screen] -> component values in COMPONENTS order (input to the bootstrap)."""
        return [[[by_screen[sid][k] for k in COMPONENTS] for sid in self.screens]
                for _, by_screen in sorted(self.comp[prompt][scope].items())]


def pooled(screen_totals: List[Dict[str, float]], idx: List[int], reject_rate: float) -> Dict[str, float]:
    total = zero()
    for i in idx:
        total = add(total, screen_totals[i])
    return metric_values(total, len(idx), reject_rate)


def issue_detection(prompts: List[PromptRuns], scored: Dict[Tuple[str, int], List[Scored]],
                    labels: Labels) -> Dict[str, Dict[str, dict]]:
    """issue_id -> prompt -> {strict: runs found, lenient: runs found, runs, ranks}."""
    out = {i.issue_id: {} for s in labels.screens.values() for i in s.issues}
    for pr in prompts:
        for iid in out:
            out[iid][pr.name] = {"strict": 0, "lenient": 0, "runs": 0, "ranks": [], "priorities": []}
        for run in pr.run_ids():
            best = {}
            for s in scored[(pr.name, run)]:
                for m in s.matches:
                    prev = best.get(m.issue_id)
                    if prev is None or (m.tier == "strong" and prev[0] != "strong"):
                        best[m.issue_id] = (m.tier, s.finding.rank, s.finding.priority)
            for iid, d in out.items():
                sid = iid.rsplit("-", 1)[0]
                if pr.runs[run].get(sid) is None:
                    continue
                d[pr.name]["runs"] += 1
                if iid in best:
                    tier, rank, prio = best[iid]
                    d[pr.name]["lenient"] += 1
                    d[pr.name]["strict"] += tier == "strong"
                    d[pr.name]["ranks"].append(rank)
                    d[pr.name]["priorities"].append(prio)
    return out
