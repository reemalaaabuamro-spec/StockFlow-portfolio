# Offset pages against cursor pages, one user

2026-12-20 12:41. Before the run: CPU 32 % busy, 0.9 GB RAM free. Same database, same index.
offset = commit 6f186d3. Runs in the order shown, 50 requests per case after 5 warm-up.
Both versions returned the same orders for every case. Times in ms.

| run | version | case | p50 | p95 |
|---|---|---|---|---|
| 1 | offset | small, first page | 6.9 | 8.1 |
| 1 | offset | giant, first page | 6.6 | 7.8 |
| 1 | offset | giant, after 400000 orders | 82.4 | 104.5 |
| 1 | offset | giant, payment_conflict | 137.7 | 172.6 |
| 2 | cursor | small, first page | 5.8 | 7.4 |
| 2 | cursor | giant, first page | 6.6 | 7.8 |
| 2 | cursor | giant, after 400000 orders | 6.9 | 8.6 |
| 2 | cursor | giant, payment_conflict | 125.2 | 152.5 |
| 3 | cursor | small, first page | 7.3 | 8.7 |
| 3 | cursor | giant, first page | 7.1 | 8.7 |
| 3 | cursor | giant, after 400000 orders | 7.7 | 9.8 |
| 3 | cursor | giant, payment_conflict | 172.5 | 355.6 |
| 4 | offset | small, first page | 10.6 | 15.6 |
| 4 | offset | giant, first page | 9.1 | 12.2 |
| 4 | offset | giant, after 400000 orders | 192.2 | 301.2 |
| 4 | offset | giant, payment_conflict | 182.4 | 320.6 |
| 5 | offset | small, first page | 8.5 | 10.9 |
| 5 | offset | giant, first page | 7.8 | 9.3 |
| 5 | offset | giant, after 400000 orders | 111.9 | 158.8 |
| 5 | offset | giant, payment_conflict | 140.0 | 196.3 |
| 6 | cursor | small, first page | 9.2 | 10.9 |
| 6 | cursor | giant, first page | 8.3 | 9.6 |
| 6 | cursor | giant, after 400000 orders | 9.0 | 11.1 |
| 6 | cursor | giant, payment_conflict | 150.9 | 206.2 |

## Plan of the far page with a cursor

```
Limit  (cost=0.42..21.34 rows=51 width=34) (actual time=0.034..0.055 rows=51 loops=1)
  Buffers: shared hit=5
  ->  Index Scan Backward using ix_orders_org_created_id on orders  (cost=0.42..40348.10 rows=98383 width=34) (actual time=0.032..0.050 rows=51 loops=1)
        Index Cond: ((organization_id = 1) AND (ROW(created_at, id) < ROW('2025-04-26 21:18:39.378362'::timestamp without time zone, 201981)))
        Buffers: shared hit=5
Planning Time: 0.153 ms
Execution Time: 0.082 ms
```
