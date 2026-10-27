---
type: script
created: 2026-10-27
tags: [project, music, recommender-systems, usability, think-aloud]
---

# Think-aloud script (one page)

Phase 0, before launch. 3 to 5 friends, about 15 minutes each, on their own phone or laptop. I watch and take notes, I do not help unless they are stuck for more than a minute.

**Setup.** Join with `https://<app-url>/?ref=thinkaloud`. This tags the user as a think-aloud user: they are excluded from the study and **all their data is deleted afterwards** (tell them so). Have a playlist export or a few favourite songs ready.

**Say at the start.** "I'm testing the app, not you. Please say out loud what you're thinking, what you expect, what confuses you, even if it seems small." In French: "Dis tout haut ce que tu penses, ce que tu attends, ce qui te perturbe."

When they go quiet: "Say what you're thinking." / "Qu'est-ce que tu te dis là ?"

## Tasks

| # | Task (read aloud) | Prompt in French | Done when |
|---|---|---|---|
| 1 | Import a playlist (or type a few favourite songs). | "Importe une playlist." | They see a list of recommendations |
| 2 | Pick one recommendation and tell me why the app suggested it. | "Pourquoi cette chanson t'est proposée ?" | They read and explain the reason line |
| 3 | Listen to a preview of two songs. | "Écoute un extrait." | A preview plays; note if one has none |
| 4 | Save the songs you like. | "Garde celles qui te plaisent." | At least one save, un-save works |
| 5 | Find your saved songs again. | "Retrouve tes titres gardés." | They reach the Saved view |

## Notes

| # | Time | What they said / did | Stuck? (Y/N) | Severity (1-3) | Fix idea |
|---|---|---|---|---|---|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |
| 4 | | | | | |
| 5 | | | | | |
| Other | | | | | |

**Close.** "What was the most confusing moment? What would you change first?" ("Le moment le plus confus ? Que changerais-tu en premier ?")

After the session: copy the notes into `docs/think-aloud-notes.md`, then delete the user's data (`?ref=thinkaloud` users) from the database.
