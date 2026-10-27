---
type: preregistration
created: 2026-10-27
tags: [project, music, recommender-systems, study, preregistration]
---

# Pre-registration: does ALS beat co-occurrence?

Written before any phase-2 (study) data exists. It follows spec section 8. The git commit timestamp of this file is the evidence that the rule came before the data. It is committed again, unchanged in substance, on the day phase 2 starts, with the blanks below filled in.

## Hypothesis

In the v1 offline evaluation, NDCG@10 was **0.023 for ALS against 0.036 for co-occurrence** (cooc). The prediction is that **ALS loses**: users will save fewer of its recommendations than cooc's. The test below is nonetheless two-sided in its verdict, so an ALS win is reported as such.

## Design

Each user gets 20-card lists: 18 team-draft interleaved cards (team A = cooc, the incumbent; team B = als, the challenger) and 2 random cards. Phase 1 (A/A, cooc vs cooc_b) must pass the A/A gate of spec 8.3 before phase 2 starts.

## Primary metric and test

- A **decisive list** is a model-path study-phase list where the two teams got a different number of final saves (a save not later undone by an unsave; saves on random cards do not count).
- Metric: the **ALS win rate** = decisive lists won by ALS / decisive lists.
- Test: 95% percentile CI from a **user-level cluster bootstrap** (resample users with replacement, pool their decisive lists, 10,000 resamples, seed 42). Run by `musicrec app-report --phase study --teams cooc,als`.

## Verdict rule

- **ALS wins** if the lower bound of the CI is above 0.5.
- **Co-occurrence wins** if the upper bound is below 0.5.
- Otherwise: **inconclusive at N = ...** (N = decisive lists).

The report states the number of users and warns when it is under 10 ("few clusters: interval may be too narrow").

## Target N and power

Decided by `musicrec simulate-study` (200 simulations per cell, `n_boot` = 1000 inside simulations, seed 0, full grid in about 4 minutes). Simulated users have a personal win probability drawn from Normal(0.65, 0.1) clipped to [0, 1]; 60% of lists are decisive; the real `report.py` code decides each simulation. Power to detect a true ALS win rate of 0.65:

| users \ lists per user | 5 | 10 | 20 |
|---|---|---|---|
| 5 | 0.35 | 0.47 | 0.62 |
| 10 | 0.41 | 0.62 | 0.78 |
| 20 | 0.64 | **0.88** | 0.96 |
| 40 | 0.91 | 0.99 | 1.00 |

**Target N: 20 users x 10 lists each = 200 lists, about 120 decisive lists, power 0.88 at a true win rate of 0.65.** It is the smallest cell with power of at least 0.8 (40 x 5 has the same 200 lists but needs twice the users).

For reference, spec 8.2 gives rough decisive-list counts for 80% power under a simple binomial model with no user clustering: about 85 at 65%, about 190 at 60%, about 780 at 55%. The clustered simulation needs more (about 120 at 65%). A true ALS win rate of 60% or lower will most likely end inconclusive at the target N, and the prediction above is that ALS is at or below 50%.

Assumptions: the target assumes Jonathan + friends + public users. **If expected recruitment can't reach target N, the claim is directional, for these participants.**

## Stop rule

The study phase stops when the target N is reached (20 users with 10 lists each, or at least 120 decisive lists across at least 20 users) **or on day 21 of the study phase, whichever comes first**. No peeking-based stopping: interim `app-report` runs are for monitoring only.

- Phase 2 start date: **____-__-__ (fill in on launch day)**
- Stop date (start + 21 days): **____-__-__ (fill in on launch day)**

## Exclusions

1. Fallback lists (`artist_fallback`, `popular`): not model-path, left out of the primary metric.
2. Think-aloud users (joined with `?ref=thinkaloud`); their data is deleted.
3. Jonathan's test lists made before launch.
4. Bots: more than 50 lists in one UTC day (server time), or a list with saves on more than 15 of its 20 cards, each within 10 s of that card's impression by the device clock.

Users who withdraw consent later keep their pre-withdrawal lists in the analysis (report line states how many).

## After the study

The winner (cooc if inconclusive) keeps being interleaved against ALS so the public app keeps producing an unbiased log for v3.
