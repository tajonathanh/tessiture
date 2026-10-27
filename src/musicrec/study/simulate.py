"""`musicrec simulate-study`: power of the pre-registered test (spec §8.2).

Synthetic users get a personal ALS win probability; their lists are written in the exact export schema, and
the real report code (decisive_lists, cluster_bootstrap, verdict) decides each simulation."""

from datetime import datetime, timedelta

import numpy as np
import polars as pl

from musicrec.study.report import SCHEMA, cluster_bootstrap, decisive_lists, verdict

TEAMS = ("cooc", "als")
T0 = datetime(2026, 11, 2, 9, 0)
N_BOOT = 1000


def simulate_tables(n_users: int, lists_per_user: int, win_rate: float, user_sd: float = 0.1,
                    decisive_share: float = 0.6, seed: int = 0,
                    uneven: bool = False) -> dict[str, pl.DataFrame]:
    rng = np.random.default_rng(seed)
    p_user = np.clip(rng.normal(win_rate, user_sd, n_users), 0, 1)
    # uneven: 1 + Poisson(lists_per_user - 1) lists per user, so the mean stays lists_per_user
    n_lists = (1 + rng.poisson(max(lists_per_user - 1, 0), n_users)) if uneven else np.full(n_users, lists_per_user)
    users, lists, slots, events = [], [], [], []
    eid = 0
    for u in range(n_users):
        uid = f"u{u:04d}"
        users.append({"user_id": uid, "created_at": T0, "consent_at": T0, "consent_version": "v1",
                      "cohort": "public", "last_active_at": T0})
        for k in range(int(n_lists[u])):
            lid = f"{uid}-L{k:03d}"
            at = T0 + timedelta(hours=k)  # at most 24 lists a day -> never a bot
            lists.append({"list_id": lid, "user_id": uid, "created_at": at, "phase": "study", "path": "model",
                          "n_seeds_in": 5, "n_seeds_matched": 4, "seeds": "[]", "storefront": "fr"})
            rand_pos = set(rng.choice(20, 2, replace=False).tolist())
            teams, n = {}, 0
            for pos in range(20):
                if pos in rand_pos:
                    team, source = None, "random"
                else:
                    team = "AB"[n % 2]
                    source, n = TEAMS["AB".index(team)], n + 1
                teams[pos] = team
                slots.append({"list_id": lid, "position": pos, "track_key": f"t{pos}", "source": source,
                              "team": team, "team_first": None if team is None else n % 4 == 1, "reason": None})
            if rng.random() < decisive_share:
                hi, lo = (2, 1) if rng.random() < 0.5 else (1, 0)
                saves = {"B": hi, "A": lo} if rng.random() < p_user[u] else {"A": hi, "B": lo}
            else:
                saves = dict.fromkeys("AB", int(rng.integers(0, 2)))
            todo = dict(saves)
            for pos in range(20):
                imp = at + timedelta(seconds=pos)
                events.append(_event(eid := eid + 1, lid, uid, pos, "impression", imp))
                if todo.get(teams[pos], 0) > 0:
                    todo[teams[pos]] -= 1
                    events.append(_event(eid := eid + 1, lid, uid, pos, "save",
                                         imp + timedelta(seconds=int(rng.integers(15, 60)))))
    rows = {"users": users, "lists": lists, "slots": slots, "events": events, "survey": []}
    return {name: pl.DataFrame(rows[name], schema=SCHEMA[name]) for name in SCHEMA}


def _event(eid, lid, uid, pos, typ, ts):
    return {"event_id": f"e{eid}", "list_id": lid, "position": pos, "user_id": uid, "type": typ, "value": None,
            "client_ts": ts.isoformat() + "Z", "server_ts": ts}


def power(n_users: int, lists_per_user: int, win_rate: float, sims: int = 200, seed: int = 0,
          user_sd: float = 0.1, uneven: bool = False) -> float:
    wins = 0
    for i in range(sims):
        s = int(np.random.SeedSequence([seed, i]).generate_state(1)[0])
        d = decisive_lists(simulate_tables(n_users, lists_per_user, win_rate, user_sd=user_sd, seed=s,
                                                 uneven=uneven), "study", bots=set())
        _, lo, hi = cluster_bootstrap(d, N_BOOT, s)
        wins += verdict(lo, hi, d.height, TEAMS) == "als wins"
    return wins / sims
