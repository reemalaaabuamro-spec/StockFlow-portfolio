# Index on orders (organization_id, created_at, id): before and after, one user

Migration 0011. Six runs on the same day against stockflow_bench, in this order: before, after,
after, before, before, after (the migration was downgraded or upgraded between runs). Each run:
`python -m scripts.bench_single`, 3 passes of 50 requests per case after 5 warm-ups. Ms: p50 / p95.

| Run | Side | Conditions |
|---|---|---|
| 1 | before | 2026-12-20 12:06. Before the run: CPU 30 % busy, 1.7 GB RAM free |
| 2 | after | 2026-12-20 12:07. Before the run: CPU 26 % busy, 1.7 GB RAM free |
| 3 | after | 2026-12-20 12:08. Before the run: CPU 24 % busy, 1.8 GB RAM free |
| 4 | before | 2026-12-20 12:12. Before the run: CPU 24 % busy, 1.8 GB RAM free |
| 5 | before | 2026-12-20 12:14. Before the run: CPU 33 % busy, 1.9 GB RAM free |
| 6 | after | 2026-12-20 12:15. Before the run: CPU 23 % busy, 1.7 GB RAM free |

| Case | Side | p95 range over 9 passes | runs (pass 1; pass 2; pass 3) |
|---|---|---|---|
| small, first page | before | 11–21 | run 1: 10 / 11; 15 / 17; 14 / 18 · run 4: 10 / 13; 16 / 20; 19 / 21 · run 5: 10 / 11; 11 / 14; 10 / 14 |
| small, first page | after | 7–16 | run 2: 6 / 7; 11 / 14; 11 / 13 · run 3: 6 / 10; 11 / 13; 13 / 16 · run 6: 8 / 12; 9 / 12; 6 / 8 |
| giant, first page | before | 219–350 | run 1: 217 / 234; 263 / 342; 237 / 265 · run 4: 240 / 267; 235 / 265; 234 / 251 · run 5: 227 / 279; 201 / 219; 248 / 350 |
| giant, first page | after | 8–14 | run 2: 6 / 9; 12 / 14; 11 / 14 · run 3: 6 / 10; 11 / 14; 11 / 13 · run 6: 6 / 8; 7 / 10; 7 / 10 |
| giant, offset 400000 | before | 404–824 | run 1: 332 / 404; 721 / 803; 709 / 812 · run 4: 725 / 824; 708 / 778; 716 / 796 · run 5: 412 / 522; 361 / 638; 392 / 450 |
| giant, offset 400000 | after | 122–229 | run 2: 165 / 209; 169 / 213; 171 / 217 · run 3: 166 / 209; 175 / 223; 178 / 229 · run 6: 91 / 122; 94 / 128; 101 / 209 |
| giant, payment_conflict | before | 130–216 | run 1: 144 / 183; 142 / 166; 141 / 170 · run 4: 139 / 180; 138 / 171; 138 / 172 · run 5: 111 / 139; 144 / 216; 111 / 130 |
| giant, payment_conflict | after | 156–218 | run 2: 140 / 185; 142 / 172; 140 / 171 · run 3: 141 / 181; 142 / 170; 141 / 170 · run 6: 124 / 156; 133 / 178; 144 / 218 |

Index size on the benchmark data: 40.7 MB.
Not measured here: load with several users, and the cost of the index on writes.

## Plans before (run 1)

### small, first page

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=6193.86..6193.99 rows=50 width=34) (actual time=9.666..9.681 rows=50 loops=1)
  Buffers: shared hit=2345
  ->  Sort  (cost=6193.86..6200.80 rows=2777 width=34) (actual time=9.664..9.671 rows=50 loops=1)
        Sort Key: created_at DESC, id DESC
        Sort Method: top-N heapsort  Memory: 32kB
        Buffers: shared hit=2345
        ->  Bitmap Heap Scan on orders  (cost=57.95..6101.61 rows=2777 width=34) (actual time=1.814..6.933 rows=2700 loops=1)
              Recheck Cond: (organization_id = 7)
              Heap Blocks: exact=2335
              Buffers: shared hit=2345
              ->  Bitmap Index Scan on uq_orders_org_id  (cost=0.00..57.25 rows=2777 width=0) (actual time=0.998..0.998 rows=2700 loops=1)
                    Index Cond: (organization_id = 7)
                    Buffers: shared hit=10
Planning Time: 0.198 ms
Execution Time: 9.851 ms
```

### giant, first page

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=22529.52..22535.35 rows=50 width=34) (actual time=226.131..243.607 rows=50 loops=1)
  Buffers: shared hit=9533
  ->  Gather Merge  (cost=22529.52..70678.18 rows=412674 width=34) (actual time=226.130..243.602 rows=50 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=9533
        ->  Sort  (cost=21529.49..22045.33 rows=206337 width=34) (actual time=187.748..187.751 rows=34 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: top-N heapsort  Memory: 32kB
              Buffers: shared hit=9533
              Worker 0:  Sort Method: top-N heapsort  Memory: 32kB
              Worker 1:  Sort Method: top-N heapsort  Memory: 32kB
              ->  Parallel Seq Scan on orders  (cost=0.00..14675.12 rows=206337 width=34) (actual time=0.015..87.229 rows=166667 loops=3)
                    Filter: (organization_id = 1)
                    Rows Removed by Filter: 167933
                    Buffers: shared hit=9447
Planning Time: 0.123 ms
Execution Time: 243.645 ms
```

### giant, offset 400000

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=83376.92..83377.05 rows=50 width=34) (actual time=859.394..859.411 rows=50 loops=1)
  Buffers: shared hit=9447, temp read=2567 written=3073
  ->  Sort  (cost=82376.92..83614.94 rows=495208 width=34) (actual time=694.102..832.646 rows=400050 loops=1)
        Sort Key: created_at DESC, id DESC
        Sort Method: external merge  Disk: 24496kB
        Buffers: shared hit=9447, temp read=2567 written=3073
        ->  Seq Scan on orders  (cost=0.00..21994.50 rows=495208 width=34) (actual time=0.012..274.684 rows=500000 loops=1)
              Filter: (organization_id = 1)
              Rows Removed by Filter: 503800
              Buffers: shared hit=9447
Planning Time: 0.154 ms
Execution Time: 874.707 ms
```

### giant, payment_conflict

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER AND orders.status = %(status_1)s::VARCHAR ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=16722.62..16728.45 rows=50 width=34) (actual time=120.918..148.562 rows=50 loops=1)
  Buffers: shared hit=9533
  ->  Gather Merge  (cost=16722.62..16737.09 rows=124 width=34) (actual time=120.917..148.557 rows=50 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=9533
        ->  Sort  (cost=15722.60..15722.75 rows=62 width=34) (actual time=71.581..71.583 rows=32 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: quicksort  Memory: 27kB
              Buffers: shared hit=9533
              Worker 0:  Sort Method: quicksort  Memory: 29kB
              Worker 1:  Sort Method: quicksort  Memory: 28kB
              ->  Parallel Seq Scan on orders  (cost=0.00..15720.75 rows=62 width=34) (actual time=71.354..71.450 rows=47 loops=3)
                    Filter: ((organization_id = 1) AND ((status)::text = 'payment_conflict'::text))
                    Rows Removed by Filter: 334553
                    Buffers: shared hit=9447
Planning Time: 0.114 ms
Execution Time: 148.593 ms
```

## Plans after (run 2)

### small, first page

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=0.42..170.32 rows=50 width=34) (actual time=0.019..0.065 rows=50 loops=1)
  Buffers: shared hit=49
  ->  Index Scan Backward using ix_orders_org_created_id on orders  (cost=0.42..9436.67 rows=2777 width=34) (actual time=0.018..0.061 rows=50 loops=1)
        Index Cond: (organization_id = 7)
        Buffers: shared hit=49
Planning Time: 0.090 ms
Execution Time: 0.080 ms
```

### giant, first page

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=0.42..5.98 rows=50 width=34) (actual time=0.017..0.042 rows=50 loops=1)
  Buffers: shared hit=7
  ->  Index Scan Backward using ix_orders_org_created_id on orders  (cost=0.42..55044.39 rows=495208 width=34) (actual time=0.016..0.035 rows=50 loops=1)
        Index Cond: (organization_id = 1)
        Buffers: shared hit=7
Planning Time: 0.110 ms
Execution Time: 0.061 ms
```

### giant, offset 400000

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=44461.71..44467.27 rows=50 width=34) (actual time=198.300..198.358 rows=50 loops=1)
  Buffers: shared hit=11506
  ->  Index Scan Backward using ix_orders_org_created_id on orders  (cost=0.42..55044.39 rows=495208 width=34) (actual time=0.016..175.059 rows=400050 loops=1)
        Index Cond: (organization_id = 1)
        Buffers: shared hit=11506
Planning Time: 0.111 ms
Execution Time: 198.412 ms
```

### giant, payment_conflict

```sql
SELECT orders.id, orders.status, orders.total_amount, orders.item_count, orders.created_by, orders.created_at 
FROM orders 
WHERE orders.organization_id = %(organization_id_1)s::INTEGER AND orders.status = %(status_1)s::VARCHAR ORDER BY orders.created_at DESC, orders.id DESC 
 LIMIT %(param_1)s::INTEGER OFFSET %(param_2)s::INTEGER
```

```
Limit  (cost=16722.62..16728.45 rows=50 width=34) (actual time=108.096..134.714 rows=50 loops=1)
  Buffers: shared hit=9533
  ->  Gather Merge  (cost=16722.62..16737.09 rows=124 width=34) (actual time=108.095..134.706 rows=50 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=9533
        ->  Sort  (cost=15722.60..15722.75 rows=62 width=34) (actual time=66.522..66.525 rows=35 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: quicksort  Memory: 28kB
              Buffers: shared hit=9533
              Worker 0:  Sort Method: quicksort  Memory: 28kB
              Worker 1:  Sort Method: quicksort  Memory: 28kB
              ->  Parallel Seq Scan on orders  (cost=0.00..15720.75 rows=62 width=34) (actual time=66.299..66.402 rows=47 loops=3)
                    Filter: ((organization_id = 1) AND ((status)::text = 'payment_conflict'::text))
                    Rows Removed by Filter: 334553
                    Buffers: shared hit=9447
Planning Time: 0.151 ms
Execution Time: 134.758 ms
```
