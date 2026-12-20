# baseline: STRESS TEST, no think time

2026-12-20 10:05. 45 s per step, warm cache, one uvicorn process (pool 5 + 10).
Locust, the API and PostgreSQL share one 2-core laptop. Times in ms (Locust rounds them).
Pool and CPU are sampled once a second.

## System

| run | users | req/s | errors | CPU mean | time at 100 % | min free RAM GB | pool mean / max |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 10.5 | 0 | 82 % | 0% | 1.2 | 1.0 / 2 |
| 1 | 2 | 13.7 | 0 | 98 % | 82% | 1.2 | 1.9 / 2 |
| 1 | 5 | 13.5 | 0 | 99 % | 93% | 1.2 | 4.7 / 5 |
| 1 | 10 | 18.0 | 0 | 100 % | 98% | 1.2 | 9.6 / 11 |

## Cases: p50 / p95 ms (requests)

| run | users | case | p50 | p95 | requests |
|---|---|---|---|---|---|
| 1 | 1 | giant, first page | 220 | 250 | 88 |
| 1 | 1 | giant, offset 400000 | 430 | 630 | 24 |
| 1 | 1 | giant, payment_conflict | 120 | 160 | 29 |
| 1 | 1 | medium, first page | 84 | 110 | 101 |
| 1 | 1 | small, first page | 11 | 14 | 222 |
| 1 | 2 | giant, first page | 340 | 450 | 114 |
| 1 | 2 | giant, offset 400000 | 860 | 980 | 21 |
| 1 | 2 | giant, payment_conflict | 200 | 300 | 48 |
| 1 | 2 | medium, first page | 160 | 260 | 104 |
| 1 | 2 | small, first page | 13 | 17 | 317 |
| 1 | 5 | giant, first page | 690 | 1100 | 119 |
| 1 | 5 | giant, offset 400000 | 1400 | 1600 | 40 |
| 1 | 5 | giant, payment_conflict | 470 | 850 | 44 |
| 1 | 5 | medium, first page | 410 | 830 | 119 |
| 1 | 5 | small, first page | 14 | 21 | 275 |
| 1 | 10 | giant, first page | 1400 | 2000 | 145 |
| 1 | 10 | giant, offset 400000 | 2000 | 2600 | 43 |
| 1 | 10 | giant, payment_conflict | 630 | 2300 | 37 |
| 1 | 10 | medium, first page | 160 | 1700 | 158 |
| 1 | 10 | small, first page | 14 | 23 | 407 |
