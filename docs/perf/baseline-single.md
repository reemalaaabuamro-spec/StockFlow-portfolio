# baseline: one user

2026-12-19 19:22. Before the run: CPU 32 % busy, 1.9 GB RAM free.
3 passes of 50 requests per case after 5 warm-up requests (warm cache).
One uvicorn process; API and PostgreSQL on the same 2-core laptop. Times in ms: p50 / p95.

| Case | pass 1 | pass 2 | pass 3 | queries |
|---|---|---|---|---|
| small, first page | 11 / 13 | 13 / 15 | 11 / 12 | 2 |
| giant, first page | 252 / 296 | 255 / 292 | 261 / 281 | 2 |
| giant, offset 400000 | 567 / 686 | 563 / 646 | 560 / 605 | 2 |
| giant, payment_conflict | 149 / 188 | 149 / 184 | 144 / 199 | 2 |

## small, first page

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=6193.86..6193.99 rows=50 width=34) (actual time=6.399..6.407 rows=50 loops=1)
  Buffers: shared hit=2345
  ->  Sort  (cost=6193.86..6200.80 rows=2777 width=34) (actual time=6.397..6.400 rows=50 loops=1)
        Sort Key: created_at DESC, id DESC
        Sort Method: top-N heapsort  Memory: 32kB
        Buffers: shared hit=2345
        ->  Bitmap Heap Scan on orders  (cost=57.95..6101.61 rows=2777 width=34) (actual time=0.940..4.758 rows=2700 loops=1)
              Recheck Cond: (organization_id = 7)
              Heap Blocks: exact=2335
              Buffers: shared hit=2345
              ->  Bitmap Index Scan on uq_orders_org_id  (cost=0.00..57.25 rows=2777 width=0) (actual time=0.543..0.543 rows=2700 loops=1)
                    Index Cond: (organization_id = 7)
                    Buffers: shared hit=10
Planning Time: 0.133 ms
Execution Time: 6.507 ms
```

## giant, first page

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=22529.52..22535.35 rows=50 width=34) (actual time=286.900..307.004 rows=50 loops=1)
  Buffers: shared hit=9533
  ->  Gather Merge  (cost=22529.52..70678.18 rows=412674 width=34) (actual time=286.899..306.998 rows=50 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=9533
        ->  Sort  (cost=21529.49..22045.33 rows=206337 width=34) (actual time=207.054..207.056 rows=34 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: top-N heapsort  Memory: 32kB
              Buffers: shared hit=9533
              Worker 0:  Sort Method: top-N heapsort  Memory: 32kB
              Worker 1:  Sort Method: top-N heapsort  Memory: 32kB
              ->  Parallel Seq Scan on orders  (cost=0.00..14675.12 rows=206337 width=34) (actual time=0.011..91.670 rows=166667 loops=3)
                    Filter: (organization_id = 1)
                    Rows Removed by Filter: 167933
                    Buffers: shared hit=9447
Planning Time: 0.247 ms
Execution Time: 307.052 ms
```

## giant, offset 400000

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=83376.92..83377.05 rows=50 width=34) (actual time=687.204..687.221 rows=50 loops=1)
  Buffers: shared hit=9447, temp read=2567 written=3073
  ->  Sort  (cost=82376.92..83614.94 rows=495208 width=34) (actual time=560.668..666.364 rows=400050 loops=1)
        Sort Key: created_at DESC, id DESC
        Sort Method: external merge  Disk: 24496kB
        Buffers: shared hit=9447, temp read=2567 written=3073
        ->  Seq Scan on orders  (cost=0.00..21994.50 rows=495208 width=34) (actual time=0.014..229.105 rows=500000 loops=1)
              Filter: (organization_id = 1)
              Rows Removed by Filter: 503800
              Buffers: shared hit=9447
Planning Time: 0.120 ms
Execution Time: 702.195 ms
```

## giant, payment_conflict

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER AND orders.status = %(status_1)s::VARCHAR ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=16722.62..16728.45 rows=50 width=34) (actual time=103.382..113.963 rows=50 loops=1)
  Buffers: shared hit=9533
  ->  Gather Merge  (cost=16722.62..16737.09 rows=124 width=34) (actual time=103.380..113.957 rows=50 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=9533
        ->  Sort  (cost=15722.60..15722.75 rows=62 width=34) (actual time=69.280..69.282 rows=20 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: quicksort  Memory: 28kB
              Buffers: shared hit=9533
              Worker 0:  Sort Method: quicksort  Memory: 25kB
              Worker 1:  Sort Method: quicksort  Memory: 31kB
              ->  Parallel Seq Scan on orders  (cost=0.00..15720.75 rows=62 width=34) (actual time=69.128..69.151 rows=47 loops=3)
                    Filter: ((organization_id = 1) AND ((status)::text = 'payment_conflict'::text))
                    Rows Removed by Filter: 334553
                    Buffers: shared hit=9447
Planning Time: 0.157 ms
Execution Time: 113.999 ms
```
