"""python3 -m critique_eval [--baseline runs/a] [--candidate runs/b] [--labels labels]
                          [--config config] [--prompts prompts] [--gold answer_key/gold_links.json]
                          [--no-gold] [--out results]

Compares two prompts' critique runs against the labels and writes results/summary.md
plus CSVs. Defaults compare runs/a (baseline) with runs/b (candidate).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from typing import List, Optional

from .classify import RejectRate, classify_all, reject_rate
from .gold import Gold, GoldMatcher, compare as compare_with_gold, data_name, load_gold
from .load import DataQuality, Labels, PromptRuns, check_quotes, load_labels, load_prompt_runs
from .match import Matcher
from .noise import NoiseEstimate, Themes, annotate, recurring_rejections
from . import analysis as an
from .metrics import Table, issue_detection, pooled
from .rejections import RejectionRules
from .sheets import near_miss_gold, second_labeller_gold
from .sheets import score as score_sheets
from .report import (review_groups, write_conflicts_csv, write_detection_csv, write_findings_csv,
                     write_review_queue, write_summary)
from .stats import Criterion, Result, aa_gap, judge, overall, paired_bootstrap, separated

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python3 -m critique_eval", description=__doc__.split("\n\n")[1])
    ap.add_argument("--baseline", default=os.path.join(ROOT, "runs", "a"), help="folder of the current prompt's runs")
    ap.add_argument("--candidate", default=os.path.join(ROOT, "runs", "b"), help="folder of the new prompt's runs")
    ap.add_argument("--labels", default=os.path.join(ROOT, "labels"))
    ap.add_argument("--config", default=os.path.join(ROOT, "config"))
    ap.add_argument("--baseline-runs", help="only these runs of the baseline, e.g. 1,2")
    ap.add_argument("--candidate-runs", help="only these runs of the candidate, e.g. 1,2")
    ap.add_argument("--prompts", default=os.path.join(ROOT, "prompts"), help="prompt files, to read each cap")
    ap.add_argument("--screens", default=os.path.join(ROOT, "screens"),
                    help="screen HTML, to check that quoted on-screen text exists")
    ap.add_argument("--gold", default=os.path.join(ROOT, "answer_key", "gold_links.json"),
                    help="hand-checked answer key; used only if it covers every list of both prompts")
    ap.add_argument("--no-gold", action="store_true", help="ignore the answer key; the matcher labels everything")
    ap.add_argument("--no-checks", action="store_true",
                    help="skip the calibration, robustness and what-if re-runs (faster)")
    ap.add_argument("--out", default=os.path.join(ROOT, "results"))
    return ap.parse_args(argv)


@dataclass
class Evaluation:
    base: PromptRuns
    cand: PromptRuns
    budget: int
    results: List[Result]
    verdict: str
    per_run: dict
    pooled: dict
    scored: dict
    detection: dict
    reject_rate: RejectRate
    table: Table
    noise: NoiseEstimate
    labels: Labels
    weights: dict
    link_source: str = "matcher"

    @property
    def issue_severity(self) -> dict:
        return {i.issue_id: i.severity for s in self.labels.screens.values() for i in s.issues}

    @property
    def issue_kind(self) -> dict:
        return {i.issue_id: i.kind for s in self.labels.screens.values() for i in s.issues}

    @property
    def total_weight(self) -> float:
        return sum(self.weights.get(sev, 0) for sev in self.issue_severity.values())


def choose_links(gold: Optional[Gold], prompts: List[PromptRuns], labels: Labels, config_dir: str,
                 dq: Optional[DataQuality] = None):
    """Decide what says which finding addresses which planted problem: (linker, source, reason).

    The answer key is used only if it covers every list of every prompt compared. Otherwise
    the matcher labels all of them, so both prompts are scored by the same instrument."""
    matcher = Matcher(os.path.join(config_dir, "kinds.json"))
    if gold is None:
        return matcher, "matcher", "no answer key was given"
    missing = gold.uncovered(prompts, labels, dq)
    if missing:
        return matcher, "matcher", (f"the answer key does not cover {len(missing)} lists (e.g. {', '.join(missing[:3])}), "
                                    f"so the matcher labels both prompts and they are scored alike")
    n = sum(1 for pr in prompts for r in pr.run_ids() for sid, f in pr.runs[r].items()
            if f is not None and labels.screens[sid].issues)
    return GoldMatcher(gold), "answer key", f"the answer key covers all {n} lists of both prompts"


_CACHE: dict = {}


def _themes(config_dir: str) -> Themes:
    path = os.path.join(config_dir, "themes.json")
    if path not in _CACHE:
        _CACHE[path] = Themes(path)
    return _CACHE[path]


def evaluate(base: PromptRuns, cand: PromptRuns, labels: Labels, cfg: dict, config_dir: str,
             dq: DataQuality, linker=None, link_source: str = "matcher", rules=None) -> Evaluation:
    """Score both prompts' findings and compare them on the criteria in cfg.

    linker decides which findings address which planted problem (default: the matcher);
    rules are the known-rejection rules (default: config_dir/rejection_rules.json)."""
    matcher = linker or Matcher(os.path.join(config_dir, "kinds.json"))
    rules = rules or RejectionRules(os.path.join(config_dir, "rejection_rules.json"), labels.rejections, dq)
    scored = classify_all([base, cand], labels, matcher, rules)
    noise = annotate(scored, labels, _themes(config_dir), cfg.get("noise", {}))
    rr = reject_rate(scored)
    rate = rr.rate if rr.reviewed else 0.0

    budget = cfg.get("budget", "auto")
    if budget == "auto":
        caps = [p.cap for p in (base, cand) if p.cap]
        budget = min(caps) if caps else min(
            max((len(v or []) for runs in p.runs.values() for v in runs.values()), default=0) for p in (base, cand))
    table = Table([base, cand], scored, labels, budget, cfg["severity_weights"])
    scopes = {"all": "all", "budget": f"@{budget}"}

    per_run, pooled_vals, totals, matrices = {}, {}, {}, {}
    for p in (base.name, cand.name):
        for scope in table.scopes:
            per_run[(p, scope)] = table.per_run(p, scope, rate)
            totals[(p, scope)] = table.screen_totals(p, scope)
            matrices[(p, scope)] = table.matrix(p, scope)
            pooled_vals[(p, scope)] = pooled(totals[(p, scope)], list(range(len(table.screens))), rate)

    bs = cfg["bootstrap"]
    results = []
    for scope_key, scope in scopes.items():
        crits = [Criterion(c["metric"], scope, c["higher_is_better"], c["label"])
                 for c in cfg["criteria"] if c["scope"] == scope_key]
        if not crits:
            continue
        pv: dict = {}
        cis = paired_bootstrap(matrices[(base.name, scope)], matrices[(cand.name, scope)],
                               [c.metric for c in crits], rate, bs["iterations"], bs["seed"], bs.get("ci", 0.95), pv)
        for crit in crits:
            m = crit.metric
            b_runs = [v[m] for _, v in sorted(per_run[(base.name, scope)].items())]
            c_runs = [v[m] for _, v in sorted(per_run[(cand.name, scope)].items())]
            b_val, c_val = pooled_vals[(base.name, scope)][m], pooled_vals[(cand.name, scope)][m]
            results.append(Result(crit, b_runs, c_runs, b_val, c_val, c_val - b_val, cis[m],
                                  aa_gap(b_runs), aa_gap(c_runs), separated(b_runs, c_runs),
                                  judge(cis[m], crit.higher_is_better), pv.get(m, float("nan"))))
    order = {(c["metric"], c["scope"]): i for i, c in enumerate(cfg["criteria"])}
    results.sort(key=lambda r: order.get((r.criterion.metric, "all" if r.criterion.scope == "all" else "budget"), 99))
    detection = issue_detection([base, cand], scored, labels)
    return Evaluation(base, cand, budget, results, overall(results), per_run, pooled_vals, scored,
                      detection, rr, table, noise, labels, cfg["severity_weights"], link_source)


def _pick_runs(pr: PromptRuns, spec: Optional[str]) -> PromptRuns:
    """Keep only the runs listed in spec ('1,2'); the prompt keeps its name and folder."""
    if not spec:
        return pr
    wanted = sorted({int(x) for x in spec.split(",") if x.strip()})
    missing = [r for r in wanted if r not in pr.runs]
    if missing:
        raise SystemExit(f"{pr.name} has no run(s) {missing}; it has {pr.run_ids()}")
    return PromptRuns(pr.name, pr.path, pr.cap, {r: pr.runs[r] for r in wanted})


class Checks:
    """Re-run the comparison under other reasonable choices (fewer bootstrap resamples, for speed)."""

    def __init__(self, base, cand, labels, cfg, config_dir, linker, source, rules, gold=None):
        self.base, self.cand, self.labels, self.config_dir = base, cand, labels, config_dir
        self.linker, self.source, self.rules, self.gold = linker, source, rules, gold
        self.cfg = dict(cfg, bootstrap=dict(cfg["bootstrap"], iterations=cfg.get("check_iterations", 1000)))
        self.matcher = Matcher(os.path.join(config_dir, "kinds.json"))

    def run(self, base, cand, labels=None, cfg=None, linker=None, source=None, rules=None) -> Evaluation:
        return evaluate(base, cand, labels or self.labels, cfg or self.cfg, self.config_dir, DataQuality(),
                        linker or self.linker, source or self.source, rules or self.rules)

    def robustness(self):
        cfg, b, c = self.cfg, self.base, self.cand
        rows = [("As reported", self.run(b, c))]
        if self.source == "answer key":
            rows.append(("Matcher's links instead of the answer key", self.run(b, c, linker=self.matcher, source="matcher")))
            if self.gold is not None:
                g, n = second_labeller_gold(self.gold, [b, c])
                if n:
                    rows.append((f"Second labeller's answers in place of the key's on the {n} pairs they labelled",
                                 self.run(b, c, linker=GoldMatcher(g))))
                g, n = near_miss_gold(self.gold, [b, c], self.labels, self.matcher)
                rows.append((f"Every near-miss counted as found ({n} pairs the key leaves out)",
                             self.run(b, c, linker=GoldMatcher(g))))
        lenient = dict(cfg, criteria=[dict(x, metric="sev_recall_lenient") if x["metric"] == "sev_recall_strict" else x
                                      for x in cfg["criteria"]])
        rows.append(("Partial links count as found (lenient)", self.run(b, c, cfg=lenient)))
        rows.append(("Every problem weighted 1 (no severity weights)",
                     self.run(b, c, cfg=dict(cfg, severity_weights={k: 1 for k in cfg["severity_weights"]}))))
        for k in (4, 8, 10):
            rows.append((f"Equal budget of {k} instead of the smaller cap", self.run(b, c, cfg=dict(cfg, budget=k))))
        noise = cfg.get("noise", {})
        rows.append(("'Likely rejected' from a single flat rate, no transfer",
                     self.run(b, c, cfg=dict(cfg, noise=dict(noise, model="flat", transfer=False)))))
        rows.append(("'Likely rejected' from theme rates",
                     self.run(b, c, cfg=dict(cfg, noise=dict(noise, model="theme")))))
        no12 = RejectionRules(os.path.join(self.config_dir, "rejection_rules.json"), self.labels.rejections,
                              DataQuality(), drop=("kr-12",))
        rows.append(("Without the empty-space rule (kr-12)", self.run(b, c, rules=no12)))
        drop = {"s12", "s17"}
        if drop <= set(self.labels.screens):
            keep = set(self.labels.screens) - drop
            b2, lab = an.subset_screens(b, self.labels, keep)
            c2, _ = an.subset_screens(c, self.labels, keep)
            rows.append(("Without the icon-heavy screens s12 and s17", self.run(b2, c2, labels=lab)))
        loso = []
        for sid in sorted(self.labels.screens):
            keep = set(self.labels.screens) - {sid}
            b2, lab = an.subset_screens(b, self.labels, keep)
            c2, _ = an.subset_screens(c, self.labels, keep)
            loso.append((sid, self.run(b2, c2, labels=lab)))
        return rows, loso

    def variants(self):
        """Cheaper alternatives to a new prompt: drop findings a rejection rule flags."""
        b, c = self.base, self.cand
        cf = an.filtered(c, self.rules, f"{c.name}+filter")
        out = [(f"`{c.name}` with its rule-flagged findings dropped, vs `{b.name}`", self.run(b, cf)),
               (f"the same, cut to {b.cap or 6} findings, vs `{b.name}`",
                self.run(b, an.filtered(c, self.rules, f"{c.name}+filter@{b.cap or 6}", cap=b.cap or 6))),
               (f"both prompts filtered: `{c.name}`+filter vs `{b.name}`+filter",
                self.run(an.filtered(b, self.rules, f"{b.name}+filter"), cf))]
        return out


def run(args: argparse.Namespace) -> str:
    with open(os.path.join(args.config, "eval.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    dq = DataQuality()
    labels = load_labels(args.labels, dq)
    base = _pick_runs(load_prompt_runs(args.baseline, labels, dq, prompts_dir=args.prompts), args.baseline_runs)
    cand = _pick_runs(load_prompt_runs(args.candidate, labels, dq, prompts_dir=args.prompts), args.candidate_runs)
    for pr in (base, cand):
        check_quotes(pr, args.screens, dq)
    if cand.name == base.name:                       # e.g. comparing a prompt with itself
        cand.name += "_2"
    gold = None if args.no_gold else load_gold(args.gold)
    linker, source, reason = choose_links(gold, [base, cand], labels, args.config, dq)
    rules = RejectionRules(os.path.join(args.config, "rejection_rules.json"), labels.rejections, dq)
    ev = evaluate(base, cand, labels, cfg, args.config, dq, linker, source, rules)
    ctx = {"link_reason": reason, "prior_weight": cfg.get("noise", {}).get("prior_weight", 10)}
    for key, name in (("rule_audit", "rule_recall_sample.json"), ("spot_checks", "spot_checks.json")):
        path = os.path.join(os.path.dirname(args.gold), name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                ctx[key] = json.load(fh)
    ctx["second_labeller"] = score_sheets(scored=ev.scored)
    ctx["recurring_rejections"] = recurring_rejections(
        ev.scored, ev.noise.transfers, (data_name(base), data_name(cand)))
    if gold is not None:
        matcher = Matcher(os.path.join(args.config, "kinds.json"))
        ctx["agreement"] = compare_with_gold(gold, [base, cand], labels, matcher)
        ctx["adjudicated"] = gold.adjudicated
        if source == "answer key":                   # the same comparison with the matcher's labels
            ctx["alt"] = evaluate(base, cand, labels, cfg, args.config, DataQuality(), matcher, "matcher", rules)
    ctx["analysis"] = {
        "rank_profile": an.rank_profile(ev), "cumulative": an.cumulative(ev, cfg), "tradeoff": an.tradeoff(ev, cfg),
        "per_problem": an.per_problem_tests(ev), "kinds": an.kind_detection(ev), "detectable": an.detectable(ev),
        "priorities": an.priority_matrix(ev), "consistency": an.consistency(ev)}
    if not args.no_checks:
        checks = Checks(base, cand, labels, cfg, args.config, linker, source, rules, gold)
        ctx["calibration"] = an.calibrate(checks.run, base, cand)
        ctx["robustness"], ctx["loso"] = checks.robustness()
        ctx["variants"] = checks.variants()
        ctx["check_iterations"] = checks.cfg["bootstrap"]["iterations"]
    ctx["review_groups"] = review_groups(ev, cfg.get("noise", {}).get("transfer_iou", 0.5))
    os.makedirs(args.out, exist_ok=True)
    write_summary(os.path.join(args.out, "summary.md"), ev, cfg, labels, dq, ctx)
    write_findings_csv(os.path.join(args.out, "findings_scored.csv"), ev.scored)
    write_detection_csv(os.path.join(args.out, "issue_detection.csv"), ev.detection, labels, [base.name, cand.name])
    write_conflicts_csv(os.path.join(args.out, "label_conflicts.csv"), ev.scored)
    write_review_queue(os.path.join(args.out, "review_queue.csv"), ev, ctx["review_groups"])
    return ev.verdict


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    verdict = run(args)
    print(f"{verdict}\nWrote {os.path.relpath(args.out)}/summary.md and CSVs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
