# Should we replace prompt A with prompt B?

**No, not as written. Keep A.**
- B finds about the same planted problems as A: +1 per run, which is inside run-to-run noise.
- B roughly doubles the findings the designer has already said not to raise (13 → 25 per run).
- Given the same budget of 6 findings, B is no better than A.

B has one real gain: the s01 "Export" P0, which A never finds. B finds it in 3 of 5 runs, but at rank 9–10 and labelled hygiene. That gain is worth carrying into a prompt C. It is not worth switching for.

## Evidence

The data covers 5 runs per prompt, 20 screens and 51 planted problems. Every number below comes from `results/summary.md` (`python3 -m critique_eval`).

| Per 20-screen run | A | B | B − A [95% CI] | |
|---|---|---|---|---|
| Planted problems found (strict) | 43.2 (40–45) | 44.2 (42–47) | +1.0 | |
| Severity-weighted share found, all findings | 88% | 90% | +2.4 pts [−3.0, +9.2] | within noise |
| Same, first 6 findings only | 88% | 85% | −2.8 pts [−8.3, +2.5] | within noise |
| P0s found in the top 3 | 8 of 9 | 8 of 9 | 0 | same |
| Findings matching a known rejection | 13.2 (11–16) | 25.4 (23–29) | +12.2 [+4.2, +21.8] | **worse in every run** |
| Findings the designer would likely reject (est.) | 34 | 65 | +31 [+25, +38] | **worse in every run** |
| Total findings | 120 | 191 | +71 | |
| Findings on the 2 screens with no planted problem | 12 | 16.6 | +4.6 [0, +12] | within noise (only 2 screens) |

The intervals come from a bootstrap that resamples screens (paired across prompts) and runs. "Within noise" means the interval includes 0.

**B's list is A's list plus four more slots.** Within its first 6 findings, B matches A on noise:

| First 6 findings, per run | A | B |
|---|---|---|
| Known rejections | 13.2 | 12.6 |
| Likely rejected | 33.8 | 33.7 |

B's findings 7–10 add 71 per run:
- 3.0 more planted problems;
- 12.8 known rejections;
- 54.8 findings that are neither.

Its first 6 findings catch 2 fewer planted problems than A's, so B's net gain is +1 problem per run.

## Why this differs from the teammate's first look

Their run-1 numbers reproduce:

| Run 1 | Teammate (by eye) | This tool |
|---|---|---|
| Planted problems found, A vs B | 44 vs 47 | 44 vs 48 lenient, 43 vs 47 strict |
| Total findings, A vs B | 120 vs 190 | 120 vs 190 |
| Known rejections, A vs B | 17 vs 25 | 16 vs 26 |

The conclusion doesn't reproduce, for four reasons:
1. **One run is inside the noise.** Two runs of the same prompt differ by up to 5 found problems (A ranges 40–45). Run 1 was B's best run (47). Over 5 runs the gap is +1.
2. **B had 10 slots and A had 6.** Given the same 6, B finds 2 fewer.
3. **A rate hides the count.** 14% vs 13% looks equal. But B adds 12 more items per run that the designer has already turned down, inside 71 more findings to read.
4. **The known-rejection list is only part of what the designer rejects.** In the reviewed run, the designer also rejected 20 of the 60 findings (33%) that are neither planted nor on the list ("Not an issue on this screen"). At that rate, B adds about 31 likely-rejected findings per run.

## Where each prompt is worse

**B is worse on noise.** It raises things A never does, all of which the designer has ruled out (totals over 5 runs):

| Known rejection | A | B |
|---|---|---|
| Overflow ⋮ menus | 1 | 17 |
| Hamburger | 0 | 9 |
| Share icon | 0 | 5 |
| Heart icon | 0 | 5 |
| Editor avatars | 0 | 4 |
| Requests to fill empty space | 28 | 45 |

This is what B's "check every control is self-explanatory" line asks for. B also:
- finds the s03 "Notes to client" detached label less often (3/5 runs vs 5/5) and lower in the list (ranks 4–8 vs 3–5);
- puts more findings on clean screens in every run.

**A is worse on two problems:**
- the s01 Export P0, which A finds in 0 of 5 runs and B in 3 of 5 (B's only P0 gain);
- the s17 "+" tap target, which A finds in 3 of 5 runs and B in 5 of 5.

**Shared weaknesses:**
- Neither prompt ever finds the s04 row-spacing problem or the s08 "Skip" button-shape problem.
- Both under-call priority. Only 54–57% of found problems get the planted severity. Of the P0s found, 4 of A's 8 per run and 3–4 of B's are labelled P1 or hygiene. The host fixes in priority order, so this matters as much as A vs B.

## How confident

**High that B is not an improvement as written.**
- Every B run has more known-rejection findings than every A run.
- The difference (+12 per run) is about twice the largest gap between two runs of the same prompt (5–6).
- The verdict is the same with lenient matching and with unweighted severity.
- The known-rejection count doesn't depend on any estimate.

**Low on the size of the recall difference.** It could be anywhere from about −3 to +9 points. There are only 20 synthetic screens, and most problems are found by both prompts in every run.

**Medium-low on "likely rejected".** The 33% rate comes from A's findings, and no one has reviewed B's. The honest bounds for B are 25–143 rejected findings per run, against 13–75 for A.

**The labels disagree with each other.** The tool reports these conflicts rather than hiding them:
- the designer rejected 3 findings that describe planted problems;
- the designer confirmed 2 findings their own list forbids;
- the designer review covers only A, so it isn't used to score either prompt.

**The matcher was checked by hand.** The matcher decides whether a finding "found" a planted problem. It agrees with all 92 hand-labelled links in run 1, where it was tuned; one of them is scored a grade weaker or stronger than the hand label. On a held-out sample of 8 lists from runs 2–5 it found 18 of 18 links and added 1 false one.

**What would change my mind:** designer verdicts on a B run showing that its extra findings are mostly wanted. Even then, the Export P0 would have to be worth 12 known-rejection findings per run.

## Next step

1. **Write a prompt C:** A, plus one targeted line from B ("check that two actions don't compete as primary, and that tap targets are big enough"), plus the designer's "don't flag" list. Keep the cap at 6. Run it 5 times, then run `python3 -m critique_eval --candidate runs/c`.
2. **Get designer verdicts on one B run's 117 unlabelled findings,** to replace the estimate.
3. **Ask the designer about the 5 label conflicts.**
