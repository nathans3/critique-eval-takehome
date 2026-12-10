# Should we replace prompt A with prompt B?

**No. Keep A.** B finds the same planted problems as A (A 89%, B 90% severity-weighted, well inside the noise). But every B run raises an estimated 29 more findings that the designer would reject (A 33, B 62 per run), many of them complaints the designer has already ruled out. B's one real gain, the s01 "Export" P0, is worth carrying into a prompt C, not worth switching for.

## Evidence

5 runs per prompt, 20 screens, 51 planted problems. A hand-labelled answer key covering all 180 lists decides which planted problems each finding finds; I checked a blind sample of it (see "Labels"). Intervals: bootstrap over screens and runs. Every number is in `results/summary.md` (`python3 -m critique_eval`).

| Per 20-screen run | A | B | B − A [95% CI] | |
|---|---|---|---|---|
| Planted problems found, severity-weighted | 89% | 90% | +0.6 pts [−4.7, +7.1] | within noise |
| Same, first 6 findings only | 89% | 85% | −4.1 pts [−8.9, −0.4] | worse by the key; a tie by my check |
| P0s found in the top 3 | 8 of 9 | 8 of 9 | 0 | same |
| Findings the designer would likely reject (est.) | 33.0 | 61.7 | +28.7 [+21.1, +37.4] | **worse in every run** |
| Findings matching a known rejection | 13.2 | 25.4 | +12.2 [+4.2, +21.8] | worse in every run; size not confirmed |
| Findings to read | 120 | 191 | +71 | |

**What B's extra findings cost.** B's positions 7–10 add 71 findings per run: 2.8 planted problems, 12.8 known rejections and 54.8 others. Over the whole list B gains 0.6 severity points per run (less than one P1) for 28.7 more likely-rejected findings: about 48 rejections per point. A reader needs 4.3 B findings per problem found, against 2.7 for A. Filtering doesn't rescue B: with every rule-flagged finding dropped from both prompts, B still has 16.5 more likely-rejected findings per run.

**Why the teammate's first look differed.** Their run-1 counts reproduce (44 vs 48 problems found, lenient; 16 vs 26 known rejections; theirs were 44 vs 47 and 17 vs 25). But run 1 was B's best run (strict range 42–46); B had 10 slots to A's 6; and the known-rejection *rate* they compared (14% vs 13%) hides that B raises 12 more per run.

## Where each prompt is worse

**B adds noise the designer has ruled out** (A vs B, totals over 5 runs): overflow menus 1 vs 17, hamburger 0 vs 9, share and heart icons 0 vs 10, editor avatars 0 vs 4, "fill the empty space" 28 vs 45. That is what B's "every control self-explanatory" line asks for.

**Per problem.** None of these is significant on its own (Fisher p = 0.17 each; 1.00 after adjusting for 51 problems):
- A never finds the s01 Export P0. B finds it in 3 of 5 runs, but at position 9–10 and labelled hygiene.
- B finds the s03 "Notes to client" label in 2 of 5 runs; A finds it in 5 of 5.

**Both.** Neither ever finds the s04 row spacing or the s08 "Skip" button shape. Both label three P0s as P1 in every run (s10, s12, s14). The host fixes in priority order, so that matters as much as A vs B.

## How confident

**High that B is not an improvement as written.** This rests on "likely rejected": every B run (58.9 or more) is above every A run (36 or less), and adjusted for six criteria p < 0.001. It holds under all 12 alternative analysis choices in the summary (among them the matcher's links, my own link labels, other noise models, and dropping the empty-space rule or the icon-heavy screens) and with any one screen left out. Re-weighted by my answers on the rejection rules, the gap is 20.8 to 30.0 per run.

**Low on recall; treat it as a tie.** The first-6 "worse" disappears under 8 of the 12 alternatives, my own link labels among them, and when any of four screens is left out. Two halves of B's own runs differ by as much: −4.8 pts [−12.0, 0.0].

**Medium on "likely rejected".** Only A run 1 was reviewed. An unjudged finding takes the designer's verdict on the same complaint in that run when there is one; a hand check found the same complaint in 36 of 40. Otherwise it gets a rate: 54% on screens without planted problems and 26% elsewhere. I chose that split after seeing the data, though it predicts better out of sample. Even if none of B's rate-based findings were rejected, B would be at 36 to A's 33.

**Labels.** Claude Code labelled the answer key blind to the matcher, under the rule I set. I then labelled a blind sample of 80 items myself, weighted toward hard cases.
- *Links:* I agree with the key on 37 of 50 pairs (κ 0.60). Weighted back to all pairs, 99% of the key's links are ones I'd make, but I'd add more on near-misses (about 544 to its 463). Counting every near-miss as found still leaves recall a tie.
- *Rules:* we agree on whether a known rejection applies for 26 of 30 (κ 0.73), but my check doesn't confirm the *size* of the known-rejection gap. My two extra rejection calls were both A findings, so with each prompt's own rates (from 4 to 11 rows) it falls from 12.2 to 1.0; pooled, it is 13.9. The designer accepted near-identical run-1 findings for both calls as real problems, so I keep the count but don't rest the decision on it.

**What would change my mind:** designer verdicts showing B's extra findings are mostly wanted. `results/review_queue.csv` makes that cheap: 263 distinct complaints, of which 40 cover 39% of the unjudged findings.

## Next steps

1. **Prompt C:** A, plus B's line on competing primary actions and tap targets, plus the "don't flag" list, with a cap of 6. Run `python3 -m critique_eval --candidate runs/c`. C has no answer key, so the tool will use the matcher for both prompts. The matcher makes about 80% of the links I would, so label C's lists before trusting a small recall difference.
2. **Send the designer** the top of the review queue, candidate rules for what they keep rejecting (light-grey secondary text recurs most), and the two calls where my check and the rules differ (is a too-small overflow menu a real problem?).
3. **Settle the 6 label conflicts** listed in the summary.
