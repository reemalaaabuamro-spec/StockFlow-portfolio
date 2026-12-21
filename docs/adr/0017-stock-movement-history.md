# ADR 0017: stock movement history, two indexes, a custom plan for one query

Date: 2026-12-21. Status: accepted. (The first version of this ADR turned prepared statements off for the whole API.
Measuring that on the other endpoints showed a cost, so it was replaced by a setting for this one query. See below.)

## Context

`stock_movements` already records every change of a quantity (receipt, order, release), but nothing read it.
`GET /stock-movements` answers "why did this quantity change?" for one product or one warehouse. The table had no
index besides its primary key. Measured by [scripts/bench_movements.py](../../scripts/bench_movements.py)
([report](../perf/stock-movements.md)) on its own data: 1 giant company (20,000 products, 5 warehouses, 240,000
movements), 5 medium (60,000 each), 94 small (3,000 each), about 820,000 movements, ids interleaved between companies.

## Decision

- **One filter, exactly one** of `product_id` or `warehouse_id` (both or none: 422). Newest first, cursor on `id`
  (same shape as the order list: `{"items": [...], "next_cursor": ...}`); the cursor also carries the filter, so a
  cursor made for one product cannot be used for another. All roles may read. The company is checked first: another
  company's product or warehouse is 404, never an empty list. Movements of a deleted product stay readable.
- **Two indexes** (migration 0016, built `CONCURRENTLY`): `stock_movements (organization_id, stock_id, id DESC)` and
  `stock (organization_id, product_id)`.
- **`SET LOCAL plan_cache_mode = force_custom_plan`** at the start of that query's transaction (and nowhere else).

## Measurements (database only, laptop, p50 in ms)

| | no index | both indexes | both indexes + custom plan |
|---|---|---|---|
| giant, product, first page | 45 | 1.0-1.5 | 0.7-1.0 |
| small, product, first page | 25-35 | 0.4-0.7 | 0.6-1.4 |
| giant, warehouse, first page | 2-3 | **62-74** | 1.9-2.6 |
| medium, warehouse, first page | 1.3-2.3 | **40-55** | 1.3-2.5 |
| small, warehouse, first page | 25-27 | 4.4-4.9 | 4.4-4.7 |

- Without an index the product query reads the whole table, so its cost follows the movements of **all** companies:
  a small company with 6 rows to show waits 25-35 ms because of its neighbours. With the indexes it follows its own
  history. Neither index alone is enough (`stock_movements` index alone: 4.5 ms for the giant company; `stock`
  index alone changed nothing; `(organization_id, id DESC)` on movements did nothing the primary key was not doing).
- **The trap:** with the indexes, the warehouse query of the giant company got 25-30x slower (2 ms to 62-74 ms). After
  5 runs psycopg prepares a statement and PostgreSQL may switch to one *generic* plan that ignores the values. For a
  warehouse with 8,000 stock rows that plan collects every movement of the warehouse (48,000) and sorts them (see the
  plans in the report). With the values known, the plan walks the ids newest first and stops after 51 rows.
- Writes: one order adds 3 movement rows. A committed order cost 5.3-6.1 ms without the indexes and 5.7-8.1 ms with
  them; single runs of 8-10 ms also happened. The commit dominates and runs differ by more than the indexes do; a bare
  row without a commit cost 220-250 µs without and 220-300 µs with. Indexes: 25.9 MB + 2.9 MB for 820,000 movements.
  Not measured through HTTP.

## Alternatives

- **Turn prepared statements off for the whole API** (`prepare_threshold=None`). This was the first decision, and it
  fixes the plan (warehouse 2 ms). Then [scripts/bench_prepare.py](../../scripts/bench_prepare.py)
  ([report](../perf/prepared-statements.md)) measured the other endpoints through HTTP on the benchmark database
  (6 runs alternating, 3 passes each): `GET /orders` first page, giant company, was unchanged (p50 7.9 ms off, 7.7 ms
  on); the small company too (7.7 and 8.2). **`POST /orders` got slower: p50 23.6 ms off against 21.7 ms on, the median
  of 9 passes each, about 9 %**, the ranges only touching (22.3-25.2 against 20.6-22.9). Every statement of an order is
  planned each time. A cost on the busiest write to protect one rare read is the wrong trade, so it was not kept.
- **A `warehouse_id` column on movements with an index `(organization_id, warehouse_id, id DESC)`:** fast without any
  setting, but it duplicates data and needs a backfill. Ready to adopt if the setting ever proves not enough.
- **Keeping the generic plan and living with 60-130 ms for a big warehouse:** it is an occasional screen, but the cause
  is known and the fix costs one statement.

## Consequences

- The history endpoint sends one extra, tiny statement. Tests check that it comes before the read
  (`test_the_history_is_planned_for_its_values_before_it_is_read`) and that the indexes exist and are valid.
- A warehouse with a very long history is still the weakest case (about 2 ms for the first page here, and a deep page
  walks as far as it has to); a company with far more movements than these should be measured again.

## Revisit when

A company's history makes a first page slow, or "one product in one warehouse" is needed (both filters), or the
`warehouse_id` column becomes the simpler choice.
