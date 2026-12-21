---
type: note
created: 2026-10-27
tags: [project, music, recommender-systems, redesign, baseline]
---

# Redesign step 1: baseline (before the think-aloud)

Material: `$MUSICREC_DATA/redesign-baseline/` (local, not in the repo) (picks JSON and scripts; the 34 screenshots were deleted on 2026-10-28, and `shots.py` retakes them from the same picks). Seeds: 3 real
ListenBrainz test sessions (seeded sample), 1 French-rap list, 1 invented list. Live page and live iTunes; `/api/recommend`
answered with the **study-phase** list (cooc vs als, built locally from the same artefacts) because the live app runs
the A/A phase and has never shown an ALS card.

## Measured

| # | Finding | Evidence | Why it matters for the study |
|---|---|---|---|
| 1 | Cold start of the free Render service: **42.6 s** to first response | curl on `/api/status`, 2026-10-27 | First impression for every recruited user after idle; drop-off before consent is invisible in the log |
| 2 | In the study phase every list shows **9 specific reasons** ("Often played with *X*") and **9 vague ones** ("Matches the overall feel of your list") | `picks-study/*.json` | The reason text is a treatment that differs by team; a cooc win may be an explanation win (`preregistration.md:97`) |
| 3 | Artist-fallback lists repeat **one identical line on 18 cards** ("People who play pixies also play this") | `picks-study/lb-session-2.json` | Reason line carries no information; users learn to ignore all reason lines |
| 4 | Cards with no iTunes match show **lowercase title, blank artwork, disabled play** | screenshots, 360 px and desktop (deleted; `shots.py`) | A card that looks broken gets fewer plays/saves regardless of the model |
| 5 | Many cards without preview on these 5 lists (52–63% of model cards) | browser count; **confirmed real** on 2026-10-28 by a paced rerun (no throttling): the lists are niche-heavy (SoundCloud/phonk artists absent from Apple Music FR). Over 10 random lists the rate is 14% cooc / 12% ALS | Rate depends on taste, not on the team; report prints playable share per source |
| 6 | On a 360 px phone only **~2.5 cards fit above the fold**; the Apple Music badge takes a full row per card | 360 px screenshots of the picks screen (deleted; `shots.py`) | Steep position decay: slots 0–2 are seen, the rest depend on scrolling |
| 7 | The layout is already a single-column list on every width (the 3-column grid is the button row) | `app.css:209` (old layout) | Grid-vs-list ADR is mostly settled: keep the list, reduce card height |
| 8 | Check screen: only 4 of 14 seeds recognised for a real LB session; the sticky Get picks / Back bar overlaps the list in full-page captures | 360 px screenshot of the check screen (deleted; `shots.py`) | Low recognition → fewer model slots per user; verify the overlap on a real phone |

## Step 1 outcome (2026-10-28)

- [x] No-preview rate remeasured, paced: cooc 14%, ALS 12% (10 lists, 200 lookups). An earlier note here called the
  52–63% "contaminated by throttling"; that was wrong, the 5 baseline lists are simply niche.
- [-] Think-aloud: skipped by decision of the owner. Replaced by measurement; see `adr-0001-pick-card-layout.md`.
- Ranked problems: (1) reason line differs by team, (2) cards too tall, badge always wraps, (3) unmatched cards look
  broken, (4) fallback line repeated on 18 cards, (5) cold start 42.6 s (not fixable in-page).
