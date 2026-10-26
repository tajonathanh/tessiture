# Results

| model | n_sessions | n_skipped | n_fallback | r_precision | ndcg@10 | recall@50 | novelty | long_tail_share | coverage | r_precision_mainstream | ndcg@10_mainstream | recall@50_mainstream | r_precision_niche | ndcg@10_niche | recall@50_niche |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| popular | 5000 | 0 | 1749 | 0.0003 | 0.0003 | 0.0026 | 8.9079 | 0.0000 | 0.0038 | 0.0008 | 0.0010 | 0.0077 | 0.0000 | 0.0000 | 0.0000 |
| cooc | 5000 | 0 | 1749 | 0.0260 | 0.0361 | 0.0606 | 11.1544 | 0.4044 | 0.9268 | 0.0473 | 0.0657 | 0.1225 | 0.0002 | 0.0003 | 0.0003 |
| als | 5000 | 0 | 1749 | 0.0156 | 0.0232 | 0.0561 | 10.8989 | 0.3403 | 0.7668 | 0.0361 | 0.0523 | 0.1268 | 0.0000 | 0.0000 | 0.0002 |
| item2vec | 5000 | 0 | 1749 | 0.0159 | 0.0223 | 0.0401 | 12.3714 | 0.6165 | 0.8875 | 0.0276 | 0.0390 | 0.0776 | 0.0002 | 0.0003 | 0.0003 |

Reference only (different data): RecSys 2018 best R-precision 0.224, NDCG 0.395.

## Data manifest

```json
{
  "dumps": [
    "listenbrainz-listens-dump-2744-20261026-000003-incremental.tar.zst"
  ],
  "parse": {
    "listens": 7561198,
    "skipped_no_track": 2771,
    "skipped_malformed": 0
  },
  "dropped_future_listens": 0,
  "listens": 7482574,
  "users": 24718,
  "sessions": {
    "all": 247597,
    "train": 182699,
    "val": 564,
    "test": 37866
  },
  "train_tracks": 136748,
  "split_days": 7,
  "rules": {
    "gap_minutes": 30,
    "session_len": [
      5,
      100
    ],
    "min_track_sessions": 5
  },
  "evaluated_split": "test",
  "sample": 5000,
  "als": {
    "factors": 256,
    "alpha": 100.0
  }
}
```
