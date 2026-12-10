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
from .load import DataQuality, Labels, PromptRuns, load_labels, load_prompt_runs
from .match import Matcher
from .noise import NoiseEstimate, Themes, annotate, recurring_rejections
from .metrics import Table, issue_detection, pooled
from .rejections import RejectionRules
from .sheets import score as score_sheets
from .report import write_conflicts_csv, write_detection_csv, write_findings_csv, write_summary
from .stats import Criterion, Result, aa_gap, judge, overall, paired_bootstrap, separated

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python3 -m critique_eval", description=__doc__.split("\n\n")[1])
    ap.add_argument("--baseline", default=os.path.join(ROOT, "runs", "a"), help="folder of the current prompt's runs")
    ap.add_argument("--candidate", default=os.path.join(ROOT, "runs", "b"), help="folder of the new prompt's runs")
    ap.add_argument("--labels", default=os.path.join(ROOT, "labels"))
    ap.add_argument("--config", default=os.path.join(ROOT, "config"))
    ap.add_argument("--prompts", default=os.path.join(ROOT, "prompts"), help="prompt files, to read each cap")
    ap.add_argument("--gold", default=os.path.join(ROOT, "answer_key", "gold_links.json"),
                    help="hand-checked answer key; used only if it covers every list of both prompts")
    ap.add_argument("--no-gold", action="store_true", help="ignore the answer key; the matcher labels everything")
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
    link_source: str = "matcher"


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


def evaluate(base: PromptRuns, cand: PromptRuns, labels: Labels, cfg: dict, config_dir: str,
             dq: DataQuality, linker=None, link_source: str = "matcher") -> Evaluation:
    """Score both prompts' findings and compare them on the criteria in cfg.

    linker decides which findings address which planted problem (default: the matcher)."""
    matcher = linker or Matcher(os.path.join(config_dir, "kinds.json"))
    rules = RejectionRules(os.path.join(config_dir, "rejection_rules.json"), labels.rejections, dq)
    scored = classify_all([base, cand], labels, matcher, rules)
    noise = annotate(scored, labels, Themes(os.path.join(config_dir, "themes.json")), cfg.get("noise", {}))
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
        cis = paired_bootstrap(matrices[(base.name, scope)], matrices[(cand.name, scope)],
                               [c.metric for c in crits], rate, bs["iterations"], bs["seed"], bs.get("ci", 0.95))
        for crit in crits:
            m = crit.metric
            b_runs = [v[m] for _, v in sorted(per_run[(base.name, scope)].items())]
            c_runs = [v[m] for _, v in sorted(per_run[(cand.name, scope)].items())]
            b_val, c_val = pooled_vals[(base.name, scope)][m], pooled_vals[(cand.name, scope)][m]
            results.append(Result(crit, b_runs, c_runs, b_val, c_val, c_val - b_val, cis[m],
                                  aa_gap(b_runs), aa_gap(c_runs), separated(b_runs, c_runs),
                                  judge(cis[m], crit.higher_is_better)))
    order = {(c["metric"], c["scope"]): i for i, c in enumerate(cfg["criteria"])}
    results.sort(key=lambda r: order.get((r.criterion.metric, "all" if r.criterion.scope == "all" else "budget"), 99))
    detection = issue_detection([base, cand], scored, labels)
    return Evaluation(base, cand, budget, results, overall(results), per_run, pooled_vals, scored,
                      detection, rr, table, noise, link_source)


def run(args: argparse.Namespace) -> str:
    with open(os.path.join(args.config, "eval.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    dq = DataQuality()
    labels = load_labels(args.labels, dq)
    base = load_prompt_runs(args.baseline, labels, dq, prompts_dir=args.prompts)
    cand = load_prompt_runs(args.candidate, labels, dq, prompts_dir=args.prompts)
    if cand.name == base.name:                       # e.g. comparing a prompt with itself
        cand.name += "_2"
    gold = None if args.no_gold else load_gold(args.gold)
    linker, source, reason = choose_links(gold, [base, cand], labels, args.config, dq)
    ev = evaluate(base, cand, labels, cfg, args.config, dq, linker, source)
    ctx = {"link_reason": reason, "prior_weight": cfg.get("noise", {}).get("prior_weight", 10)}
    audit_path = os.path.join(os.path.dirname(args.gold), "rule_recall_sample.json")
    if os.path.exists(audit_path):
        with open(audit_path, encoding="utf-8") as fh:
            ctx["rule_audit"] = json.load(fh)
    ctx["second_labeller"] = score_sheets()
    ctx["recurring_rejections"] = recurring_rejections(
        ev.scored, ev.noise.transfers, (data_name(base), data_name(cand)))
    if gold is not None:
        matcher = Matcher(os.path.join(args.config, "kinds.json"))
        ctx["agreement"] = compare_with_gold(gold, [base, cand], labels, matcher)
        ctx["adjudicated"] = gold.adjudicated
        if source == "answer key":                   # the same comparison with the matcher's labels
            ctx["alt"] = evaluate(base, cand, labels, cfg, args.config, DataQuality(), matcher, "matcher")
    os.makedirs(args.out, exist_ok=True)
    write_summary(os.path.join(args.out, "summary.md"), ev, cfg, labels, dq, ctx)
    write_findings_csv(os.path.join(args.out, "findings_scored.csv"), ev.scored)
    write_detection_csv(os.path.join(args.out, "issue_detection.csv"), ev.detection, labels, [base.name, cand.name])
    write_conflicts_csv(os.path.join(args.out, "label_conflicts.csv"), ev.scored)
    return ev.verdict


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    verdict = run(args)
    print(f"{verdict}\nWrote {os.path.relpath(args.out)}/summary.md and CSVs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
