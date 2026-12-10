# Critic prompt evaluation

This tool compares two versions of the design critic on the same 20 screens. It answers one question: is the new prompt actually better, or just different?

**Where to start:**
1. [REPORT.md](REPORT.md) has the answer for prompt A vs prompt B, on one page.
2. This README explains how to run the tool, how it works, the decisions behind it, and how to extend it.
3. [results/summary.md](results/summary.md) has every number behind the report.

The original brief, the README from the zip, is in [TASK.md](TASK.md). The data it describes (`screens/`, `prompts/`, `runs/`, `labels/` and `notes/`) is unchanged. Everything else is mine:

| Folder | What's in it |
|---|---|
| `critique_eval/` | The tool |
| `config/` | Settings and rules the tool reads: criteria, matching vocabulary, rejection rules, complaint themes |
| `answer_key/` | My hand labels and the checks on them |
| `results/` | The tool's output for A vs B |
| `tests/` | Unit and end-to-end tests, including a deliberately messy prompt C |

## Running it

You need Python 3.9 or newer. The tool uses only the standard library, so there is nothing to install. Run this from the repo root:

```bash
python3 -m critique_eval
```

This compares `runs/a` (the baseline) with `runs/b` (the candidate) and writes `results/`. It takes about 17 seconds, or about 5 with `--no-checks`, which skips the robustness re-runs. The results are committed, so you can read them without running anything.

| File | What's in it |
|---|---|
| `results/summary.md` | Everything behind the report: the verdict table, the robustness checks, the noise estimate, per-problem detail, label quality and data warnings |
| `results/findings_scored.csv` | Every finding, with its label and the evidence for it |
| `results/issue_detection.csv` | For each planted problem: how often each prompt found it, at what position and with what priority |
| `results/label_conflicts.csv` | Every place where the label sources disagree |
| `results/review_queue.csv` | Findings no designer verdict covers, grouped by complaint. This is the list to send the designer next. |

To run the tests (91 of them, about 30 seconds):

```bash
python3 -m unittest discover -s tests
```

The part I'd least want to get wrong is the matcher: it decides which planted problem a finding has found, and next week's prompt C will be scored by it alone. `test_match.py` pins it to the hand-labelled answer key, including 136 lists it was never tuned on.

| Test file | What it guards |
|---|---|
| `test_match.py` | Finding-to-problem matching, against the answer key and the traps found in the data |
| `test_rejections.py` | The known-rejection rules catch what the designer rejected and nothing they accepted |
| `test_stats.py` | No invented differences: a prompt compared with itself comes out as noise, and results reproduce exactly |
| `test_gold.py` | The answer key is used only when it covers both prompts and the findings haven't changed |
| `test_load.py` | Messy critic output is loaded, repaired and reported |
| `test_noise.py` | The parts of the "likely rejected" estimate |
| `test_analysis.py` | Exact statistics on known values, and that the analyses add up to the headline numbers |
| `test_sheets.py` | The second-labeller sheets and the agreement maths |

### Evaluating prompt C next week

1. Put its runs in `runs/c/run_<n>/<screen>.json`.
2. Put the prompt in `prompts/prompt_c.md`. The tool reads the finding cap from its "at most N".
3. Run:

```bash
python3 -m critique_eval --candidate runs/c
```

Optional flags:
- `--baseline runs/b` changes the baseline.
- `--baseline-runs 1,2` and `--candidate-runs 3,4,5` choose which runs to use.
- `--no-gold` ignores the answer key.

The prompts don't need the same number of runs.

C won't be in the answer key, so the tool scores *both* prompts with the keyword matcher and says so in the summary. That keeps the comparison fair, but the matcher misses some real links (see below). Label C's lists before trusting a small difference in what each prompt finds.

## How it works

The code is in `critique_eval/`. `__main__.py` runs these steps in order:

1. **Load** (`load.py`). Reads and validates every run file. Anything odd is normalised and logged as a warning, never silently dropped.
2. **Link findings to planted problems.** A finding counts only if it names the right element *and* the right defect.
   - A *strong* link names both.
   - A *partial* link has the right defect, but on the neighbouring element.
   - The headline numbers use strong links only.
   - Links come from the hand-labelled answer key (`gold.py`, `answer_key/gold_links.json`) when it covers every list of both prompts. Otherwise they come from a keyword matcher (`match.py`, `config/kinds.json`).
3. **Known rejections** (`rejections.py`, `config/rejection_rules.json`). Each of the designer's 14 "don't flag this" notes is a rule. A rule fires only when the finding has the same subject *and* makes the complaint the designer refused. A finding that only mentions a hamburger icon doesn't count.
4. **Classify** (`classify.py`). Each finding becomes planted, known rejection or other, in that order of precedence.
5. **Likely rejected** (`noise.py`). The designer reviewed only A's run 1. Each other "other" finding gets a chance of rejection from the first of these that applies:
   - the designer's own verdict on it;
   - the verdict on a reviewed finding with the same screen, element and type of complaint;
   - a rate learned from the reviewed run: flat, per complaint type or per screen type, whichever predicts held-out screens best.
6. **Metrics** (`metrics.py`). Computed per run, over all findings and over the first 6 only (A's cap). The first-6 view stops B from winning just because it may list 10.
7. **Stats** (`stats.py`). A paired bootstrap resamples screens, then runs within each prompt (10,000 resamples, fixed seed). A criterion counts as better or worse only if its 95% interval excludes zero. The criteria are in `config/eval.json`.
8. **Checks** (`analysis.py`, and `Checks` in `__main__.py`).
   - The comparison is re-run under 12 alternative choices, and again with each screen left out.
   - A calibration splits each prompt's own runs 2 vs 3, every possible way. Any difference found there is a false alarm; there were none in 20 comparisons.
   - Where in the list quality drops.
   - A Fisher test for each planted problem.
9. **Report** (`report.py`). The output is deterministic: two runs give identical files.

## How far to trust the labels

Every number depends on labels, so each kind was checked, and the checks are in the repo.

- **The answer key** covers all 180 lists (463 links). I decided the hard cases on run 1, which is the run the matcher was tuned on. Claude Code labelled runs 2–5 under the same rule without seeing the matcher's output. All 34 disagreements with the matcher were re-read, and one label was changed (logged in the file). Each list stores a fingerprint of its findings, so a changed run is never scored with old labels.
- **The matcher**, on the 144 lists it wasn't tuned on:
  - finds 97.8% of the key's links for A and 96.8% for B;
  - 96.8% and 93.3% of its links are right.
- **The rejection rules** catch all 14 known-rejection notes in the designer's review. Every rule hit in runs 2–5 was checked by hand. A random sample of 90 "other" findings turned up no rejection the rules missed (95% upper bound: 4%).
- **The noise estimate.** In a random sample of 40 borrowed verdicts, 36 were about the same complaint (`answer_key/spot_checks.json`).
- **My own blind check** (`answer_key/second_labeller/`). I labelled a random sample, weighted toward hard cases: 50 links and 30 rejection calls. To compare my answers with the key, run `python3 -m critique_eval.sheets score`.

| Check | Result |
|---|---|
| Links (50 pairs) | I agree with the key on 37 (κ 0.60) |
| Links, weighted back to all pairs | Of the key's links, 99% are ones I'd make, and it has 84% of mine. The matcher: 96% and 80%. |
| Rejections (30 findings) | We agree on whether a known rejection applies for 26 (κ 0.73) |

The key is strict rather than wrong. When it links something I agree, but I would also link some near-misses. Counting every near-miss as found still leaves recall a tie and doesn't change the verdict.

On rejections, my two extra calls were both A findings: a kebab icon too small to tap, and misaligned totals above empty space. Using each prompt's own rates from my sample, the known-rejection gap shrinks from 12.2 to 1.0 per run. Those rates rest on only 4 to 11 rows, though. For both calls, the designer had accepted a near-identical run-1 finding as a real problem (`a1-s04-5`, `a1-s03-4`). That's why the report rests on "likely rejected" rather than the rule count.

## Messy data

The 200 run files turned out to be clean: they all parse, and every field is valid. The loader still handles mess:
- priority case and aliases, and unknown categories;
- bad or missing boxes;
- missing or duplicate ids;
- metadata that disagrees with the file path;
- unreadable or missing files, and lists longer than the cap.

A missing file counts as missing, not as "no findings". `tests/fixtures/messy_c` exercises all of this.

The real mess was in what findings mean:

| Problem | Example | How it's handled |
|---|---|---|
| Right element, wrong problem | a1-s08-4 says "Skip for now" competes with the primary button; the planted problem is its shape | requires the defect, not just the element |
| Right problem, wrong box | a1-s10-1 names the row exactly, but its box overlaps the planted one by 1% | matches the element's text |
| Truncated or odd text | `Partiall...`, `…` vs `...`, curly quotes, non-breaking hyphens | normalises text and matches truncated prefixes |
| Same defect, different framing | s09-p2 is an "extra gap above Time zone"; A says "Time zone sits 26px lower" | related-kind vocabulary, and the answer key's "any wording" rule |
| Keyword traps for rejections | an "empty area below the table" finding that is really about missing pagination | rules check the complaint, with veto phrases |
| Labels contradict each other | the designer rejected 3 findings that are planted problems and confirmed 2 their own list forbids | precedence rule plus `results/label_conflicts.csv`; nothing is silently resolved |
| A whole-card box overlaps everything | s20's order-summary card | transfer also requires the same complaint theme; the one remaining miss is measured in the spot-checks |

## Decisions, and what I rejected

- **The answer key over the matcher, but only when it covers both prompts.** The matcher gets 2–7% of links wrong. Hand labels for one prompt and matcher labels for the other would turn the matcher's errors into a difference between prompts.
- **An equal budget as well as all findings.** B may list 10 findings to A's 6, so I also compare the first 6.
- **Noise as findings per run, not as a rate.** B's rejection *rate* looks like A's because B's lists are longer. A reader still has to get through every finding.
- **A borrowed verdict needs the same complaint, not just the same element.** A different complaint about the same button is a different finding.
- **A per-screen-type rejection rate instead of one 33% for everything.** Findings on screens with no planted problem were rejected far more often (54% vs 26%). I noticed that split after seeing the data, so the flat rate stays as a robustness row. The verdict is the same under both.
- **A fixed decision rule.** An interval has to exclude zero. P-values, Holm adjustment and per-problem Fisher tests are shown as checks only. No per-problem difference is significant, and the report says so.
- **The designer's review as an audit, not ground truth.** It covers one run of one prompt, and it contradicts the other label sources 5 times. Those conflicts are listed in `results/label_conflicts.csv`, not quietly resolved.
- **Rules and vocabulary live in JSON,** so a new rejection or problem type needs no code change.
- **Rejected: an LLM or embedding judge.** It needs live model calls, isn't deterministic, and would need this answer key to validate it anyway.

## Extending it

| To | Do this |
|---|---|
| Compare a new prompt | Use `--candidate runs/c`, and `--baseline` if needed. Add `prompts/prompt_c.md` so the tool knows the cap. |
| Score it with the answer key | Label every list of C in `answer_key/gold_links.json`, with a fingerprint from `critique_eval.gold.fingerprint`. Until then both prompts use the matcher. |
| Add designer reviews | Add `labels/reviewed_<name>.jsonl` with one `{"finding_id", "verdict", "note"}` per line. They feed the audit and the noise estimate. |
| Add a known rejection | Add it to `labels/known_rejections.json` and a rule to `config/rejection_rules.json` (the summary warns if you forget the rule). Add a case to `tests/test_rejections.py`. |
| Add a kind of planted problem | Add its vocabulary to `config/kinds.json`, then run `tests/test_match.py`. |
| Change what decides | Edit `criteria`, `severity_weights` and `noise` in `config/eval.json`. |

## Limitations

- **20 synthetic screens.** Both prompts find most planted problems in every run, so differences in recall are hard to detect.
- **The labels are mostly one labeller's.** The answer key, the rule checks and the spot-checks are Claude Code's judgment under my rules, not the designer's. My blind check covers 80 items, not the whole key.
- **"Likely rejected" rests on one reviewed run of A.** Most of B's unreviewed findings get only a modelled rate, so B's bounds are wide.
- **Five runs per prompt is coarse.**

## With another week

1. **Get designer verdicts.** Send the top of `results/review_queue.csv`, the 6 label conflicts, and the calls where my check and the key disagree. This narrows the biggest estimate in the report.
2. **Run prompt C,** and label its lists.
3. **Add more screens, with more problems of each kind.** At the size observed, a recall difference would need far more than 20 screens to show up.
4. **Make priority a criterion.** Both prompts call three P0s P1 in every run.
5. **Try an LLM judge** for links, calibrated against the answer key.

## How I used AI

I used Claude Code (Claude Opus) as a pair programmer for the whole build. It wrote the code, tests and first drafts of these documents. I made the calls that shape the answer: the plan and timebox, the strong/partial matching rule, the hard gold-set cases, and the recommendation.

Where it needed correcting:
- The first matcher matched generic words ("small", a lone "Pro") on unrelated elements, and matching by box alone credited findings about the right element but the wrong problem.
- The first bootstrap ignored run-to-run noise. A test comparing A with itself caught it.
- Several rejection rules first fired on the wrong findings. Every hit was then checked by hand and the rules fixed.
- My first report said A missed the s17 "+" tap target twice. The full answer key showed the matcher had missed those links.

Who labelled what: Claude Code labelled runs 2–5 of the answer key, checked the rule hits by hand and did the spot-checks. I didn't re-check each of those links. I did the 80-item blind check myself.

## Where I stopped

Everything I planned is built and checked. Two things are left, and both need people:
- designer verdicts on the findings nobody has reviewed;
- settling where my blind check disagrees with the key (13 links and 5 rejection calls).

In all, this took about 5 hours, including my own labelling and a final review.
