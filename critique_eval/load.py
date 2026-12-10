"""Load critic runs and labels, validate them, and normalise what we can.

Nothing is dropped silently: every repair or oddity is recorded in a
`DataQuality` log, which ends up in results/summary.md.

Expected layout:
    runs/<prompt>/run_<n>/<screen>.json   {"screen", "prompt", "run", "findings": [...]}
    labels/planted.json                   screens and their planted issues
    labels/known_rejections.json          the designer's standing "don't flag this" list
    labels/reviewed_*.jsonl               per-finding designer verdicts (any number of files)
    prompts/prompt_<prompt>.md            optional; "at most N" gives the prompt's finding cap
"""
from __future__ import annotations

import glob
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from html import unescape
from typing import Dict, List, Optional, Tuple

from .geometry import BBox
from .text import alnum_len, norm, quoted, strip_ellipsis

PRIORITIES = ("P0", "P1", "hygiene")
CATEGORIES = ("contrast", "hierarchy", "spacing", "alignment", "consistency",
              "clarity", "sizing", "other")
_PRIORITY_ALIASES = {"p0": "P0", "p1": "P1", "hygiene": "hygiene", "p2": "hygiene"}


@dataclass
class DataQuality:
    """Collects data problems as (code, where, message). Codes are stable strings
    so the summary can count them."""
    items: List[Tuple[str, str, str]] = field(default_factory=list)

    def add(self, code: str, where: str, message: str) -> None:
        self.items.append((code, where, message))

    def counts(self) -> Counter:
        return Counter(code for code, _, _ in self.items)


@dataclass
class Finding:
    finding_id: str
    prompt: str
    run: int
    screen: str
    rank: int                 # 1-based position in the critic's list
    priority: str             # P0 | P1 | hygiene | unknown
    category: str
    element: str
    bbox: Optional[BBox]
    problem: str
    fix: str
    why: str


@dataclass
class Issue:
    issue_id: str
    screen: str
    kind: str
    element: str
    bbox: Optional[BBox]
    severity: str
    description: str


@dataclass
class Screen:
    screen_id: str
    product: str
    name: str
    viewport: str
    image_size: Tuple[int, int]
    issues: List[Issue]


@dataclass
class PromptRuns:
    """All runs of one prompt. runs[run][screen] is the list of findings, or None
    when that screen's file is missing or unreadable (missing != zero findings)."""
    name: str
    path: str
    cap: Optional[int]
    runs: Dict[int, Dict[str, Optional[List[Finding]]]]

    def run_ids(self) -> List[int]:
        return sorted(self.runs)

    def findings(self, run: int) -> List[Finding]:
        out: List[Finding] = []
        for screen in sorted(self.runs[run]):
            out.extend(self.runs[run][screen] or [])
        return out


@dataclass
class Review:
    finding_id: str
    verdict: str              # confirmed | rejected
    note: Optional[str]


@dataclass
class Labels:
    screens: Dict[str, Screen]
    rejections: List[dict]
    reviews: Dict[str, Review]


# --------------------------------------------------------------------------- labels

def _to_bbox(value, where: str, dq: DataQuality, image_size=None) -> Optional[BBox]:
    if value is None:
        return None
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)):
        dq.add("bbox_invalid", where, f"bbox {value!r} is not [x, y, w, h]; treated as null")
        return None
    x, y, w, h = (int(round(v)) for v in value)
    if w <= 0 or h <= 0:
        dq.add("bbox_invalid", where, f"bbox {value!r} has no area; treated as null")
        return None
    if image_size and (x < 0 or y < 0 or x + w > image_size[0] + 2 or y + h > image_size[1] + 2):
        dq.add("bbox_out_of_bounds", where, f"bbox {value!r} extends outside the {image_size} image")
    return (x, y, w, h)


def load_labels(labels_dir: str, dq: DataQuality) -> Labels:
    with open(os.path.join(labels_dir, "planted.json"), encoding="utf-8") as fh:
        planted = json.load(fh)
    screens: Dict[str, Screen] = {}
    for sid, info in sorted(planted.items()):
        size = tuple(info.get("image_size") or (0, 0))
        issues = []
        for raw in info.get("issues", []):
            iid = raw.get("issue_id", f"{sid}-?")
            issues.append(Issue(
                issue_id=iid, screen=sid, kind=raw.get("kind", "unknown"),
                element=raw.get("element", ""), severity=raw.get("severity", "P1"),
                bbox=_to_bbox(raw.get("bbox"), iid, dq, size),
                description=raw.get("description", ""),
            ))
        screens[sid] = Screen(sid, info.get("product", ""), info.get("screen", ""),
                              info.get("viewport", "desktop"), size, issues)

    with open(os.path.join(labels_dir, "known_rejections.json"), encoding="utf-8") as fh:
        rejections = json.load(fh)

    reviews: Dict[str, Review] = {}
    for path in sorted(glob.glob(os.path.join(labels_dir, "reviewed_*.jsonl"))):
        with open(path, encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                where = f"{os.path.basename(path)}:{line_no}"
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as e:
                    dq.add("review_unparseable", where, str(e))
                    continue
                verdict = str(row.get("verdict", "")).strip().casefold()
                if verdict not in ("confirmed", "rejected"):
                    dq.add("review_bad_verdict", where, f"verdict {row.get('verdict')!r} ignored")
                    continue
                fid = row.get("finding_id")
                if fid in reviews:
                    dq.add("review_duplicate", where, f"second verdict for {fid}; keeping the first")
                    continue
                reviews[fid] = Review(fid, verdict, row.get("note"))
    return Labels(screens, rejections, reviews)


# --------------------------------------------------------------------------- runs

def prompt_cap(prompts_dir: Optional[str], prompt: str) -> Optional[int]:
    """Read 'at most N' from prompts/prompt_<prompt>.md, if that file exists."""
    if not prompts_dir:
        return None
    path = os.path.join(prompts_dir, f"prompt_{prompt}.md")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        m = re.search(r"at most (\d+)", fh.read(), re.IGNORECASE)
    return int(m.group(1)) if m else None


def _normalise_finding(raw: dict, prompt: str, run: int, screen: Screen, rank: int,
                       where: str, dq: DataQuality) -> Finding:
    fid = raw.get("finding_id")
    if not isinstance(fid, str) or not fid.strip():
        fid = f"{prompt}{run}-{screen.screen_id}-{rank}"
        dq.add("finding_id_missing", where, f"no finding_id; using {fid}")
    priority_raw = raw.get("priority")
    priority = _PRIORITY_ALIASES.get(str(priority_raw).strip().casefold())
    if priority is None:
        dq.add("priority_unknown", f"{where} {fid}", f"priority {priority_raw!r} not recognised")
        priority = "unknown"
    elif priority != priority_raw:
        dq.add("priority_normalised", f"{where} {fid}", f"priority {priority_raw!r} -> {priority}")
    category = str(raw.get("category") or "").strip().casefold()
    if category not in CATEGORIES:
        dq.add("category_unknown", f"{where} {fid}", f"category {raw.get('category')!r} -> other")
        category = "other"
    if raw.get("bbox") is None:
        dq.add("bbox_null", f"{where} {fid}", "bbox is null (allowed; text matching only)")
    for key in ("element", "problem"):
        if not raw.get(key):
            dq.add("field_missing", f"{where} {fid}", f"'{key}' is empty")
    return Finding(
        finding_id=fid, prompt=prompt, run=run, screen=screen.screen_id, rank=rank,
        priority=priority, category=category, element=str(raw.get("element") or ""),
        bbox=_to_bbox(raw.get("bbox"), f"{where} {fid}", dq, screen.image_size),
        problem=str(raw.get("problem") or ""), fix=str(raw.get("fix") or ""),
        why=str(raw.get("why") or ""),
    )


def screen_text(html: str) -> str:
    """Normalised visible text of a screen's HTML, plus the attributes a critic may quote
    (placeholder, alt, aria-label, title, value)."""
    html = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    attrs = re.findall(r'(?i)\b(?:placeholder|alt|aria-label|title|value)\s*=\s*"([^"]*)"', html)
    text = re.sub(r"<[^>]+>", " ", html)
    return norm(unescape(text + " " + " ".join(attrs)))


def check_quotes(pr: "PromptRuns", screens_dir: str, dq: DataQuality) -> None:
    """Warn when a finding quotes on-screen text that is not on the screen: the critic may be
    describing something that isn't there, and text-based matching can't be trusted for it."""
    texts: Dict[str, Optional[str]] = {}
    for run, by_screen in sorted(pr.runs.items()):
        for sid, findings in sorted(by_screen.items()):
            if sid not in texts:
                path = os.path.join(screens_dir, f"{sid}.html")
                texts[sid] = None
                if os.path.exists(path):
                    with open(path, encoding="utf-8") as fh:
                        texts[sid] = screen_text(fh.read())
            page = texts[sid]
            if page is None or not findings:
                continue
            squashed = page.replace(" ", "")
            for f in findings:
                for q in quoted(norm(f.element)):
                    q = strip_ellipsis(q)
                    if alnum_len(q) >= 3 and q not in page and q.replace(" ", "") not in squashed:
                        dq.add("quote_not_on_screen", f.finding_id, f'quotes "{q}", which is not in {sid}.html')


def load_prompt_runs(runs_dir: str, labels: Labels, dq: DataQuality,
                     prompts_dir: Optional[str] = None) -> PromptRuns:
    runs_dir = runs_dir.rstrip("/")
    prompt = os.path.basename(runs_dir)
    cap = prompt_cap(prompts_dir, prompt)
    runs: Dict[int, Dict[str, Optional[List[Finding]]]] = {}
    seen_ids: Dict[str, str] = {}

    run_dirs = []
    for d in sorted(os.listdir(runs_dir)):
        m = re.fullmatch(r"run_(\d+)", d)
        if m and os.path.isdir(os.path.join(runs_dir, d)):
            run_dirs.append((int(m.group(1)), os.path.join(runs_dir, d)))
        elif not d.startswith("."):
            dq.add("unexpected_path", os.path.join(runs_dir, d), "not a run_<n> folder; ignored")
    if not run_dirs:
        raise FileNotFoundError(f"no run_<n> folders under {runs_dir}")

    for run, run_dir in run_dirs:
        per_screen: Dict[str, Optional[List[Finding]]] = {}
        present = {f[:-5] for f in os.listdir(run_dir) if f.endswith(".json")}
        for extra in sorted(present - set(labels.screens)):
            dq.add("unknown_screen", f"{run_dir}/{extra}.json", "screen not in planted.json; ignored")
        for sid, screen in labels.screens.items():
            path = os.path.join(run_dir, f"{sid}.json")
            where = f"{prompt}/run_{run}/{sid}"
            if sid not in present:
                dq.add("screen_missing", where, "no output file; screen excluded for this run")
                per_screen[sid] = None
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                dq.add("file_unparseable", where, f"{e}; screen excluded for this run")
                per_screen[sid] = None
                continue
            raw_findings = doc.get("findings") if isinstance(doc, dict) else None
            if not isinstance(raw_findings, list):
                dq.add("file_unparseable", where, "no 'findings' list; screen excluded for this run")
                per_screen[sid] = None
                continue
            meta = (doc.get("screen"), str(doc.get("prompt")), doc.get("run"))
            if meta != (sid, prompt, run):
                dq.add("metadata_mismatch", where, f"file says {meta}; trusting the path")
            if cap is not None and len(raw_findings) > cap:
                dq.add("over_cap", where, f"{len(raw_findings)} findings; the prompt asks for at most {cap}")
            findings = []
            for rank, raw in enumerate(raw_findings, 1):
                if not isinstance(raw, dict):
                    dq.add("finding_unparseable", f"{where} #{rank}", "not an object; skipped")
                    continue
                f = _normalise_finding(raw, prompt, run, screen, rank, where, dq)
                if f.finding_id in seen_ids:
                    new_id = f"{f.finding_id}#{rank}@{run}"
                    dq.add("finding_id_duplicate", where,
                           f"{f.finding_id} already used at {seen_ids[f.finding_id]}; renamed {new_id}")
                    f.finding_id = new_id
                seen_ids[f.finding_id] = where
                findings.append(f)
            per_screen[sid] = findings
        runs[run] = per_screen
    return PromptRuns(prompt, runs_dir, cap, runs)
