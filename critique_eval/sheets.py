"""Blind labelling sheets for a second labeller, and how well their answers agree with ours.

    python3 -m critique_eval.sheets make     # writes labelling/links_sheet.csv and rejections_sheet.csv
    python3 -m critique_eval.sheets score    # compares the filled-in sheets with the answer key and the rules

The answer key (answer_key/gold_links.json) and the rejection rules were written by one
labeller. These sheets measure how far a second person agrees, on the cases that matter:
  links_sheet.csv       50 (planted problem, finding) pairs: 20 the key calls strong, 10 partial,
                        20 hard negatives (same screen, and the matcher links them or the finding
                        names the planted element). Answer strong / partial / none.
  rejections_sheet.csv  30 findings: 15 a rejection rule caught, 15 'other' findings about the
                        kinds of elements the rules cover. Answer the known rejection that applies
                        (kr-01 ... kr-14) or none.
Rows are shuffled and carry no answers. `make` refuses to overwrite a sheet with answers in it.
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import random
import sys
from collections import Counter
from typing import Dict, List, Optional, Tuple

from . import geometry as geo
from .classify import KNOWN_REJECTION, OTHER, classify_all
from .gold import GoldMatcher, load_gold
from .load import DataQuality, load_labels, load_prompt_runs
from .match import Matcher
from .rejections import RejectionRules
from .text import element_keys, norm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "labelling")
LINKS, REJECTIONS = "links_sheet.csv", "rejections_sheet.csv"
LINK_COLS = ["item", "screen", "screenshot", "planted_id", "planted_element", "planted_problem", "finding_id",
             "finding_element", "finding_problem", "your_label", "your_note"]
REJ_COLS = ["item", "screen", "screenshot", "finding_id", "element", "problem", "your_rule", "your_note"]
KR_WORDS = ["icon", "avatar", "tab", "dots", "empty", "blank", "header", "search", "cart", "heart", "menu",
            "hamburger", "kebab", "share", "toolbar", "colour block", "color block", "gradient", "chart", "bars"]


def _load():
    dq = DataQuality()
    labels = load_labels(os.path.join(ROOT, "labels"), dq)
    runs = [load_prompt_runs(os.path.join(ROOT, "runs", p), labels, dq) for p in "ab"]
    gold = load_gold(os.path.join(ROOT, "answer_key", "gold_links.json"))
    rules = RejectionRules(os.path.join(ROOT, "config", "rejection_rules.json"), labels.rejections, dq)
    matcher = Matcher(os.path.join(ROOT, "config", "kinds.json"))
    return labels, runs, gold, rules, matcher


def _gold_links(gold, runs, labels) -> Dict[Tuple[str, str], str]:
    """(issue, finding) -> tier for every link in the key."""
    out = {}
    for pr in runs:
        for run in pr.run_ids():
            for sid, findings in pr.runs[run].items():
                if findings is None or not labels.screens[sid].issues:
                    continue
                for iid, d in gold.list_links(pr.name, run, labels.screens[sid]).items():
                    for fid, t in d.items():
                        out[(iid, fid)] = t
    return out


def _read_rows(path: str) -> List[Dict[str, str]]:
    """A sheet's rows however a spreadsheet app saved it: UTF-8 with or without a byte-order
    mark (Excel's "CSV UTF-8") or a legacy Windows/Mac encoding; comma, semicolon or tab
    separated. Only the answer columns and the ids need to survive; they are plain ASCII."""
    with open(path, "rb") as fh:
        raw = fh.read()
    text = ""
    for enc in ("utf-8-sig", "cp1252", "mac_roman"):      # mac_roman decodes any bytes: the last resort
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    header = text.split("\n", 1)[0]
    delim = max(",;\t", key=header.count)
    return [{k.strip(): (v or "") for k, v in row.items() if isinstance(k, str)}
            for row in csv.DictReader(io.StringIO(text, newline=""), delimiter=delim)]


def _has_answers(path: str, col: str) -> bool:
    if not os.path.exists(path):
        return False
    return any((row.get(col) or "").strip() for row in _read_rows(path))


def make(out_dir: str = OUT, seed: int = 2028) -> List[str]:
    labels, runs, gold, rules, matcher = _load()
    findings = {f.finding_id: f for pr in runs for r in pr.run_ids() for f in pr.findings(r)}
    issues = {i.issue_id: i for s in labels.screens.values() for i in s.issues}
    links = _gold_links(gold, runs, labels)
    rng = random.Random(seed)

    strong = sorted(k for k, t in links.items() if t == "strong")
    partial = sorted(k for k, t in links.items() if t == "partial")
    matcher_extra, named = set(), set()
    for f in findings.values():
        screen = labels.screens[f.screen]
        for m in matcher.match_all(f, screen):
            if (m.issue_id, f.finding_id) not in links:
                matcher_extra.add((m.issue_id, f.finding_id))
        text = norm(f"{f.element} {f.problem}")
        for i in screen.issues:
            key = (i.issue_id, f.finding_id)
            if key in links or key in matcher_extra:
                continue
            if any(k in text for k in element_keys(i.element)) or geo.iou(f.bbox, i.bbox) >= 0.2:
                named.add(key)
    negatives = rng.sample(sorted(matcher_extra), min(10, len(matcher_extra)))
    negatives += rng.sample(sorted(named), 20 - len(negatives))
    pairs = rng.sample(strong, 20) + rng.sample(partial, min(10, len(partial))) + negatives
    rng.shuffle(pairs)

    scored = classify_all(runs, labels, GoldMatcher(gold), rules)
    rows = [s for key in sorted(scored) for s in scored[key]]
    fired = sorted((s for s in rows if s.label == KNOWN_REJECTION), key=lambda s: s.finding.finding_id)
    plausible = sorted((s for s in rows if s.label == OTHER and any(
        w in norm(f"{s.finding.element} {s.finding.problem}") for w in KR_WORDS)), key=lambda s: s.finding.finding_id)
    picks = rng.sample(fired, 15) + rng.sample(plausible, 15)
    rng.shuffle(picks)

    os.makedirs(out_dir, exist_ok=True)
    written = []
    path = os.path.join(out_dir, LINKS)
    if _has_answers(path, "your_label"):
        print(f"{path} already has answers; not overwritten.")
    else:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(LINK_COLS)
            for n, (iid, fid) in enumerate(pairs, 1):
                i, f = issues[iid], findings[fid]
                w.writerow([f"L{n:02d}", f.screen, f"screens/{f.screen}.png", iid, i.element, i.description, fid,
                            f.element, f.problem, "", ""])
        written.append(path)
    path = os.path.join(out_dir, REJECTIONS)
    if _has_answers(path, "your_rule"):
        print(f"{path} already has answers; not overwritten.")
    else:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(REJ_COLS)
            for n, s in enumerate(picks, 1):
                f = s.finding
                w.writerow([f"R{n:02d}", f.screen, f"screens/{f.screen}.png", f.finding_id, f.element, f.problem, "", ""])
        written.append(path)
    return written


# -- scoring ---------------------------------------------------------------------------------

def kappa(a: List[str], b: List[str]) -> float:
    """Cohen's kappa for two labellers over the same items."""
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def _norm_label(v: str) -> Optional[str]:
    v = (v or "").strip().casefold()
    return {"s": "strong", "strong": "strong", "p": "partial", "partial": "partial", "n": "none",
            "none": "none", "no": "none", "-": "none"}.get(v)


def _norm_rule(v: str) -> Optional[str]:
    v = (v or "").strip().casefold().replace(" ", "")
    if v in ("none", "no", "n", "-", "0"):
        return "none"
    if v.isdigit():                                      # "2" for kr-02
        return f"kr-{int(v):02d}"
    if v.startswith("kr-") or v.startswith("kr"):
        digits = "".join(ch for ch in v if ch.isdigit())
        return f"kr-{int(digits):02d}" if digits else None
    return None


def score(out_dir: str = OUT) -> Optional[str]:
    """Markdown report of agreement, or None if neither sheet has answers yet."""
    links_path, rej_path = os.path.join(out_dir, LINKS), os.path.join(out_dir, REJECTIONS)
    if not (_has_answers(links_path, "your_label") or _has_answers(rej_path, "your_rule")):
        return None
    labels, runs, gold, rules, matcher = _load()
    findings = {f.finding_id: f for pr in runs for r in pr.run_ids() for f in pr.findings(r)}
    links = _gold_links(gold, runs, labels)
    out = ["## Agreement with a second labeller\n"]

    if _has_answers(links_path, "your_label"):
        rows = _read_rows(links_path)
        ours, theirs, mine, bad, blank, dis = [], [], [], [], [], []
        for r in rows:
            if not r.get("your_label", "").strip():
                blank.append(r["item"])
                continue
            t = _norm_label(r["your_label"])
            if t is None:
                bad.append(f"{r['item']} ({r['your_label'].strip()!r})")
                continue
            iid = r["planted_id"]
            o = links.get((iid, r["finding_id"]), "none")
            f = findings[r["finding_id"]]
            mt = next((m.tier for m in matcher.match_all(f, labels.screens[f.screen]) if m.issue_id == iid), "none")
            ours.append(o), theirs.append(t), mine.append(mt)
            if o != t:
                dis.append(f"{r['item']} {r['finding_id']}→{iid}: key {o}, second labeller {t}"
                           + (f" ({r['your_note']})" if r.get("your_note") else ""))
        n = len(ours)
        bin_ = lambda xs: ["link" if x != "none" else "none" for x in xs]
        out.append(f"Planted-problem links ({n} pairs answered"
                   + (f"; left blank: {', '.join(blank)}" if blank else "")
                   + (f"; unreadable answers skipped: {', '.join(bad)}" if bad else "") + "):\n")
        out.append("| Compared | Exact agreement | Cohen's κ (strong/partial/none) | κ (link / no link) |")
        out.append("|---|---|---|---|")
        for name, a, b in (("answer key vs second labeller", ours, theirs), ("matcher vs second labeller", mine, theirs),
                           ("answer key vs matcher", ours, mine)):
            agree = sum(x == y for x, y in zip(a, b))
            out.append(f"| {name} | {agree}/{n} | {kappa(a, b):.2f} | {kappa(bin_(a), bin_(b)):.2f} |")
        out.append("\nDisagreements with the answer key: " + ("; ".join(dis) if dis else "none") + ".\n")

    if _has_answers(rej_path, "your_rule"):
        rows = _read_rows(rej_path)
        ours, theirs, bad, blank, dis = [], [], [], [], []
        for r in rows:
            if not r.get("your_rule", "").strip():
                blank.append(r["item"])
                continue
            t = _norm_rule(r["your_rule"])
            if t is None:
                bad.append(f"{r['item']} ({r['your_rule'].strip()!r})")
                continue
            hits = rules.check(findings[r["finding_id"]])
            o = hits[0].rule_id if hits else "none"
            ours.append(o), theirs.append(t)
            if o != t:
                dis.append(f"{r['item']} {r['finding_id']}: rules {o}, second labeller {t}"
                           + (f" ({r['your_note']})" if r.get("your_note") else ""))
        n = len(ours)
        bin_ = lambda xs: ["rejection" if x != "none" else "none" for x in xs]
        same_any = sum(x == y for x, y in zip(bin_(ours), bin_(theirs)))
        out.append(f"Known rejections ({n} findings answered"
                   + (f"; left blank: {', '.join(blank)}" if blank else "")
                   + (f"; unreadable answers skipped: {', '.join(bad)}" if bad else "") + "): the rules and the second "
                   f"labeller agree on whether any known rejection applies for {same_any}/{n} "
                   f"(κ {kappa(bin_(ours), bin_(theirs)):.2f}) and on the exact rule for "
                   f"{sum(x == y for x, y in zip(ours, theirs))}/{n} (κ {kappa(ours, theirs):.2f}).\n")
        out.append("Disagreements: " + ("; ".join(dis) if dis else "none") + ".\n")
    return "\n".join(out)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m critique_eval.sheets", description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["make", "label", "score"],
                    help="make: write blank sheets; label: open the click-through labelling page; "
                         "score: compare the answers with the answer key, matcher and rules")
    ap.add_argument("--dir", default=OUT)
    ap.add_argument("--port", type=int, default=8765, help="label: local port (the next free one is used if taken)")
    ap.add_argument("--no-open", action="store_true", help="label: don't open a browser tab")
    args = ap.parse_args(argv)
    if args.command == "label":
        from .label_app import serve
        serve(args.dir, args.port, not args.no_open)
        return 0
    if args.command == "make":
        for p in make(args.dir):
            print(f"Wrote {os.path.relpath(p)}")
        return 0
    report = score(args.dir)
    if report is None:
        print("No answers yet: fill in your_label / your_rule in the sheets first.")
        return 1
    with open(os.path.join(args.dir, "agreement.md"), "w", encoding="utf-8") as fh:
        fh.write(report)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
