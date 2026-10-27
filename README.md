---
type: project
status: active
created: 2026-10-26
due:
tags: [project, music, recommender-systems]
---
# Music recommender

## Goal
A playlist-continuation recommender trained on ListenBrainz data and tested on my own Apple Music history. "Done" for v1 = a model that beats the co-occurrence baseline offline and in a blind listening test.

## Next actions
- [ ] Request Apple data at privacy.apple.com (Apple Media Services information) 📅 2026-10-26
- [x] Review the spec
- [ ] When the export arrives: `python -m uv run musicrec evaluate --split test --sample 5000 --apple "<path>\Apple Music Play Activity.csv" --models popular,cooc`
- [ ] Then `musicrec human-sheet --apple <csv> --model cooc`, rate with 5–10 friends, then `musicrec human-analyse`

## v2: public app (branch `v2`, built 2026-10-27)
Mobile web app: import a playlist from any service (file/text, Deezer link, iTunes search) → 20 picks (co-occurrence vs ALS interleaved + 2 random) → preview, save, open in Apple Music. A consented, pre-registered study decides which model wins (`docs/preregistration.md`: 60 users × 5 lists, stop at 180 decisive lists from ≥ 60 users or day 21).
- [x] Task 10: deployed to Render + Neon. Live at https://tessiture-khns.onrender.com in **preview mode** (no contact email yet, so nothing is logged)
- [ ] Open the study: set `CONTACT_EMAIL` in Render's Environment tab
- [ ] Phase 0: think-aloud with 3–5 friends (`?ref=thinkaloud`, `docs/think-aloud-script.md`), then `musicrec purge-cohort --cohort thinkaloud`
- [ ] Phase 1: A/A for 3 days and ≥ 300 impressions → `musicrec app-report --phase aa`; then fill the prereg start/stop timestamps and switch to `PHASE=study`
- [ ] Task 11: ResQue survey, blocked on the paper PDF (comp.hkbu.edu.hk/~lichen/download/p157-pu.pdf → save into `docs/`)

## Results v1 (2026-10-26)
ListenBrainz dump 2744 (CC0): 7.48M listens → 247,597 sessions. Test: 5,000 sessions from the last 7 days.

| Model | R-precision | NDCG@10 | Recall@50 | Long-tail share |
|---|---|---|---|---|
| Most popular | 0.0003 | 0.0003 | 0.003 | 0.00 |
| **Co-occurrence** | **0.026** | **0.036** | **0.061** | 0.40 |
| ALS (256 factors, α 100) | 0.016 | 0.023 | 0.056 | 0.34 |
| item2vec | 0.016 | 0.022 | 0.040 | 0.62 |

Co-occurrence wins. Per the spec's rule, the baseline is the v1 result. 35% of test sessions had no known seed track, and niche listeners get ~0 for every model.

## Notes
- Code: `src/musicrec/`; run with `python -m uv run musicrec --help`. Data lives in `~/musicrec-data` (outside OneDrive).
- Tracks are keyed by normalised artist + title: only 2.4% of ListenBrainz listens have MusicBrainz IDs.
- Spec: `docs/superpowers/specs/2026-10-26-music-recommender-design.md`
- Original capture: [[2026-10-26-1821-music-recommender-app]]

## Related
