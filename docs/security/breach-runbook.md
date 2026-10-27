---
type: runbook
created: 2026-10-27
tags: [project, music, security, rgpd]
---

# Breach runbook

GDPR art. 33: a personal-data breach that is likely to put people at risk must be notified to the CNIL
**within 72 hours of becoming aware of it**. Art. 34: tell the people themselves if the risk is high. Every breach,
notified or not, is written down (art. 33(5)).

## Signs

- A login alert, an unknown session or a changed setting on GitHub, Render or Neon.
- DATABASE_URL, a Neon password or a GitHub token in a commit, a screenshot or a chat (CI's gitleaks job fails).
- Odd data: a burst of new users, a report WARNING about one-sided users, a size jump in `app-report`.

## First hour: contain

1. **Rotate the database credential** in the Neon console (reset the app role's password), then update
   DATABASE_URL in Render. The old one stops working at once.
2. If the app itself may be compromised: suspend the Render service (dashboard → Suspend). The study stops; nothing
   else is lost.
3. Revoke any GitHub token that might be exposed; check the repos' recent commits and Actions runs.
4. Note the time you became aware. The 72 hours start there.

## Same day: assess

- What data, how many users (`SELECT count(*) FROM users`), since when (Neon's history and logs, Render events).
- Are people at risk? The data is pseudonymous (random id, songs, taps, no names, no IPs); risk is usually low,
  but a leak of the whole table is still a breach.
- Write the record: facts, effects, actions (`docs/security/breaches/YYYY-MM-DD.md`, private).

## Within 72 hours: notify

- If any risk to people: notify the CNIL (notifications.cnil.fr, "Notifier une violation de données
  personnelles"). Partial information is allowed, completed later.
- Tell the CPE Lyon DPO.
- If the risk is high: a notice on the app's front page. There are no e-mail addresses to write to.

## After

- Root cause, fix with a test, entry in `threat-model.md`. Consider whether the study's data is still valid.
