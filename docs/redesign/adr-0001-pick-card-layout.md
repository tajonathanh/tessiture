---
type: adr
created: 2026-10-28
tags: [project, music, recommender-systems, redesign, adr]
---

# ADR 0001: pick card as a measuring tool

**Status:** accepted 2026-10-28, before any A/A or study data. Branch `redesign-measuring-tool`.

## Context

The picks screen produces the study's data: team saves decide each list (preregistration). So the card is part of
the instrument, and anything on it that differs between teams, or that pushes clicks to some positions, biases
the verdict. Baseline (`step1-baseline.md`) found: the reason line differed by team (specific cooc line vs vague
ALS line); cards were ~205 px tall on a 360 px phone because the Apple Music badge always wrapped to its own row;
cards without an iTunes match looked broken (lowercase, blank cover, greyed play button). No think-aloud was run
(decision of the owner, 2026-10-28); the evidence below is measurement, not user observation.

## Decisions

1. **One reason template for both teams.** "Because you added *X*", *X* = the seed with the largest term in the
   picking model's own score (cooc: cosine; ALS: the score y_i·u is linear in the seeds, term = α·y_i·A⁻¹y_s, tested
   to sum to the full score). Explanation aim (Tintarev & Masthoff): **transparency** at the input level, i.e. which
   of *your* songs led here. Not persuasiveness: a more persuasive line for one team would be a second treatment.
   Fallback lists name, per track, the seed artist it came from ("More from *X*" for the seed artist's own tracks)
   instead of one artist repeated on 18 cards. Wildcard: "picked at random" (true and neutral; "helps the app learn"
   asked for a favour on exactly the slots used as the position baseline).
2. **List, not grid.** It already was a single column; grids change the scan pattern (middle-position bias, weaker
   rank effects: Kammerer & Gerjets; eye-tracking work on grids/carousels) and would make the interleaving
   positions non-comparable with any later list-based analysis. Keep the list, make each card shorter.
3. **Play on the cover.** The badge is 4.6:1, ≈173 px wide at its 34 px height; with three 44 px buttons the row
   needs ≈345 px and a 360 px phone gives ≈302 px inside the card. Moving play onto the cover (72×72 target, larger
   than before) leaves ♥, ✕ and the badge on one row. Badge size unchanged (Apple's artwork, not resized).
4. **Missing data looks intentional.** Note placeholder under the cover, title/artist shown in title case only if
   the catalogue text is all lowercase, play button removed (not greyed) when there is no preview, with the
   existing "No preview found" text. Titles clamp to 2 lines, artists to 1 (full text stays in the DOM).
5. **Seed names as the user typed them** in the reason line (mapped from the import response's keys).
6. **Watch position bias.** `app-report` gains a position chart over the random slots (random track at a random
   position, so the curve is the layout's effect alone) and `position_curve.csv`.

Unchanged: API, event types, slot logging, team-draft, random slots, report verdict and gates.

## Evidence

| Check | Result |
|---|---|
| Card height, 360 px phone, card with preview | ≈205 px → **152 px** median (max 174) |
| Cards fully visible above the fold, 360×740 | 2 → **3** (every list) |
| Slot balance, 300 real study lists | cooc 2700 / ALS 2700, χ² p = 1.00 |
| Can the reason line separate the teams? (leave-one-out within a list, 300 lists) | **83%** of informative cards (100% with the old lines). Each model leans on different seeds; the user cannot tell which group is which model |
| No-preview rate by team, paced iTunes (10 lists, 200 lookups, the app's own matching code run in Node) | cooc 14%, ALS 12% (90 each), no team gap; limit 25 finds nothing limit 5 misses |
| No-preview, niche taste (2 SoundCloud/phonk-heavy lists) | 60–80% both teams: songs absent from Apple Music FR |
| axe-core 4.10.2 (WCAG 2.0/2.1/2.2 A+AA + best practice), 360 px phone, real flow | **0 violations** on consent, import, check and picks, light and dark (CSP bypassed in the audit browser only: the app's `script-src 'self'` blocks injected scripts) |
| Lighthouse 12.2.1 mobile, local server (no Render cold start) | Performance 100, Accessibility 100, Best practices 100, SEO 91 (no meta description). FCP 0.9 s, LCP 1.6 s, CLS 0.001, TBT 0 ms |
| Covers after the fix | every resolved card with a preview shows its cover (3/3 light, 4/4 dark) |
| Tests | 284 passing (new: ALS attribution sums to the score, fallback attribution, unified reasons, position curve/chart) |
| Power grid (preregistered reference, seed 0) | reproduced exactly (40 users × 10 lists = 0.99) |

## Not done / open

- The first after-screenshots showed covers missing (a lazy image that is `display:none` never loads); fixed with
  opacity and re-verified (table above).
- No meta description (Lighthouse SEO 91): worth adding before public recruitment for link previews.
- Lighthouse ran on the page load, not on the picks screen itself (same HTML/CSS/JS); axe covered the picks screen.
- **Task 2 of the think-aloud (can a person say why a song was suggested?) has no evidence.** Only real users can
  answer it: ResQue *explanation/transparency* items (Task 11) and the first users' behaviour are the check.
- Cold start of the free Render service (42.6 s) is unchanged. A keep-alive ping needs an external pinger
  (GitHub Actions on a private repo would cost ≈4,300 min/month, over the free 2,000).
- Matcher false miss seen once ("siouxxie" vs iTunes "siouxxie sixxsta"); not changed.

## Addendum 2026-10-28: lofi look

Visual restyle to match the logo (dusk sky band, cream paper, plum ink, coral, green hills in the footer; a
night version in dark mode), self-hosted Varela Round + Nunito Sans (OFL, licences in `static/fonts/`). CSS only
plus a `brand-name` span; no rule depends on the card's source, so cards stay identical across teams. Checks:
every text pair ≥ 4.5:1 by the WCAG formula; axe 0 violations on all screens, light and dark; Lighthouse mobile
99 / 100 / 100 / 100 (FCP 1.1 s with the body font preloaded, CLS 0.015); no horizontal overflow at 320, 360
and 390 px in EN and FR (320 px overflowed by ~35 px before, on the old style too).
