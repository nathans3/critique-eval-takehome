# Should we replace prompt A with prompt B?

**No. Keep A.** B finds the same planted problems as A (A 89%, B 90% severity-weighted, well inside the noise). But every B run raises about twice as many findings the designer has already said not to raise (A 13, B 25 per run), and an estimated 29 more per run that the designer would reject. B's one real gain, the s01 "Export" P0, is worth carrying into a prompt C, not worth switching for.

## Evidence

5 runs per prompt, 20 screens, 51 planted problems. A hand-labelled answer key covering all 180 lists decides which planted problems each finding finds. Intervals: bootstrap over screens and runs. Every number is in `results/summary.md` (`python3 -m critique_eval`).

| Per 20-screen run | A | B | B − A [95% CI] | |
|---|---|---|---|---|
| Planted problems found, severity-weighted | 89% | 90% | +0.6 pts [−4.7, +7.1] | within noise |
| Same, first 6 findings only | 89% | 85% | −4.1 pts [−8.9, −0.4] | worse, but fragile |
| P0s found in the top 3 | 8 of 9 | 8 of 9 | 0 | same |
| Findings matching a known rejection | 13.2 | 25.4 | +12.2 [+4.2, +21.8] | **worse in every run** |
| Findings the designer would likely reject (est.) | 33.0 | 61.7 | +28.7 [+21.1, +37.4] | **worse in every run** |
| Findings to read | 120 | 191 | +71 | |

**What B's extra findings cost.** B's positions 7–10 add 71 findings per run: 2.8 planted problems, 12.8 known rejections and 54.8 others. Over the whole list B gains 0.6 severity points per run (less than one P1) for 28.7 more likely-rejected findings: about 48 rejections per point. B is also weaker at the top. Its first two findings per screen find 26.8 problems per run, against A's 30.8. A reader needs 4.3 B findings per problem found, against 2.7 for A. Filtering doesn't rescue B: with every rule-flagged finding dropped from both prompts, B still has 16.5 more likely-rejected findings per run and still finds less in its first 6.

**Why the teammate's first look differed.** Their run-1 counts reproduce (44 vs 48 problems found, lenient; 16 vs 26 known rejections; theirs were 44 vs 47 and 17 vs 25). But run 1 was B's best run (strict range 42–46); B had 10 slots to A's 6; and the known-rejection *rate* they compared (14% vs 13%) hides that B raises 12 more per run.

## Where each prompt is worse

**B adds noise the designer has ruled out** (A vs B, totals over 5 runs): overflow menus 1 vs 17, hamburger 0 vs 9, share and heart icons 0 vs 10, editor avatars 0 vs 4, "fill the empty space" 28 vs 45. That is what B's "every control self-explanatory" line asks for.

**Per problem.** None of these is significant on its own (Fisher p = 0.17 each; 1.00 after adjusting for 51 problems):
- A never finds the s01 Export P0. B finds it in 3 of 5 runs, but at position 9–10 and labelled hygiene.
- B finds the s03 "Notes to client" label in 2 of 5 runs; A finds it in 5 of 5.
- My first version said A missed the s17 "+" tap target twice. The answer key shows that was a matcher error: both prompts find it every time.

**Both.** Neither ever finds the s04 row spacing or the s08 "Skip" button shape. Both label three P0s as P1 in every run (s10, s12, s14). The host fixes in priority order, so that matters as much as A vs B.

## How confident

**High that B is not an improvement as written.** The known-rejection result needs no estimate: every B run is above every A run. It holds under 10 alternative analysis choices (matcher links, lenient matching, unweighted severity, budgets of 4–10, other noise models, without the empty-space rule or the icon-heavy screens) and with any one screen left out. Adjusted for six criteria, p = 0.004.

**Low on recall; treat it as a tie.** The first-6 "worse" disappears in several cases: with the matcher's links, with lenient matching, with unweighted severity, and when any of four screens is left out. Two halves of B's own runs differ by as much: −4.8 pts [−12.0, 0.0].

**Medium on "likely rejected".** Only A run 1 was reviewed. An unjudged finding takes the designer's verdict on the same complaint in that run when there is one; a hand check found the same complaint in 36 of 40. Otherwise it gets a rate: 54% on screens without planted problems and 26% elsewhere. I chose that split after seeing the data, though it predicts better out of sample. Even if none of B's rate-based findings were rejected, B would be at 36 to A's 33.

**Labels.** Claude Code labelled the answer key blind to the matcher, under the rule I set. The matcher agrees with it on 98% of found/not-found calls in 144 lists, and the overall verdict doesn't change. A sample of 90 findings showed no known rejection the rules miss (upper bound 4%). A blind second-person check is set up in `labelling/` but not yet done.

**What would change my mind:** designer verdicts showing B's extra findings are mostly wanted. `results/review_queue.csv` makes that cheap: 263 distinct complaints, of which 40 cover 39% of the unjudged findings.

## Next steps

1. **Prompt C:** A, plus B's line on competing primary actions and tap targets, plus the "don't flag" list, with a cap of 6. Run `python3 -m critique_eval --candidate runs/c`.
2. **Send the designer** the top of the review queue, plus candidate rules for what they keep rejecting (light-grey secondary text recurs most).
3. **Settle the 6 label conflicts** listed in the summary.
