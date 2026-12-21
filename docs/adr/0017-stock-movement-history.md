# ADR 0017: stock movement history, two indexes, no prepared statements

Date: 2026-12-21. Status: accepted.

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
- **No server-side prepared statements** (`prepare_threshold=None` in `app/db.py`).

## Measurements (database only, laptop, p50, giant company)

| | no index | both indexes, prepared statements on | both indexes, off |
|---|---|---|---|
| product, first page | 45-80 ms | 0.5-1.4 ms | 1.5 ms |
| warehouse, first page | 3 ms | 80-120 ms | 5 ms |
| small company, product | 30-37 ms | 0.4-1.9 ms | 1.4 ms |
| small company, warehouse | 32-38 ms | 5-9 ms | 11 ms |

- Without an index the product query reads the whole table: its cost follows the movements of **all** companies,
  so a small company pays for its neighbours (30 ms for 6 rows). With the indexes it follows its own history.
- Neither index alone is enough: `stock_movements (org, stock_id, id DESC)` alone gave 7-10 ms, `stock (org, product_id)`
  alone changed nothing, `(org, id DESC)` on movements did nothing the primary key was not already doing.
- **The surprise:** with the indexes and psycopg's default, the warehouse query got 20-30x slower than without them.
  After 5 runs psycopg prepares a statement and PostgreSQL may switch to one *generic* plan that ignores the values.
  For a warehouse with 8,000 stock rows that plan collects every movement of the warehouse (48,000) and sorts them
  (70-160 ms, see the plans in the report). The same query with its values known walks the ids newest first and
  stops after 51 rows. Turning prepared statements off gives the good plan every time: warehouse 5 ms.
- Writes: one order adds 3 movement rows. A committed order cost 7.0-8.0 ms without and 7.1-8.3 ms with the indexes
  (the commit dominates, runs differ by more than the indexes do); a bare row without a commit cost 300-350 µs in
  both. Indexes: 25.9 MB + 2.9 MB for 820,000 movements. Not measured through HTTP.

## Consequences

- `prepare_threshold=None` applies to every query of the API. Cost: each statement is planned each time (planning
  took 0.2-0.5 ms in the plans above). Benefit: no query can fall into a bad generic plan, and PgBouncer in
  transaction mode would work. Not measured on the other endpoints.
- A warehouse with a huge history is the weakest case: 5 ms for the first page with the right plan, and only because the plan is the right one. Test `test_the_indexes_exist_and_prepared_statements_are_off` guards both settings.
- Alternatives not taken: a `warehouse_id` column on movements with an index `(organization_id, warehouse_id, id DESC)`
  (fast, but duplicates data and needs a backfill); keeping prepared statements and rewriting the warehouse query.

## Revisit when

A company's history makes a first page slow, or the "both filters" question appears (one product in one warehouse),
or other endpoints show the cost of planning each statement.
