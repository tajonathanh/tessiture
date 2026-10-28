---
type: note
created: 2026-10-27
tags: [project, music, recommender-systems, redesign, evaluation]
---

# Every screen element → what it measures

Framework: Knijnenburg et al. 2012 ("Explaining the user experience of recommender systems", UMUAI 22).
Objective system aspects (OSA) change perceptions (subjective system aspects, SSA), which change experience
(EXP) and behaviour (INT). ResQue (Pu, Chen & Hu 2011) supplies the questionnaire constructs; the 15-item survey
itself is still Task 11. Rule used here: an element earns its place only if it serves a construct we measure, and
it must not differ between the two teams unless that difference *is* the treatment (the algorithm).

## Picks screen (the measuring tool)

| Element | Framework role | Construct | Logged as | Same for both teams? |
|---|---|---|---|---|
| Which tracks fill the 18 slots | OSA: algorithm | The treatment: cooc vs ALS | `slots.source`, `team`, `team_first` | No, by design |
| Card order (team-draft) | OSA: presentation | Position effect, controlled by interleaving | `slots.position` | Coin-flip balanced |
| Cover + play on cover | OSA: presentation → INT | ResQue *attractiveness*, *enjoyability*; play = consumption | `play`, `play_progress` | Yes |
| Title (≤ 2 lines), artist (1 line) | OSA: presentation | ResQue *familiarity* (do I know this?), *information sufficiency* | `impression` | Yes |
| Reason line "Because you added *X*" | OSA: presentation (explanation) | ResQue *explanation*, *transparency* (Tintarev & Masthoff aim: **transparency**) | stored in `slots.reason` | **Yes since this redesign**: one template, each model names its own top seed |
| ♥ Save | INT | Primary outcome (team saves → decisive list) | `save`, `unsave` | Yes |
| ✕ Skip | INT | Negative feedback; ResQue *control* | `skip` | Yes |
| Listen on Apple Music | INT | ResQue *use intentions* (leaving to listen fully) | `open_apple` | Yes |
| "No preview found" | OSA: presentation (missing data) | Confound if the rate differs by team | `no_preview` → report's *playable share* per source | Must be checked, see `adr-0001-pick-card-layout.md` |
| Wildcard line on random slots | OSA: presentation | Position baseline (random content at random positions) | `source = random` → report's *position bias* chart | n/a |
| Popular banner (no match) | OSA: presentation | Honesty about cold start | `lists.path` | n/a (excluded from the comparison) |

## Other screens

| Screen / element | Construct | Logged as |
|---|---|---|
| Consent | SC: privacy concern (Knijnenburg's preference-elicitation vs privacy trade-off) | `users.consent_at`, decline = nothing logged |
| Add playlist (paste / Deezer / search) | ResQue *interaction adequacy*, *ease of use* | — (drop-off not logged before consent) |
| Check your songs, "18 of 25 recognised" | ResQue *transparency*, *control* (remove seeds) | `lists.n_seeds_in`, `n_seeds_matched` |
| Saved list, copy as text | ResQue *usefulness*, *use intentions* | — |
| Survey after the 3rd list | EXP + SSA directly: ResQue short form | `survey` (Task 11) |

## What this map does not cover

Personal characteristics (musical sophistication, Millecamp et al. 2019) are not asked, so explanation effects
cannot be split by user type. That is a stated limitation, not an oversight to fix before launch.
