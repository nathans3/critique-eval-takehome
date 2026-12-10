## Agreement with a second labeller

Planted-problem links (50 pairs answered):

| Compared | Exact agreement | Cohen's κ (strong/partial/none) | κ (link / no link) | κ, each repeated case once (39 cases) |
|---|---|---|---|---|
| answer key vs second labeller | 37/50 | 0.60 | 0.62 | 0.63 |
| matcher vs second labeller | 29/50 | 0.35 | 0.18 | 0.33 |
| answer key vs matcher | 37/50 | 0.60 | 0.46 | 0.55 |

Repeated cases: 3 planted problems are paired with the same element in several rows (the critic repeats itself across runs; 14 rows in all). The last column weights each row by 1/(rows in its case) so each case counts once. The second labeller answered 1 of these 3 cases the same way every time.

Disagreements with the answer key: L02 a2-s07-1→s07-p1: key strong, second labeller partial; L08 a5-s19-2→s19-p1: key strong, second labeller partial; L09 b1-s15-3→s15-p1: key partial, second labeller none; L14 b2-s15-3→s15-p1: key partial, second labeller none; L17 b2-s13-3→s13-p1: key none, second labeller partial; L22 a2-s15-3→s15-p1: key partial, second labeller none; L27 b1-s13-3→s13-p2: key partial, second labeller strong; L30 b1-s13-9→s13-p2: key none, second labeller partial; L31 b4-s11-5→s11-p3: key none, second labeller strong; L34 b3-s01-5→s01-p2: key none, second labeller partial; L35 b1-s13-2→s13-p2: key none, second labeller partial; L39 a5-s15-3→s15-p1: key partial, second labeller strong; L42 a2-s08-4→s08-p3: key none, second labeller strong.

Weighted to every pair in the data (each row stands for its group):

| Group | Pairs in the data | Rows answered | Second labeller: strong / partial / none |
|---|---|---|---|
| strong | 445 | 20 | 18 / 2 / 0 |
| partial | 18 | 10 | 2 / 5 / 3 |
| matcher only | 19 | 10 | 0 / 2 / 8 |
| near-miss | 206 | 10 | 2 / 2 / 6 |

| Compared with the second labeller | Links | Precision (they agree a link exists) | Recall (share of their links it makes) |
|---|---|---|---|
| answer key | 463 | 0.99 | 0.84 |
| matcher | 458 | 0.96 | 0.80 |

The second labeller would link about 544 pairs where the answer key links 463. The near-miss rate rests on 10 rows (4 linked; 95% CI 17%–69%), so the answer key's recall against the second labeller lies roughly between 0.76 and 0.92.

Known rejections (30 findings answered): the rules and the second labeller agree on whether any known rejection applies for 26/30 (κ 0.73) and on the exact rule for 25/30 (κ 0.75).

Disagreements: R05 a5-s15-6: rules none, second labeller kr-02; R09 b2-s12-4: rules kr-07, second labeller kr-02; R13 a2-s07-4: rules kr-06, second labeller none; R16 a5-s03-5: rules none, second labeller kr-12; R23 b5-s17-9: rules kr-06, second labeller none.

Known rejections per run, projected from the second labeller's answers (rule hits × the share they confirm + near-misses × the share they flag):

| Prompt | Rule hits confirmed | Near-misses flagged | Rules (as reported) | Projected, pooled rates | Projected, this prompt's own rates |
|---|---|---|---|---|---|
| a | 4/5 | 2/4 | 13.2 | 14.5 | 21.9 |
| b | 9/10 | 0/11 | 25.4 | 28.4 | 22.9 |

Gap (b − a): 12.2 by the rules, 13.9 with pooled rates, 1.0 with each prompt's own rates. Pooled, the second labeller confirms 13/15 rule hits (95% CI 62%–96%) and flags 2/15 near-misses (4%–38%); the per-prompt rates rest on 5, 4, 10, 11 rows, so they are very uncertain.
