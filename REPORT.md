# Should we replace prompt A with prompt B?

**No. Keep A.** B finds the same planted problems as A: 90% vs 89%, severity-weighted, which is well within the noise. But each B run also raises about 29 more findings the designer would likely reject (62 vs 33 per run), and many of them are complaints the designer has already ruled out. B's one real gain is finding the s01 "Export" P0. That's worth carrying into a prompt C, but not worth switching for.

## Evidence

Each prompt has 5 runs on 20 screens with 51 planted problems. A hand-labelled answer key covering all 180 lists decides which planted problem each finding finds, and I checked a blind sample of it myself. Intervals come from a bootstrap over screens and runs; every number is in `results/summary.md`.

| Per 20-screen run | A | B | B − A [95% CI] | Verdict |
|---|---|---|---|---|
| Planted problems found, severity-weighted | 89% | 90% | +0.6 pts [−4.7, +7.1] | tie |
| Same, first 6 findings only | 89% | 85% | −4.1 pts [−8.9, −0.4] | worse by the key, a tie by my check |
| P0s found in the top 3 | 8 of 9 | 8 of 9 | 0 | same |
| Findings the designer would likely reject (estimated) | 33.0 | 61.7 | +28.7 [+21.1, +37.4] | **B worse in every run** |
| Findings matching a known rejection | 13.2 | 25.4 | +12.2 [+4.2, +21.8] | B worse; size not confirmed |
| Findings to read | 120 | 191 | +71 | |

B's positions 7 to 10 add 71 findings per run: 2.8 planted problems, 12.8 known rejections and 54.8 others. Across the whole list, B gains 0.6 severity points per run (less than one P1) for 28.7 more likely rejections. A reader needs 4.3 B findings for each problem found, against 2.7 for A. Filtering doesn't rescue B. Drop every rule-flagged finding from both prompts, and B still has 16.5 more likely rejections per run.

The teammate's first look came out differently because it used one run. Their counts reproduce (I get 44 vs 48 problems found, lenient, and 16 vs 26 known rejections; they had 44 vs 47 and 17 vs 25). But run 1 was B's best run, B had 10 slots to A's 6, and the known-rejection *rate* they compared (14% vs 13%) hides that B raises 12 more per run.

## Where each prompt is worse

**B raises noise the designer has ruled out.** Totals over 5 runs, A vs B:

| Complaint | A | B |
|---|---|---|
| Overflow menus | 1 | 17 |
| Hamburger menus | 0 | 9 |
| Share and heart icons | 0 | 10 |
| Editor avatars | 0 | 4 |
| "Fill the empty space" | 28 | 45 |

That is what B's instruction to make every control self-explanatory asks for.

**Problem by problem, nothing is significant on its own** (Fisher p = 0.17; 1.00 after adjusting for 51 problems). Two differences are still worth a look:
- A never finds the s01 Export P0. B finds it in 3 of 5 runs, but only at position 9 or 10, and labelled hygiene.
- A finds the s03 "Notes to client" label in all 5 runs; B finds it in 2.

**Both prompts** miss the s04 row spacing and the s08 "Skip" button shape in every run, and both call three P0s P1 every time (s10, s12, s14). Since the host fixes in priority order, that matters as much as A vs B.

## How confident I am

**High that B isn't an improvement as written.** This rests on "likely rejected". Every B run (58.9 or more) is above every A run (36 or less), with p < 0.001 after adjusting for six criteria. The verdict holds under all 12 alternative analysis choices in the summary (the matcher's links, my own labels, other noise models, dropping a rule or the icon-heavy screens) and with any one screen left out.

**Low on recall, so I treat it as a tie.** The first-6 gap disappears under 8 of the 12 alternatives, my own labels among them, and when any of four screens is left out.

**Medium on the size of the noise gap.** The designer reviewed only A's run 1. An unreviewed finding borrows the verdict on the same complaint in that run when there is one (right in 36 of 40 hand checks), and otherwise gets a rate: 54% on screens without planted problems, 26% elsewhere. I picked that split after seeing the data, though it also predicts better on held-out screens. Even if none of B's rate-based findings were rejected, B would be at 36 to A's 33.

**On the labels.** Claude Code labelled most of the answer key under my rules, and I labelled a blind sample of 80 items myself.
- *Links:* I agree with the key on 37 of 50 (κ 0.60). It is strict rather than wrong, and counting every near-miss as found still leaves recall a tie.
- *Rejections:* we agree on 26 of 30 (κ 0.73), but my answers don't confirm the size of the known-rejection gap. My two extra calls were both A findings, so with each prompt's own rates the gap shrinks from 12.2 to 1.0 per run (pooled: 13.9). Those rates rest on a handful of rows, and for both calls the designer had accepted a near-identical run-1 finding as a real problem. So I don't rest the decision on that count. On my answers, the "likely rejected" gap is still 20.8 to 30.0.

**What would change my mind:** designer verdicts showing that B's extra findings are mostly wanted. `results/review_queue.csv` makes those cheap to get: it has 263 distinct complaints, and the top 40 cover 39% of the unreviewed findings.

## Next steps

1. **Try a prompt C:** A, plus B's line on competing primary actions and tap targets, plus the designer's "don't flag" list, capped at 6. Run `python3 -m critique_eval --candidate runs/c`. Label C's lists before trusting a small recall difference, because the matcher misses about a fifth of the links I'd make.
2. **Ask the designer** about the top of the review queue, what they keep rejecting (light-grey secondary text comes up most), and whether an overflow menu too small to tap is a real problem.
3. **Settle the 6 label conflicts** listed in the summary.
