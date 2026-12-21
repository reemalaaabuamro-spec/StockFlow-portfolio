# ADR 0015: product search without an index

Date: 2026-12-21. Status: accepted.

## Context

`GET /products?q=` has to find a product by part of its name or SKU, anywhere in the text. A plain B-tree
index cannot serve `%word%`. Candidates were measured by [scripts/bench_search.py](../../scripts/bench_search.py)
([report](../perf/product-search.md)). The data of `bench_seed` could not be used: all names are "Product 123",
so a search matches everything or nothing. The script builds its own realistic names with the same company
sizes (20,000 / 5 x 5,000 / 94 x 500 products).

## Measurements (database only, a laptop, so compare runs against each other)

| | giant (20,000) | medium (5,000) | small (500) |
|---|---|---|---|
| no index, worst case (nothing matches, or a rare part of a SKU), p50 | 18-23 ms | 5-6 ms | 1-2 ms |
| no index, a common word (stops after 51 rows), p50 | 1.4-4 ms | 1.4-4 ms | 1.5-2 ms |
| trigram index (`pg_trgm`), worst case, p50 | 0.5-1.6 ms | 0.3-1.1 ms | 0.5-1.0 ms |

- Trigram index: about 6 MB for 92,000 products. Bulk insert of 5,000 products: 190 ms with one index on
  `sku || ' ' || name`, 353 ms with two indexes, 156-183 ms with none. Single inserts and renames were not
  visibly different (about 5 ms and 9 ms, mostly the commit).
- The same setup differed by up to 2x at p95 between two runs, so a few milliseconds mean nothing.
- Without a special index, `ILIKE 'term%'` is no better than `%term%`: the plan used only the company's index and
  filtered the rows (about 20 ms when nothing matches). With indexes on `lower(name)` and `lower(sku)` using
  `text_pattern_ops`, the same prefix search took about 0.7 ms (`LIKE` on the lowered text).

## Decision

No index now. The search is `name ILIKE '%text%' OR sku ILIKE '%text%'` in the company's live products, ordered
by id, with the same `limit` and `offset` as the list. `%`, `_` and `\` typed by the user are escaped, so they are
letters; the text is at most 100 characters; spaces around it are dropped. No demonstrated need: the worst case
on the largest company is about 20 ms, and most companies are small.

## Alternatives

- **`pg_trgm` GIN index, one on `sku || ' ' || name`:** worst case about 1 ms, about 6 MB, a little slower writes,
  and a PostgreSQL extension that the migration must be allowed to create. It does not help a search of fewer
  than 3 letters. Ready to adopt; the query would then have to search the combined text.
- **Prefix search only (`text%`):** an ordinary index is enough, but nobody finds "Laptop" in "Gaming Laptop".

## Revisit when

- A company has far more products (the cost grows with the company's size: 20,000 rows took about 20 ms, so
  ten times more would take roughly ten times longer, an extrapolation and not a measurement), or
  the search shows up as slow in the API's latency.
- Then repeat `bench_search.py` and decide again. This measured the database, not the HTTP request.
