---
type: preregistration
created: 2026-10-27
tags: [project, music, recommender-systems, study, preregistration]
---

# Pre-registration: does ALS beat co-occurrence?

Written before any phase-2 (study) data exists. It follows spec section 8. The git commit timestamp of this file is the evidence that the rule came before the data. It is committed again, unchanged except the two blank timestamps (study start and stop), on the day phase 2 starts.

## Hypothesis

In the v1 offline evaluation, NDCG@10 was **0.023 for ALS against 0.036 for co-occurrence** (cooc). The prediction is that **ALS loses**: users will save fewer of its recommendations than cooc's. The test below is nonetheless two-sided in its verdict, so an ALS win is reported as such.

## Design

Each user gets 20-card lists: 18 team-draft interleaved cards (team A = cooc, the incumbent; team B = als, the challenger) and 2 random cards. Phase 1 (A/A, cooc vs cooc_b) must pass the A/A gate of spec 8.3 before phase 2 starts.

## Primary metric and test

- A **decisive list** is a model-path study-phase list where the two teams got a different number of final saves (a save not later undone by an unsave; saves on random cards do not count).
- Metric: the **ALS win rate** = decisive lists won by ALS / decisive lists.
- Test: 95% percentile CI from a **user-level cluster bootstrap** (resample users with replacement, pool their decisive lists, 10,000 resamples, seed 42). Run by `musicrec app-report --phase study --teams cooc,als --since <start> --until <stop>` (the two timestamps under Stop rule; the window is applied to `lists.created_at` before every other step).

## Verdict rule

- **ALS wins** if the lower bound of the CI is above 0.5.
- **Co-occurrence wins** if the upper bound is below 0.5.
- Otherwise: **inconclusive at N = ...** (N = decisive lists).

The report states the number of users and warns when it is under 10 ("few clusters: interval may be too narrow").

## Target N and power

Decided by `musicrec simulate-study` (200 simulations per cell, `n_boot` = 1000 inside simulations, seed 0). The conservative grid below is `musicrec simulate-study --user-sd 0.2 --uneven --users 5,10,20,40,60,80 --lists 5,10,20`; the reference grid is `musicrec simulate-study --users 5,10,20,40 --lists 5,10,20`. The real `report.py` code (`decisive_lists`, `cluster_bootstrap`, `verdict`) decides each simulation. Power is the share of simulations with verdict "als wins" at a true mean ALS win rate of 0.65.

Assumptions, all of them guesses made before any data:
- each user has a personal win probability drawn from Normal(0.65, user sd), clipped to [0, 1];
- 60% of lists are decisive (equal saves otherwise, 0 or 1 each); a decisive list has 2-vs-1 or 1-vs-0 saves;
- reference scenario: user sd 0.1 and every user makes exactly the same number of lists;
- **conservative scenario: user sd 0.2 and uneven lists per user**, drawn as 1 + Poisson(lists - 1) so the mean is the column value but some users make 1 list and a few make many;
- 20 slots per list, 18 interleaved plus 2 random; users never trip the bot rules.

**Conservative scenario (user sd 0.2, uneven), used for the target:**

| users \ lists per user (mean) | 5 | 10 | 20 |
|---|---|---|---|
| 5 | 0.24 | 0.38 | 0.43 |
| 10 | 0.34 | 0.47 | 0.52 |
| 20 | 0.60 | 0.71 | **0.81** |
| 40 | 0.79 | 0.91 | 0.98 |
| 60 | **0.92** | 0.98 | 0.99 |
| 80 | 0.98 | 1.00 | 1.00 |

**Reference scenario (user sd 0.1, equal lists):**

| users \ lists per user | 5 | 10 | 20 |
|---|---|---|---|
| 5 | 0.35 | 0.47 | 0.62 |
| 10 | 0.41 | 0.62 | 0.78 |
| 20 | 0.64 | 0.88 | 0.96 |
| 40 | 0.91 | 0.99 | 1.00 |

**Target N (conservative scenario, smallest total lists with power of at least 0.8): 60 users x 5 lists = 300 lists, power 0.92. Expected decisive lists T = 300 x 0.6 = 180.** The fewer-user alternative is 20 users x 20 lists = 400 lists (T = 240), power 0.81. The grid was extended to 60 and 80 users because the conservative scenario does not reach 0.8 below 20 x 20.

For reference, spec 8.2 gives rough decisive-list counts for 80% power under a binomial model without user clustering: about 85 at 65%, about 190 at 60%, about 780 at 55%. The clustered, conservative simulation needs about 180 at 65%. A true ALS win rate of 60% or lower will most likely end inconclusive at T, and the prediction above is that ALS is at or below 50%.

The target assumes Jonathan + friends + public users. **If expected recruitment can't reach target N, the claim is directional, for these participants.**

## Stop rule

One rule: **stop when the study phase has at least 180 decisive lists (counted exactly as `app-report --phase study --teams cooc,als --since <start> --until <stop>` counts them, after all exclusions) contributed by at least 60 users, or at the end of day 21 of the study phase, whichever comes first. If the study stops at day 21 without both conditions met, the result is reported as directional, for these participants.** Interim `app-report` runs are for monitoring only.

- Phase 2 start (UTC): **`____-__-__T__:__Z` (fill in on launch day)**
- Stop (start + 21 days, UTC): **`____-__-__T__:__Z` (fill in on launch day)**

## Exclusions

1. Fallback lists (`artist_fallback`, `popular`): not model-path, left out of the primary metric.
2. Think-aloud users (joined with `?ref=thinkaloud`, logged as cohort `thinkaloud`): `app-report` leaves them out of the primary metric, and their data is deleted with `musicrec purge-cohort --db <url> --cohort thinkaloud`.
3. Lists created before the study-start timestamp above (Jonathan's pre-launch test lists): applied mechanically with `app-report --since <start>`.
4. Bots: more than 50 lists in one UTC day (server time), or a list with saves on more than 15 of its 20 cards, each within 10 s of that card's impression by the device clock.

Users who withdraw consent later keep their pre-withdrawal lists in the analysis (report line states how many).

## Robustness checks (added 2026-10-27, before any study or A/A data exists)

These do not change the primary metric, the exclusions or the verdict rule. They are printed next to the verdict so that a reader can judge it:

1. **Sensitivity without one-sided users.** A one-sided user has 3 or more decisive lists, all won by the same team. The verdict is recomputed without them. If the verdict changes, the report says so with a WARNING and the result is reported as **not robust to scripted fake users**, alongside the primary verdict.
2. **Fragility.** About how many scripted users (5 decisive lists each, all for one team) would change the verdict (`fragility()` in `study/report.py`, binary search on the seeded bootstrap).

Why: the security review found that a paced script with a fresh cookie per fake user passes both bot rules, and that about 6 such users overturn a null result of 30 honest users × 10 lists (tests in `tests/test_report.py`).

## Limitations

- ~~Reason lines differ by source (spec §5.4), so a careful user could infer which model produced a card.~~ Changed 2026-10-28, before any A/A or study data exists (`docs/redesign/adr-0001-pick-card-layout.md`): both teams now use one template, "Because you added *X*", where *X* is the seed with the largest term in the picking model's own score. Residual, measured on 300 real study lists: each model leans on different seeds, so within a list the named seed still sorts cards by team 83% of the time (it was 100% with the old lines). The user cannot tell which group is which model; what remains reflects the models' own seed reliance, not the wording.
- Previews are missing for about 13% of model cards (cooc 14%, ALS 12%, 90 cards each, paced iTunes measurement), much more for niche tastes (60–80% on SoundCloud-style lists). The report prints playable share per source; a gap between teams would be a confound.
- The model zip is public, so a script can compute both rankings and know which team placed each card. See the robustness checks above.

## After the study

The winner (cooc if inconclusive) keeps being interleaved against ALS so the public app keeps producing an unbiased log for v3. Those lists are logged with phase `post` (`PHASE=post`), so they never enter the study analysis.
