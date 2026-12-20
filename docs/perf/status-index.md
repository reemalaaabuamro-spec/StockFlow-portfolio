# Index for the status filter: none, composite, partial

2026-12-20 13:00. Before the first run: CPU 25 % busy, 1.4 GB RAM free. A fresh database copy per run.
composite: (organization_id, status, created_at, id). partial: the same, only for
status IN ('payment_conflict', 'payment_review', 'shipping_review'). All runs also have the list index (organization_id, created_at, id).
Reads: giant company, 50 requests after 10 warm-up. Writes: 2,000 new orders, 3 status changes each,
one transaction per change, synchronous_commit off. WAL is server-wide, so other activity would add to it.

## Reads, ms

| run | index | status filter | p50 | p95 |
|---|---|---|---|---|
| 1 | none | payment_conflict | 124.1 | 158.1 |
| 1 | none | paid | 9.6 | 10.4 |
| 2 | composite | payment_conflict | 7.0 | 8.0 |
| 2 | composite | paid | 7.3 | 8.7 |
| 3 | partial | payment_conflict | 6.2 | 7.3 |
| 3 | partial | paid | 7.4 | 9.3 |
| 4 | partial | payment_conflict | 7.0 | 7.7 |
| 4 | partial | paid | 7.1 | 8.2 |
| 5 | composite | payment_conflict | 7.1 | 8.1 |
| 5 | composite | paid | 7.1 | 8.2 |
| 6 | none | payment_conflict | 123.7 | 148.5 |
| 6 | none | paid | 11.6 | 13.7 |

## Status changes

| run | index | µs per update | HOT updates | WAL bytes per update | scans of the index by the reads |
|---|---|---|---|---|---|
| 1 | none | 206 | 95% | 183 | - |
| 2 | composite | 239 | 0% | 502 | 120 |
| 3 | partial | 213 | 0% | 362 | 60 |
| 4 | partial | 241 | 0% | 373 | 60 |
| 5 | composite | 265 | 0% | 465 | 120 |
| 6 | none | 205 | 95% | 171 | - |

Index size: composite 50.3 MB, partial 0.1 MB.

## Plan for payment_conflict: none

```
Limit  (cost=16727.11..16733.06 rows=51 width=34) (actual time=76.301..106.082 rows=51 loops=1)
  Buffers: shared hit=6942 read=2596
  ->  Gather Merge  (cost=16727.11..16738.31 rows=96 width=34) (actual time=76.300..106.077 rows=51 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=6942 read=2596
        ->  Sort  (cost=15727.09..15727.21 rows=48 width=34) (actual time=46.360..46.362 rows=28 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: quicksort  Memory: 30kB
              Buffers: shared hit=6942 read=2596
              Worker 0:  Sort Method: quicksort  Memory: 26kB
              Worker 1:  Sort Method: quicksort  Memory: 27kB
              ->  Parallel Seq Scan on orders  (cost=0.00..15725.75 rows=48 width=34) (actual time=0.966..46.188 rows=46 loops=3)
                    Filter: ((organization_id = 1) AND ((status)::text = 'payment_conflict'::text))
                    Rows Removed by Filter: 334554
                    Buffers: shared hit=6856 read=2596
Planning:
  Buffers: shared hit=103
Planning Time: 2.910 ms
Execution Time: 106.120 ms
```

## Plan for payment_conflict: composite

```
Limit  (cost=0.42..200.01 rows=51 width=34) (actual time=0.039..0.278 rows=51 loops=1)
  Buffers: shared hit=56
  ->  Index Scan Backward using ix_bench_status on orders  (cost=0.42..454.39 rows=116 width=34) (actual time=0.038..0.271 rows=51 loops=1)
        Index Cond: ((organization_id = 1) AND ((status)::text = 'payment_conflict'::text))
        Buffers: shared hit=56
Planning:
  Buffers: shared hit=134
Planning Time: 4.507 ms
Execution Time: 0.297 ms
```

## Plan for payment_conflict: partial

```
Limit  (cost=0.28..201.69 rows=51 width=34) (actual time=0.032..0.173 rows=51 loops=1)
  Buffers: shared hit=53
  ->  Index Scan Backward using ix_bench_status on orders  (cost=0.28..462.34 rows=117 width=34) (actual time=0.031..0.169 rows=51 loops=1)
        Index Cond: ((organization_id = 1) AND ((status)::text = 'payment_conflict'::text))
        Buffers: shared hit=53
Planning:
  Buffers: shared hit=136
Planning Time: 3.345 ms
Execution Time: 0.189 ms
```

## The data was regenerated before this measurement

Until commit "Spread order statuses over time", `scripts/bench_seed.py` sorted the orders by status:
each status sat in its own period and every payment_conflict was among the newest orders. The other
files in this folder were measured on that data. Their seek and offset timings do not depend on the
status, but anything filtered by status does, and none of them were measured again.
