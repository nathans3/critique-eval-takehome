# critique_eval: is the new critic prompt better, or just different?

This tool compares two critic prompts on the same screens. It asks three questions:
- does the candidate find more of the real problems?
- does it add noise the designer has already rejected?
- is any difference bigger than the run-to-run noise?

The answer for A vs B is in [REPORT.md](REPORT.md). The assignment is in [TASK.md](TASK.md).

## Run it

You need Python 3.9 or newer. There is nothing to install: the tool uses only the standard library. Run every command from the repository root.

```bash
python3 -m critique_eval
```

This compares `runs/a` (baseline) with `runs/b` (candidate). It takes about 17 seconds; add `--no-checks` to skip the robustness re-runs and finish in about 5. The results are committed, so you can read them without running anything.

| File in `results/` | What it holds |
|---|---|
| `summary.md` | Everything behind REPORT.md, in this order: the verdict table; whether it holds; the "likely rejected" estimate; where in the list quality drops; what-if filters; problem by problem; run 1 only; all metrics; label quality; data quality |
| `findings_scored.csv` | One row per finding: its label and the evidence for it |
| `issue_detection.csv` | Per planted problem: how many runs of each prompt found it, at which positions and priorities |
| `label_conflicts.csv` | Every place the label sources disagree |
| `review_queue.csv` | Findings no designer verdict covers, grouped into distinct complaints, most frequent first: the list to send the designer |

Run the tests with the command below. There are 98, and they take about 30 seconds.

```bash
python3 -m unittest discover -s tests -v
```

To evaluate next week's prompt:
1. Put its runs in `runs/c/run_<n>/<screen>.json` and its prompt in `prompts/prompt_c.md`. The tool reads the cap from the prompt's "at most N".
2. Run:

```bash
python3 -m critique_eval --candidate runs/c
```

Options:
- `--baseline runs/b` compares C with B instead of A.
- `--baseline-runs 1,2` and `--candidate-runs 3,4,5` use only some runs.
- `--no-gold` ignores the answer key.

Prompts can have different numbers of runs. The answer key won't cover C, so the tool will use the matcher for *both* prompts and say so in the summary (see "The answer key" below).

## How it works

The pipeline runs `load` → links → `rejections` → `classify` → `noise` → `metrics` → `stats` → `analysis` → `report`. All of it is in `critique_eval/`, and `__main__.py` holds the orchestration.

1. **Load** (`load.py`). Reads and validates every run file. Anything odd is normalised and logged as a warning, never dropped silently. A missing screen file counts as *missing*, not as "no findings". The loader also warns when a finding quotes on-screen text that isn't in the screen's HTML (none do in A or B).
2. **Links: which findings address which planted problem.** This comes from the hand-labelled answer key (`gold.py`) when it covers every list of both prompts. Otherwise it comes from the matcher (`match.py`, vocabulary in `config/kinds.json`).
   - A finding counts only if it points at the right element **and** describes the right defect.
   - **Strong:** names the element and its defect. Strict metrics use strong links only.
   - **Partial:** the same defect blamed on the neighbouring element, or a closely related defect. Lenient metrics add partial links.
3. **Known rejections** (`rejections.py`, rules in `config/rejection_rules.json`). Each of the designer's 14 "don't flag this" notes is a small rule. The subject must appear in the finding's element, and the complaint must be the one the designer refused. So a finding that *mentions* a label doesn't fire "don't ask for a label".
4. **Classify** (`classify.py`). Each finding gets one label, in this precedence: **planted > known rejection > other**.
5. **"Likely rejected"** (`noise.py`, themes in `config/themes.json`). Only A run 1 was reviewed, so each "other" finding gets a chance of rejection from the first source that applies:
   - the designer's own verdict;
   - **transfer:** the verdict on a reviewed finding with the same screen, the same element (a shared quoted label, or box overlap ≥ 0.5) and the same complaint theme;
   - **a rate:** one rate, per theme, or per screen type, shrunk toward the overall 33% with 10 pseudo-observations. Which one is chosen by leave-one-screen-out Brier score on the reviewed run.

   Known rejections count 1 and planted findings 0. The summary shows each source's share and if-none / if-all bounds.
6. **Metrics** (`metrics.py`). Each metric is computed per run and pooled over runs, in two scopes:
   - **all findings**;
   - **the first k findings**, where k is the smaller cap (6). This stops B winning just by being allowed 10.
7. **Stats** (`stats.py`).
   - **Two-level paired bootstrap:** resample screens (paired across prompts), then runs within each prompt; 10,000 resamples, seed 0.
   - **The decision rule:** a criterion is *better* or *worse* only if its 95% interval excludes zero. Criteria and their direction are in `config/eval.json`.
   - **Shown next to it, as checks:** bootstrap p-values with Holm adjustment, and the largest gap between two runs of the same prompt.
8. **Analysis and checks** (`analysis.py`, `Checks` in `__main__.py`).
   - Where in the list quality drops, and what each extra rejected finding buys.
   - Fisher tests per planted problem, detection per kind, the priority confusion matrix, run-to-run consistency, and the precision of each criterion.
   - The comparison re-run under 10 alternative choices and with each screen left out.
   - A calibration over every 2-vs-3 split of each prompt's own runs, where any "difference" is a false alarm.
   - What-if variants that filter rule-flagged findings.
9. **Report** (`report.py`). Output is deterministic: two runs give byte-identical results.

## How far to trust the labels

Every number rests on labels, so each kind of label is checked, and every check is in the repo.

**The answer key** (`answer_key/gold_links.json`) links findings to planted problems for all 180 lists (5 runs × 18 screens × 2 prompts, 463 links). Its `sources` field says how each list was labelled:

| Source | Lists | How |
|---|---|---|
| `tuned` | 36 | Run 1 of both prompts. The matcher was tuned on these, and I decided the hard calls. Not an independent check. |
| `heldout` | 8 | A seeded random sample from runs 2–5, labelled after the matcher was frozen, without looking at its output. |
| `blind` | 136 | The rest of runs 2–5, labelled by Claude Code under the same rule without the matcher's output, then compared. All 34 disagreements were re-read; 1 label was changed and is logged in `adjudicated`. |

The key is only used when it is safe:
- **Coverage:** it must cover every list of *both* prompts. Otherwise one prompt would be scored by hand and the other by the matcher, and the matcher's errors would become a difference between prompts.
- **Freshness:** each list carries a fingerprint of its findings. If the findings change, that list's labels are not used, and the summary says so.

**The matcher**, measured against the key on the 144 lists it was not tuned on:

| Prompt | Recall | Precision | Same found / not-found call |
|---|---|---|---|
| A | 97.8% | 96.8% | 98% |
| B | 96.8% | 93.3% | 98% |

On the run-1 lists it was tuned on, it gets every link (one strength differs). Its misses are listed in the summary. Two of them were behind a wrong claim in my first report (s17). Against my own blind labels (below), weighted to all pairs, it makes only 80% of the links I would: fine when both prompts use it, but it undercounts what a prompt finds.

**Rejection rules** (`tests/test_rejections.py`):
- They catch all 14 known-rejection notes in the designer review.
- Among findings the designer confirmed, they fire only on the two that contradict the designer's own list.
- Every firing in runs 2–5 was checked by hand.
- For misses: in a seeded sample of 90 "other" findings (`answer_key/rule_recall_sample.json`), none should have matched (95% upper bound 4%).

**The noise estimate** (`answer_key/spot_checks.json`, seeded samples of 40):
- Verdict transfers make the same complaint in 36/40, close in 2 and different in 2. Both different ones come from one whole-card box match on s20, worth about 0.3 findings per run.
- The theme tag is right in 30/40. Themes only gate transfer, so the transfer check is the one that matters.
- A test fails if a change to the themes or the transfer rule alters any sampled item, so the stored judgments can't silently go stale.

**A second person** (`labelling/`). After everything above was done, I labelled a blind sample myself:
- `python3 -m critique_eval.sheets make` drew two sheets with a fixed seed. One has 50 link pairs: 20 of the key's strong links, 10 partial, 10 the matcher alone links, and 10 near-misses (the finding names the planted element, but nothing links them). The other has 30 findings: 15 a rule flags, and 15 "other" findings about the kinds of element the rules cover.
- `python3 -m critique_eval.sheets label` opens a local click-through page with the screenshot beside each question. It never reads the answer key.
- `python3 -m critique_eval.sheets score` writes `labelling/agreement.md`, and the summary picks the same section up.

| Check | Result |
|---|---|
| Links, as sampled (50 pairs, hard cases over-weighted) | Agree with the key on 37/50; κ 0.60 (0.63 counting each repeated case once) |
| Links, weighted back to all pairs | Answer key: precision 0.99, recall 0.84 (roughly 0.76–0.92). Matcher: 0.96 and 0.80 |
| Rules (30 findings) | Agree on whether a known rejection applies for 26/30 (κ 0.73); I confirmed 13/15 rule hits and flagged 2/15 near-misses |

What it changes:
- **The key is strict, not wrong.** When it links, I agree; I'd add links on near-misses (about 544 to its 463). Two robustness rows bound this: my answers in place of the key's on the 50 pairs, and every near-miss counted as found (225 pairs). Both leave recall a tie and the verdict unchanged, and both remove the "first 6 findings" difference.
- **The known-rejection gap's size is not confirmed.** My two extra rejection calls were A findings: `a5-s15-6` (kebab icons too small to hit) and `a5-s03-5` (totals misaligned, with empty space below). With each prompt's own rates the gap falls from 12.2 to 1.0 per run; with pooled rates it is 13.9. The per-prompt rates rest on 4 to 11 rows. For both calls, the designer confirmed a near-identical run-1 finding as a real problem (`a1-s04-5`, `a1-s03-4`). So REPORT.md keeps the rules' count but rests the decision on "likely rejected", whose gap is 20.8–30.0 on my answers.
- **Repeated cases.** The critic says nearly the same thing about a problem in every run, so random sampling drew one s15 problem 8 times; 14 rows fall in 3 such cases. I gave the same answer across all copies in 1 of the 3, so `score` also reports κ with each case counted once.

## Messy data and how it's handled

The files themselves are clean: all 200 parse, and every field is valid. The loader is still built for messier input. It normalises:
- priority case, whitespace and aliases;
- unknown categories;
- bad boxes;
- missing or duplicate ids;
- metadata that doesn't match the path;
- unparseable or missing files;
- lists longer than the cap.

`tests/fixtures/messy_c` exercises all of these end to end.

The real mess is in meaning and labels:

| Trap | Example | What the tool does |
|---|---|---|
| Right element, wrong problem | a1-s08-4 says "Skip for now" competes with the primary button; the planted problem is its shape | requires the defect, not just the element |
| Right problem, wrong box | a1-s10-1 names the row exactly, but its box overlaps the planted one by 1% | matches the element's text |
| Truncated or odd text | `Partiall...`, `…` vs `...`, curly quotes, non-breaking hyphens | normalises text and matches truncated prefixes |
| Same defect, different framing | s09-p2 is an "extra gap above Time zone"; A says "Time zone sits 26px lower" | related-kind vocabulary, and the answer key's "any wording" rule |
| Keyword traps for rejections | an "empty area below the table" finding that is really about missing pagination | rules check the complaint, with veto phrases |
| Labels contradict each other | the designer rejected 3 findings that are planted problems and confirmed 2 their own list forbids | precedence rule plus `label_conflicts.csv`; nothing is silently resolved |
| A whole-card box overlaps everything | s20's order-summary card | transfer also requires the same complaint theme; the one remaining miss is measured (above) |

## Decisions made, and what I rejected

- **A hand-labelled answer key for every list, but only when it covers both prompts.** Rejected: matcher-only, which has 2–7% error per link; and mixing hand and matcher labels across prompts.
- **Verdict transfer needs the same screen, element and complaint theme.** Rejected: transferring on the element alone, since a different complaint about the same button is a different finding.
- **A screen-type reject rate, chosen out of sample.** Rejected: v1's single 33% for everything.
  - Caveat: I added the screen-type split after seeing that findings on clean screens were rejected more often. The flat and theme versions are kept as robustness rows, and the verdict is the same under both.
- **The decision rule stayed fixed.** A 95% interval must exclude zero. P-values, Holm adjustment and Fisher tests were added as checks, not as new ways to win.
- **Per-problem claims only with a significance test.** v1 reported per-problem differences without one. None is significant, and the report now says so.
- **Calibration over all 20 same-prompt splits,** rather than assuming the bootstrap is right. No false alarms. The summary still lists the nearest misses, because they show how big a real difference must be to show up.
- **Spot-check samples are drawn after the method is fixed, and never tuned on.** The theme check scored worse than an earlier, unstored one (30/40 vs 33/40). The stored one is reported.
- **Kept from v1:**
  - all 5 runs, paired by screen;
  - element + defect matching;
  - an equal budget as well as all findings;
  - noise as counts per run, not rates;
  - the designer review as audit and calibration, not ground truth (it covers one prompt and contradicts the other sources 5 times);
  - two-level bootstrap;
  - rules and vocabulary in JSON;
  - standard library only.
- **Rejected:** an LLM or embedding judge. It isn't deterministic, needs a live model, and would need this answer key to validate it anyway.

## Extending it

| To | Do |
|---|---|
| Compare a new prompt | `--candidate runs/c` (and `--baseline` if needed); add `prompts/prompt_c.md` so the cap is known |
| Score it with the answer key | label every list of C in `answer_key/gold_links.json`: `matches`, `sources`, and a `fingerprints` entry from `critique_eval.gold.fingerprint`. Until then both prompts use the matcher. |
| Add designer reviews | add `labels/reviewed_<name>.jsonl`, one `{"finding_id", "verdict", "note"}` per line. Verdicts feed the audit, transfer and the rate model. The review queue's `example_finding_id` column is the one to ask about. |
| Add a known rejection | add it to `labels/known_rejections.json` **and** a rule to `config/rejection_rules.json` (the summary warns if you forget); add a case to `tests/test_rejections.py` |
| Add a planted problem kind | add its vocabulary to `config/kinds.json`; run `tests/test_match.py` |
| Change themes | edit `config/themes.json`; if `SpotChecksStillApply` fails, re-check the sampled items |
| Change what decides | `criteria`, `severity_weights`, `noise` and `check_iterations` in `config/eval.json` |

## Limitations

- **20 synthetic screens.** Most planted problems are found by both prompts in every run, so recall differences are hard to detect. The summary estimates how many screens a difference of the observed size would need.
- **Mostly one labeller.** The answer key, the rule checks and the spot-checks are Claude Code's judgment under my rules, not the designer's. My blind check covers a sample of 80 items, not the whole key, and its per-prompt rule rates rest on a handful of rows.
- **"Likely rejected" rests on one reviewed run of A.** About 85 of B's 119 "other" findings per run get only a modelled rate, so B's bounds are wide (36–122 per run).
- **Five runs per prompt is coarse.** With 2–3 runs in a calibration split, interval ends often land exactly on 0.

## With another week

1. **Designer verdicts** on the top of `review_queue.csv`, the candidate rules and the 6 label conflicts. This narrows the biggest estimate in the report.
2. **Adjudicate my check's disagreements** (13 links, 5 rule calls) and have a second person label a full run.
3. **Run prompt C** through the tool.
4. **More screens, and more problems of each kind.** At the size observed, the recall difference would need on the order of a thousand screens to show up (the summary's precision table), and each kind has only 3–9 planted problems.
5. **An LLM judge for links and themes,** calibrated against the answer key, with `test_match.py` and the spot-checks as its regression guard.
6. **Make priority calibration a criterion.** Both prompts call three P0s P1 in every run.
7. **Measure outcomes:** did the rebuilt screen actually fix the problem?

## How I used AI

I used Claude Code (Claude Opus) as a pair programmer for the whole build. It wrote the code, tests and first drafts of these documents. I made the calls that shape the answer: the plan and timebox, the strong/partial matching rule, the hard gold-set cases, and the recommendation.

Places where its first attempt was wrong and was corrected:
- The first keyword prototype counted "bold text" as the formatting-toolbar rejection.
- Box-only matching credited right-element, wrong-problem findings.
- The first matcher matched generic words ("small", "different", a lone "Pro") on unrelated elements.
- The first bootstrap ignored run-to-run noise. The A/A test caught it.
- Several rejection rules first fired on the wrong things. They were checked by hand and fixed.
- It first misreported how long v1 took. The log below uses commit times.
- v1 claimed A missed the s17 "+" tap target in 2 runs. The full answer key showed the matcher had missed those links.
- The rank profile counted a finding that found two problems once. A bookkeeping test caught it.
- The first calibration test demanded zero false alarms, which one same-prompt split crosses at low resample counts. It now checks the nominal 5%, and the summary lists the near misses.
- The second-labeller sheet sampled pairs at random without merging near-identical findings from different runs, so one problem filled 8 of 50 rows. Scoring now also counts each repeated case once.

Facts about who labelled what:
- The blind answer key for runs 2–5 (136 lists) was labelled by Claude Code without seeing the matcher's output. I did not re-check each of those links.
- The spot-checks and the rule-miss sample were also Claude Code's.
- I labelled the 80 second-labeller items blind, on the labelling page, without seeing the answer key.

## Time log and where I stopped

These are real times, from commit timestamps (for my labelling, from when the page saved my answers). The work was done with Claude Code, which writes and runs code far faster than the 6-hour brief assumes.

| Real time | What |
|---|---|
| 21:25–22:06 | reading the brief, exploring the data, planning |
| 22:06–22:39 | v1: loader, matcher + run-1 answer key, rejection rules, metrics, bootstrap, report, REPORT.md, README.md |
| 22:40–22:53 | v2 plan: an audit of v1's weak spots, my decisions on scope, the plan |
| 22:53–23:10 | v2: honesty fixes, blind answer key for runs 2–5, key in the tool, the new "likely rejected" estimate |
| 23:10–23:24 | second-labeller sheets, analysis, robustness and calibration re-runs, review queue |
| 23:24–23:35 | stored spot-checks, REPORT.md and README.md rewrite, verification (fresh clone reproduces `results/` byte for byte) |
| 23:39–00:01 | private GitHub repo; a click-through labelling page for the sheets |
| 00:02–00:46 | my blind labelling as the second labeller (links sheet done at 00:28, rejections at 00:46) |
| 00:46–01:07 | scoring my labels against the conclusion, two new robustness rows, REPORT.md and README.md update |

In all, 21:25–01:07: about 3 hours 40 minutes, inside the 6-hour timebox.

**Where I stopped:** everything in the v2 plan is built, and my blind check is done. Not done:
- **Adjudicating my check's disagreements** with the answer key (13 links) and the rules (5 calls).
- **Designer verdicts on B.** These need the designer.
