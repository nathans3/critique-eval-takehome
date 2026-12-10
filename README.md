# critique_eval: is the new critic prompt better, or just different?

This tool compares two critic prompts on the same screens. It answers whether the candidate finds more of the real problems without adding noise the designer has already rejected. It also says whether any difference is bigger than the run-to-run noise. The answer for A vs B is in [REPORT.md](REPORT.md). The assignment is in [TASK.md](TASK.md).

## Run it

You need Python 3.9 or newer. There is nothing to install: the tool uses only the standard library. Run the commands from the repository root.

```bash
python3 -m critique_eval
```

This compares `runs/a` (baseline) with `runs/b` (candidate). It takes about 2 seconds and writes to `results/`. The results are committed, so you can read them without running anything.

| File | What it holds |
|---|---|
| `summary.md` | The verdict table, every metric, run-1 reproduction, problem-by-problem differences, known rejections by rule, the "likely rejected" calibration, label conflicts and data-quality warnings |
| `findings_scored.csv` | One row per finding: its label and the evidence for it (which words or box overlap matched) |
| `issue_detection.csv` | Per planted problem: how many runs of each prompt found it, at which ranks and priorities |
| `label_conflicts.csv` | Every place the label sources disagree |

Run the tests with:

```bash
python3 -m unittest discover -s tests -v
```

There are 49 tests and they take about 6 seconds.

To evaluate next week's prompt:
1. Put its runs in `runs/c/run_<n>/<screen>.json` and its prompt in `prompts/prompt_c.md`. The tool reads the cap from the prompt's "at most N".
2. Run:

```bash
python3 -m critique_eval --candidate runs/c
```

To compare it with B instead, add `--baseline runs/b`. Prompts can have different numbers of runs.

## How it works

`load` → `match` → `rejections` → `classify` → `metrics` → `stats` → `report`, all in `critique_eval/`.

1. **Load** (`load.py`). Reads every run file and validates it. Anything odd is normalised and logged as a warning, never dropped silently. A missing screen file counts as *missing*, not as "no findings", so it can't pass as a perfect clean-screen score.
2. **Match to planted problems** (`match.py`, vocabulary in `config/kinds.json`). This is the part I'd least want to get wrong. A finding counts only if it points at the right element **and** describes the right defect.
   - The element can be matched by its visible text (allowing for truncation like `Partiall...`) or by box overlap.
   - The defect is matched by the issue kind's vocabulary.
   - **Strong:** names the element and its defect.
   - **Partial:** the same defect blamed on the neighbouring element, or a closely related defect. Strict metrics use strong matches; lenient metrics add partial ones.
3. **Known rejections** (`rejections.py`, rules in `config/rejection_rules.json`). Each of the designer's 14 "don't flag this" entries is a small rule: the subject must appear in the finding's element, and the complaint must be the one the designer refused. A finding that *mentions* a label doesn't fire "don't ask for a label"; a finding about the kebab's hit area doesn't fire "the kebab is fine".
4. **Classify** (`classify.py`). Each finding gets one label: **planted > known rejection > other**.
   - Designer verdicts are not used for scoring, because they cover only A run 1 and scoring with them would treat A and B differently.
   - They are used twice. First, to audit the other labels (`label_conflicts.csv`). Second, to estimate what share of "other" findings the designer would reject (20 of 60 = 33%, with a Wilson 95% band). That estimate is applied equally to every prompt.
5. **Metrics** (`metrics.py`). Each metric is computed per run and pooled over runs, in two scopes:
   - **all findings**;
   - **the first k findings**, where k is the smaller cap (6). This stops B winning just by being allowed 10.
6. **Stats** (`stats.py`). Two noise checks:
   - **A/A gap:** the largest difference between two runs of the same prompt.
   - **Two-level bootstrap:** resample screens (paired across prompts), then runs within each prompt; 10,000 resamples, seed 0.

   A criterion is *better* or *worse* only if its 95% interval excludes zero. The criteria and their direction are in `config/eval.json`.
7. **Report** (`report.py`). Writes the files above. Output is deterministic: two runs give byte-identical results.

## Messy data and how it's handled

The files themselves are clean: all 200 parse, and every field is valid, so the loader raises no warnings on the real data. The loader is still built for messier input. It normalises:
- priority case, whitespace and aliases;
- unknown categories;
- null, short, zero-size or out-of-bounds boxes;
- missing or duplicate ids;
- file metadata that doesn't match its path;
- unparseable files and missing or unknown screens;
- lists longer than the prompt's cap.

`tests/fixtures/messy_c` exercises all of these, including an end-to-end run.

The real mess is in meaning and labels:

| Trap | Example | What the tool does |
|---|---|---|
| Right element, wrong problem | a1-s08-4 says "Skip for now" competes with the primary button; the planted problem is its shape | requires the defect, not just the element |
| Right problem, wrong box | a1-s10-1 names the row exactly, but its box overlaps the planted one by only 1% (IoU 0.01) | text match on the element |
| Truncated or odd text | `Partiall...`, `…` vs `...`, curly quotes, non-breaking hyphens | normalises text and matches truncated prefixes |
| Same defect, different framing | s09-p2 is an "extra gap above Time zone"; A says "Time zone sits 26px lower" | related-kind vocabulary (spacing ↔ misalignment) |
| Blames the neighbour | s15-p1 is the gap above api-gateway; A blames the dashboard-app row | partial credit for adjacent boxes, only for spacing-type kinds |
| Keyword traps for rejections | an "empty area below the table" finding that is really about missing pagination | rules check the complaint, with veto phrases |
| Labels contradict each other | designer rejected 3 findings that are planted problems (a1-s04-6, a1-s09-2, a1-s11-3) and confirmed 2 their list forbids (a1-s01-6, a1-s17-5) | precedence rule plus `label_conflicts.csv`; nothing is silently resolved |
| Teammate's "17 known rejections" | not the same as the designer's 14 known-rejection notes | rules apply the list identically to both prompts |

## How far to trust the matcher

Every recall number depends on the matcher, so it is pinned by `tests/test_match.py` in three ways.

- **Gold set** (`tests/fixtures/gold_run1.json`). I hand-labelled which findings address which planted problem in A run 1 and B run 1: 36 lists, 92 links. The rule for strong vs partial, and the hard calls, were reviewed and decided by me. The matcher finds all 92 links and adds no false ones. It disagrees on one tier (b1-s13-3), which is listed in the test. The matcher was tuned on this set, so this check is not independent.
- **Held-out sample** (`tests/fixtures/gold_heldout.json`). Eight lists drawn at random (seeded) from runs 2–5, labelled *after* the matcher was frozen and without looking at its output. It found 18 of 18 links and added 1 false one (b3-s01-5, a nearby title "at a different offset"). I left that error in rather than tune it away, and the test pins it.
- **Named traps.** Each row of the table above has a test.

Rejection rules are pinned the same way in `tests/test_rejections.py`:
- they catch all 14 known-rejection notes in the designer review;
- among findings the designer confirmed, they fire only on the two that contradict the designer's own list.

I checked every rule firing in runs 2–5 by hand and fixed five false positives: "the Saved *label*", password dots read as "•••", desktop tabs read as a bottom tab bar, a profile avatar read as editor avatars, and the sign-up page's decorative gradient read as a placeholder image. One mixed finding is still flagged (a2-s03-3, totals block plus empty space); its run-1 twin was confirmed.

## Decisions made, and what I rejected

- **Use all 5 runs, paired by screen.** Rejected: a single run. Two runs of A differ by up to 5 found problems.
- **Match on element and defect.** Rejected:
  - box overlap alone, which credits right-element, wrong-problem findings;
  - the critic's `category` field, which the brief says is inconsistent;
  - an LLM or embedding judge: it isn't deterministic, needs a live model, and would itself need the gold set to validate. See "Another week".
- **Compare at an equal budget as well as on all findings.** Raw recall rewards volume.
- **Count noise per run, not as a rate.** The host reads every finding, so 13% of 190 is worse than 14% of 120. Shares are still shown.
- **Use the designer review to audit and calibrate, not as ground truth.** It covers one prompt, and it contradicts the other two sources five times.
- **Bootstrap over screens and runs.** I first resampled screens only. The half-vs-half A/A test then called A's runs 3–5 "better" than A's runs 1–2, so resampling runs is now required and tested. Rejected: t-tests on 20 screens, and a single "B is x% better" number.
- **Severity weights (P0 = 3, P1 = 2, hygiene = 1) live in config.** Per-tier numbers are always shown next to them. The verdict is the same with lenient matching or unweighted recall; I checked both.
- **Keep rules and vocabulary in JSON.** A teammate can add a rejection or a problem kind without touching code, and the tool warns if a known rejection has no rule.
- **Use the standard library only, and Python 3.9.** It runs anywhere with one command.
- **Cut for time:**
  - reusing a designer verdict for near-identical findings in other runs ("verdict transfer");
  - rank metrics such as nDCG;
  - a separate gold-set overrides file.

## Extending it

| To | Do |
|---|---|
| Compare a new prompt | `--candidate runs/c` (and `--baseline` if needed); add `prompts/prompt_c.md` so the cap is known |
| Add a known rejection | add it to `labels/known_rejections.json` **and** add a rule to `config/rejection_rules.json` (the summary warns if you forget); add a case to `tests/test_rejections.py` |
| Add a planted problem kind | add its vocabulary to `config/kinds.json`; run `tests/test_match.py`, and if links change, re-check the gold set |
| Add designer reviews | drop `reviewed_<prompt>_run<n>.jsonl` into `labels/`; it is picked up for the audit and the reject-rate estimate |
| Change what decides | edit `criteria` or `severity_weights` in `config/eval.json` |

## Limitations

- **20 synthetic screens.** Most planted problems are found by both prompts in every run, so recall differences are hard to detect.
- **The matcher is keyword plus geometry.** It is checked on 36 + 8 lists, not on everything. Its vocabulary was tuned on run 1 of each prompt.
- **"Likely rejected" borrows A's reject rate.** No one has reviewed B. The summary gives if-none and if-all bounds.
- **The gold set and the hard calls are my judgment, not the designer's.**

## With another week

1. **Get designer verdicts.** One B run, then the 5 label conflicts. That replaces the biggest estimate in the report.
2. **Run prompt C** (A + one targeted control check + the "don't flag" list, cap 6) through this tool.
3. **Try an LLM judge for matching,** calibrated against the gold set (now 110 links), with `test_match.py` as its regression guard.
4. **Add verdict transfer,** so one review covers near-duplicate findings in other runs and prompts.
5. **Make priority calibration a criterion.** Both prompts label 40–50% of the P0s they find as P1 or hygiene, and the host fixes in priority order.
6. **Track issue detection per kind over time in CI,** so a prompt change that silently drops a kind is caught.
7. **Measure outcomes, not just critiques:** did the rebuilt screen actually fix the problem?

## How I used AI

I used Claude Code (Claude Opus) as a pair programmer for the whole build. It wrote the code, tests and first drafts of these documents. I made the calls that shape the answer: the plan and timebox, the strong/partial matching rule, the hard gold-set cases, and the recommendation.

Places where its first attempt was wrong and was corrected:
- The first keyword prototype counted "bold text" as the formatting-toolbar rejection.
- Box-only matching credited right-element, wrong-problem findings.
- The first matcher matched generic words ("small", "different", a lone "Pro") on unrelated elements, and missed the s09 "sits lower" framing.
- The first bootstrap ignored run-to-run noise. The A/A test caught it.
- Several rejection rules first fired on the wrong things (listed above).

## Time log and where I stopped

Real times, from the session log and commit timestamps. The work was done with Claude Code, which writes and runs code far faster than the 6-hour brief assumes.

| Real time | What |
|---|---|
| 21:25–22:06 | reading the brief, exploring the data, planning (about 40 min) |
| 22:06–22:39 | v1 build: loader, matcher + gold set (with my review of the hard calls), rejection rules, metrics, bootstrap, report, REPORT.md, README.md (about 35 min) |
| 22:53– | v2: the full blind answer key and the deeper analysis (in progress) |

**Where I stopped:** everything in the plan was built. Not done: verdict transfer, and an independent second labeller for the gold set.
