# What the order list index costs on writes

2026-12-20 12:31. Before the run: CPU 36 % busy, 1.1 GB RAM free.
Throwaway copy of the benchmark database (about 1 million orders). Runs in the order shown.
POST /orders: one user, 300 requests after 30 warm-up, one product per order, giant company.
Bare insert: 20,000 orders rows in one statement, rolled back, median of 5;
it includes the other indexes and foreign key checks of the table.

| run | index | POST p50 ms | POST p95 ms | insert, µs per row |
|---|---|---|---|---|
| 1 | without | 17.7 | 22.6 | 38.4 |
| 2 | with | 17.7 | 22.2 | 43.2 |
| 3 | with | 17.2 | 20.8 | 42.1 |
| 4 | without | 17.5 | 22.6 | 38.0 |
| 5 | without | 18.2 | 23.2 | 37.3 |
| 6 | with | 17.8 | 22.0 | 45.1 |

Not measured: many users writing at once, and disk growth over time.
Updates of status are not affected by this index: none of its columns ever changes.
