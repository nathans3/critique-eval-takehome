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
import copy
import csv
import io
import os
import random
import re
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Dict, List, Optional, Tuple

from . import geometry as geo
from .classify import KNOWN_REJECTION, OTHER, classify_all, wilson
from .gold import Gold, GoldMatcher, list_key, load_gold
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


def _strata(labels, findings, links, matcher) -> Dict[str, List[Tuple[str, str]]]:
    """The kinds of (planted problem, finding) pair the links sheet samples from: the key's strong
    and partial links; pairs only the matcher links; and near-misses, where the finding names the
    planted element or overlaps its box but neither the key nor the matcher links them."""
    extra, named = set(), set()
    for f in findings.values():
        screen = labels.screens[f.screen]
        for m in matcher.match_all(f, screen):
            if (m.issue_id, f.finding_id) not in links:
                extra.add((m.issue_id, f.finding_id))
        text = norm(f"{f.element} {f.problem}")
        for i in screen.issues:
            key = (i.issue_id, f.finding_id)
            if key in links or key in extra:
                continue
            if any(k in text for k in element_keys(i.element)) or geo.iou(f.bbox, i.bbox) >= 0.2:
                named.add(key)
    return {"strong": sorted(k for k, t in links.items() if t == "strong"),
            "partial": sorted(k for k, t in links.items() if t == "partial"),
            "matcher only": sorted(extra), "near-miss": sorted(named)}


def _kr_worded(s) -> bool:
    """An 'other' finding about the kinds of element the known rejections cover."""
    return s.label == OTHER and any(w in norm(f"{s.finding.element} {s.finding.problem}") for w in KR_WORDS)


def make(out_dir: str = OUT, seed: int = 2028) -> List[str]:
    labels, runs, gold, rules, matcher = _load()
    findings = {f.finding_id: f for pr in runs for r in pr.run_ids() for f in pr.findings(r)}
    issues = {i.issue_id: i for s in labels.screens.values() for i in s.issues}
    links = _gold_links(gold, runs, labels)
    rng = random.Random(seed)

    st = _strata(labels, findings, links, matcher)
    negatives = rng.sample(st["matcher only"], min(10, len(st["matcher only"])))
    negatives += rng.sample(st["near-miss"], 20 - len(negatives))
    pairs = rng.sample(st["strong"], 20) + rng.sample(st["partial"], min(10, len(st["partial"]))) + negatives
    rng.shuffle(pairs)

    scored = classify_all(runs, labels, GoldMatcher(gold), rules)
    rows = [s for key in sorted(scored) for s in scored[key]]
    fired = sorted((s for s in rows if s.label == KNOWN_REJECTION), key=lambda s: s.finding.finding_id)
    plausible = sorted((s for s in rows if _kr_worded(s)), key=lambda s: s.finding.finding_id)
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

def kappa(a: List[str], b: List[str], w: Optional[List[float]] = None) -> float:
    """Cohen's kappa for two labellers over the same items; w optionally weights the items
    (e.g. 1/size of a group of near-identical items, so each group counts once)."""
    w = w or [1.0] * len(a)
    n = sum(w)
    if not a or n == 0:
        return float("nan")
    po = sum(wi for x, y, wi in zip(a, b, w) if x == y) / n
    ca, cb = Counter(), Counter()
    for x, y, wi in zip(a, b, w):
        ca[x] += wi
        cb[y] += wi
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


def link_cases(rows: List[Dict[str, str]]) -> Dict[str, int]:
    """item -> case number. Rows that pair the same planted problem with a finding about the same
    element (from different runs; critics repeat themselves) are one case. Elements are compared
    after dropping quotes, a leading "the" and parentheticals such as "(Building)"."""
    def element(r):
        el = re.sub(r"\([^)]*\)", " ", norm(r["finding_element"]))
        el = re.sub(r"[\"'.,:;]", " ", el)
        return re.sub(r"^the ", "", re.sub(r"\s+", " ", el).strip())
    keys: Dict[tuple, int] = {}
    return {r["item"]: keys.setdefault((r["planted_id"], element(r)), len(keys)) for r in rows}


def score(out_dir: str = OUT, scored=None) -> Optional[str]:
    """Markdown report of agreement, or None if neither sheet has answers yet. Given the
    evaluation's scored findings (with their rejection estimates), it also projects 'likely
    rejected' onto the second labeller's rule answers."""
    links_path, rej_path = os.path.join(out_dir, LINKS), os.path.join(out_dir, REJECTIONS)
    if not (_has_answers(links_path, "your_label") or _has_answers(rej_path, "your_rule")):
        return None
    labels, runs, gold, rules, matcher = _load()
    findings = {f.finding_id: f for pr in runs for r in pr.run_ids() for f in pr.findings(r)}
    links = _gold_links(gold, runs, labels)
    out = ["## Agreement with a second labeller\n"]

    if _has_answers(links_path, "your_label"):
        rows = _read_rows(links_path)
        case_of = link_cases(rows)
        ours, theirs, mine, cases, keys, bad, blank, dis = [], [], [], [], [], [], [], []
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
            ours.append(o), theirs.append(t), mine.append(mt), cases.append(case_of[r["item"]])
            keys.append((iid, r["finding_id"]))
            if o != t:
                dis.append(f"{r['item']} {r['finding_id']}→{iid}: key {o}, second labeller {t}"
                           + (f" ({r['your_note']})" if r.get("your_note") else ""))
        n = len(ours)
        bin_ = lambda xs: ["link" if x != "none" else "none" for x in xs]
        out.append(f"Planted-problem links ({n} pairs answered"
                   + (f"; left blank: {', '.join(blank)}" if blank else "")
                   + (f"; unreadable answers skipped: {', '.join(bad)}" if bad else "") + "):\n")
        size = Counter(cases)
        wts = [1 / size[c] for c in cases]
        n_cases = len(size)
        out.append("| Compared | Exact agreement | Cohen's κ (strong/partial/none) | κ (link / no link) | "
                   f"κ, each repeated case once ({n_cases} cases) |")
        out.append("|---|---|---|---|---|")
        for name, a, b in (("answer key vs second labeller", ours, theirs), ("matcher vs second labeller", mine, theirs),
                           ("answer key vs matcher", ours, mine)):
            agree = sum(x == y for x, y in zip(a, b))
            out.append(f"| {name} | {agree}/{n} | {kappa(a, b):.2f} | {kappa(bin_(a), bin_(b)):.2f} | "
                       f"{kappa(a, b, wts):.2f} |")
        multi = [c for c, k in size.items() if k > 1]
        consistent = sum(1 for c in multi if len({t for t, cc in zip(theirs, cases) if cc == c}) == 1)
        out.append(f"\nRepeated cases: {len(multi)} planted problems are paired with the same element in several rows "
                   f"(the critic repeats itself across runs; {sum(size[c] for c in multi)} rows in all). The last "
                   f"column weights each row by 1/(rows in its case) so each case counts once. The second labeller "
                   f"answered {consistent} of these {len(multi)} cases the same way every time.\n")
        out.append("Disagreements with the answer key: " + ("; ".join(dis) if dis else "none") + ".\n")
        out.extend(_weighted_links(_strata(labels, findings, links, matcher), keys, ours, mine, theirs))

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
        out.extend(_projected_rejections(runs, labels, gold, rules, rows, scored))
    return "\n".join(out)


def _weighted_links(st, keys, ours, mine, theirs) -> List[str]:
    """The sheet over-samples hard pairs, so raw agreement understates it. Each sampled row stands
    for its kind of pair; this weights the rows back to every pair in the data."""
    kind = {k: name for name, ks in st.items() for k in ks}
    per: Dict[str, List[Tuple[bool, bool, bool]]] = defaultdict(list)
    for k, o, m, t in zip(keys, ours, mine, theirs):
        per[kind.get(k, "unknown")].append((o != "none", m != "none", t != "none"))
    if "unknown" in per:
        return ["Weighted agreement: skipped, because some sheet rows no longer fall in any sampled group "
                "(the answer key or the matcher changed since the sheet was made).\n"]
    if any(st[g] and not per.get(g) for g in st):
        return ["Weighted agreement: needs at least one answered row from each group of pairs.\n"]
    ratio = lambda x, y: f"{x / y:.2f}" if y else "–"
    est = lambda pick: sum(len(st[g]) * sum(1 for x in xs if pick(x)) / len(xs) for g, xs in per.items())
    out = ["Weighted to every pair in the data (each row stands for its group):\n",
           "| Group | Pairs in the data | Rows answered | Second labeller: strong / partial / none |",
           "|---|---|---|---|"]
    tiers = defaultdict(Counter)
    for k, t in zip(keys, theirs):
        tiers[kind[k]][t] += 1
    for g in st:
        c = tiers[g]
        out.append(f"| {g} | {len(st[g])} | {len(per.get(g, []))} | {c['strong']} / {c['partial']} / {c['none']} |")
    theirs_n = est(lambda x: x[2])
    out += ["", "| Compared with the second labeller | Links | Precision (they agree a link exists) | "
                "Recall (share of their links it makes) |", "|---|---|---|---|"]
    for name, i in (("answer key", 0), ("matcher", 1)):
        made, both = est(lambda x: x[i]), est(lambda x: x[i] and x[2])
        out.append(f"| {name} | {made:.0f} | {ratio(both, made)} | {ratio(both, theirs_n)} |")
    nm = per.get("near-miss", [])
    note = ""
    if nm and theirs_n:
        k = sum(1 for x in nm if x[2])
        lo, hi = wilson(k, len(nm))
        rest = theirs_n - len(st["near-miss"]) * k / len(nm)
        key_both = est(lambda x: x[0] and x[2])
        r_hi, r_lo = (key_both / (rest + len(st["near-miss"]) * p) for p in (lo, hi))
        note = (f" The near-miss rate rests on {len(nm)} rows ({k} linked; 95% CI {lo:.0%}–{hi:.0%}), so the answer "
                f"key's recall against the second labeller lies roughly between {r_lo:.2f} and {r_hi:.2f}.")
    out.append(f"\nThe second labeller would link about {theirs_n:.0f} pairs where the answer key links "
               f"{len(st['strong']) + len(st['partial'])}." + note + "\n")
    return out


def _projected_rejections(runs, labels, gold, rules, rows, evaluated=None) -> List[str]:
    """Known rejections per run if the second labeller's rates held for every finding of each kind:
    rule hits they confirm, and near-misses (findings about the same kinds of element) they flag."""
    scored = {s.finding.finding_id: s for v in classify_all(runs, labels, GoldMatcher(gold), rules).values()
              for s in v}
    pools, n_runs = defaultdict(Counter), {pr.name: len(pr.run_ids()) for pr in runs}
    for s in scored.values():
        if s.label == KNOWN_REJECTION:
            pools[s.finding.prompt]["hit"] += 1
        elif _kr_worded(s):
            pools[s.finding.prompt]["near"] += 1
    tally = defaultdict(lambda: [0, 0])          # (prompt, group) -> [flagged by the second labeller, rows]
    for r in rows:
        t = _norm_rule(r.get("your_rule", ""))
        s = scored.get(r["finding_id"])
        if t is None or s is None or not r.get("your_rule", "").strip():
            continue
        g = "hit" if s.label == KNOWN_REJECTION else "near"
        for p in (s.finding.prompt, "all"):
            tally[(p, g)][0] += t != "none"
            tally[(p, g)][1] += 1
    if not all(tally[("all", g)][1] for g in ("hit", "near")):
        return []
    rate = lambda p, g: tally[(p, g)][0] / tally[(p, g)][1] if tally[(p, g)][1] else float("nan")
    fmt = lambda p, g: f"{tally[(p, g)][0]}/{tally[(p, g)][1]}"
    out = ["Known rejections per run, projected from the second labeller's answers (rule hits × the share "
           "they confirm + near-misses × the share they flag):\n",
           "| Prompt | Rule hits confirmed | Near-misses flagged | Rules (as reported) | Projected, pooled rates | "
           "Projected, this prompt's own rates |", "|---|---|---|---|---|---|"]
    proj = {}
    for pr in runs:
        p, n = pr.name, n_runs[pr.name]
        hit, near = pools[p]["hit"] / n, pools[p]["near"] / n
        proj[p] = (hit, hit * rate("all", "hit") + near * rate("all", "near"), hit * rate(p, "hit") + near * rate(p, "near"))
        out.append(f"| {p} | {fmt(p, 'hit')} | {fmt(p, 'near')} | {proj[p][0]:.1f} | {proj[p][1]:.1f} | {proj[p][2]:.1f} |")
    if len(runs) == 2:
        a, b = (proj[pr.name] for pr in runs)
        gaps = [b[i] - a[i] for i in range(3)]
        (hl, hh), (nl, nh) = wilson(*tally[("all", "hit")]), wilson(*tally[("all", "near")])
        out.append(f"\nGap ({runs[1].name} − {runs[0].name}): {gaps[0]:.1f} by the rules, {gaps[1]:.1f} with pooled "
                   f"rates, {gaps[2]:.1f} with each prompt's own rates. Pooled, the second labeller confirms "
                   f"{fmt('all', 'hit')} rule hits (95% CI {hl:.0%}–{hh:.0%}) and flags {fmt('all', 'near')} "
                   f"near-misses ({nl:.0%}–{nh:.0%}); the per-prompt rates rest on "
                   + ", ".join(f"{tally[(pr.name, g)][1]}" for pr in runs for g in ("hit", "near"))
                   + " rows, so they are very uncertain.\n")
    if evaluated:
        out.extend(_projected_likely(evaluated, tally, rate))
    return out


def _projected_likely(evaluated, tally, rate) -> List[str]:
    """'Likely rejected' per run (known rejections + each other finding's chance of rejection),
    with rule hits and near-misses re-weighted by the second labeller's answers. A rule hit they
    don't confirm gets the average estimated chance of an unjudged finding."""
    sc = [s for v in evaluated.values() for s in v]
    order = [p for p in dict.fromkeys(s.finding.prompt for s in sc) if tally[(p, "hit")][1] and tally[(p, "near")][1]]
    model = [s.p_reject for s in sc if s.p_source == "model"]
    if len(order) != 2 or not model:
        return []
    q = sum(model) / len(model)
    n_runs = Counter(p for p, _ in {(s.finding.prompt, s.finding.run) for s in sc})

    def total(p, r_hit, r_near):
        t = 0.0
        for s in sc:
            if s.finding.prompt != p:
                continue
            if s.label == KNOWN_REJECTION:
                t += r_hit + (1 - r_hit) * q
            elif _kr_worded(s):
                t += r_near + (1 - r_near) * s.p_reject
            else:
                t += s.p_reject
        return t / n_runs[p]
    v = {p: (total(p, 1, 0), total(p, rate("all", "hit"), rate("all", "near")), total(p, rate(p, "hit"), rate(p, "near")))
         for p in order}
    a, b = order
    return [f"'Likely rejected' per run on the same projections ({a} / {b}): as reported {v[a][0]:.1f} / {v[b][0]:.1f} "
            f"(gap {v[b][0] - v[a][0]:.1f}); pooled rates {v[a][1]:.1f} / {v[b][1]:.1f} (gap {v[b][1] - v[a][1]:.1f}); "
            f"each prompt's own rates {v[a][2]:.1f} / {v[b][2]:.1f} (gap {v[b][2] - v[a][2]:.1f}). A rule hit the second "
            f"labeller doesn't confirm counts at the average estimated chance, {q:.0%}.\n"]


def second_labeller_gold(gold: Optional[Gold], prompts, out_dir: str = OUT) -> Tuple[Optional[Gold], int]:
    """A copy of the answer key with the second labeller's answers in place of the key's on the
    pairs they labelled (those in these prompts' data), and how many pairs that was."""
    path = os.path.join(out_dir, LINKS)
    if gold is None or not _has_answers(path, "your_label"):
        return None, 0
    findings = {f.finding_id: f for pr in prompts for r in pr.run_ids() for f in pr.findings(r)}
    links, n = copy.deepcopy(gold.links), 0
    for r in _read_rows(path):
        t, f = _norm_label(r.get("your_label", "")), findings.get(r.get("finding_id", ""))
        if not r.get("your_label", "").strip() or t is None or f is None:
            continue
        d = links.setdefault(list_key(f.prompt, f.run), {}).setdefault(r["planted_id"], {})
        if t == "none":
            d.pop(f.finding_id, None)
        else:
            d[f.finding_id] = t
        n += 1
    return replace(gold, links=links), n


def near_miss_gold(gold: Gold, prompts, labels, matcher) -> Tuple[Gold, int]:
    """A deliberately loose answer key: every pair the key leaves out but the matcher links, or whose
    finding names the planted element, counts as a strong link. A bound on how strict the key is."""
    findings = {f.finding_id: f for pr in prompts for r in pr.run_ids() for f in pr.findings(r)}
    st = _strata(labels, findings, _gold_links(gold, prompts, labels), matcher)
    links = copy.deepcopy(gold.links)
    added = st["matcher only"] + st["near-miss"]
    for iid, fid in added:
        f = findings[fid]
        links.setdefault(list_key(f.prompt, f.run), {}).setdefault(iid, {})[fid] = "strong"
    return replace(gold, links=links), len(added)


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
