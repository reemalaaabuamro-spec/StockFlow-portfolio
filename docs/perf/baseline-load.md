# baseline: load, think time 1-5 s

2026-12-20 10:02. 120 s per step, warm cache, one uvicorn process (pool 5 + 10).
Locust, the API and PostgreSQL share one 2-core laptop. Times in ms (Locust rounds them).
Pool and CPU are sampled once a second.

## System

| run | users | req/s | errors | CPU mean | time at 100 % | min free RAM GB | pool mean / max |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 0.3 | 0 | 50 % | 2% | 0.4 | 0.0 / 1 |
| 1 | 5 | 1.6 | 0 | 45 % | 0% | 0.5 | 0.2 / 2 |
| 1 | 10 | 3.3 | 0 | 45 % | 0% | 0.7 | 0.3 / 3 |
| 1 | 20 | 6.1 | 0 | 83 % | 39% | 0.3 | 1.7 / 13 |
| 2 | 1 | 0.3 | 0 | 77 % | 37% | 0.4 | 0.1 / 1 |
| 2 | 5 | 1.7 | 0 | 42 % | 0% | 1.0 | 0.2 / 2 |
| 2 | 10 | 3.4 | 0 | 41 % | 0% | 0.8 | 0.3 / 3 |
| 2 | 20 | 6.6 | 0 | 55 % | 0% | 1.1 | 0.6 / 7 |
| 3 | 1 | 0.3 | 0 | 24 % | 0% | 1.3 | 0.0 / 1 |
| 3 | 5 | 1.6 | 0 | 40 % | 3% | 0.8 | 0.2 / 2 |
| 3 | 10 | 3.3 | 0 | 55 % | 3% | 0.4 | 0.4 / 3 |
| 3 | 20 | 6.3 | 0 | 64 % | 7% | 0.3 | 0.8 / 10 |

## Cases: p50 / p95 ms (requests)

| run | users | case | p50 | p95 | requests |
|---|---|---|---|---|---|
| 1 | 1 | giant, first page | 270 | 480 | 8 |
| 1 | 1 | giant, offset 400000 | 516 | 516 | 1 |
| 1 | 1 | giant, payment_conflict | 118 | 118 | 4 |
| 1 | 1 | medium, first page | 98 | 110 | 5 |
| 1 | 1 | small, first page | 18 | 51 | 19 |
| 1 | 5 | giant, first page | 220 | 340 | 34 |
| 1 | 5 | giant, offset 400000 | 400 | 478 | 9 |
| 1 | 5 | giant, payment_conflict | 120 | 158 | 11 |
| 1 | 5 | medium, first page | 95 | 190 | 41 |
| 1 | 5 | small, first page | 13 | 40 | 101 |
| 1 | 10 | giant, first page | 210 | 390 | 56 |
| 1 | 10 | giant, offset 400000 | 440 | 600 | 17 |
| 1 | 10 | giant, payment_conflict | 120 | 230 | 24 |
| 1 | 10 | medium, first page | 88 | 230 | 93 |
| 1 | 10 | small, first page | 12 | 53 | 203 |
| 1 | 20 | giant, first page | 370 | 1600 | 123 |
| 1 | 20 | giant, offset 400000 | 740 | 1900 | 43 |
| 1 | 20 | giant, payment_conflict | 200 | 1300 | 67 |
| 1 | 20 | medium, first page | 200 | 1400 | 138 |
| 1 | 20 | small, first page | 17 | 380 | 360 |
| 2 | 1 | giant, first page | 280 | 870 | 9 |
| 2 | 1 | giant, offset 400000 | 785 | 785 | 1 |
| 2 | 1 | giant, payment_conflict | 194 | 194 | 1 |
| 2 | 1 | medium, first page | 110 | 350 | 7 |
| 2 | 1 | small, first page | 16 | 83 | 19 |
| 2 | 5 | giant, first page | 220 | 280 | 31 |
| 2 | 5 | giant, offset 400000 | 480 | 646 | 11 |
| 2 | 5 | giant, payment_conflict | 130 | 220 | 17 |
| 2 | 5 | medium, first page | 100 | 170 | 32 |
| 2 | 5 | small, first page | 12 | 33 | 111 |
| 2 | 10 | giant, first page | 210 | 330 | 63 |
| 2 | 10 | giant, offset 400000 | 340 | 500 | 27 |
| 2 | 10 | giant, payment_conflict | 120 | 587 | 16 |
| 2 | 10 | medium, first page | 91 | 220 | 85 |
| 2 | 10 | small, first page | 12 | 24 | 217 |
| 2 | 20 | giant, first page | 240 | 420 | 129 |
| 2 | 20 | giant, offset 400000 | 480 | 597 | 18 |
| 2 | 20 | giant, payment_conflict | 140 | 390 | 67 |
| 2 | 20 | medium, first page | 110 | 300 | 185 |
| 2 | 20 | small, first page | 12 | 85 | 381 |
| 3 | 1 | giant, first page | 190 | 210 | 7 |
| 3 | 1 | giant, payment_conflict | 116 | 116 | 2 |
| 3 | 1 | medium, first page | 83 | 110 | 9 |
| 3 | 1 | small, first page | 11 | 18 | 20 |
| 3 | 5 | giant, first page | 210 | 410 | 41 |
| 3 | 5 | giant, offset 400000 | 320 | 790 | 9 |
| 3 | 5 | giant, payment_conflict | 110 | 220 | 13 |
| 3 | 5 | medium, first page | 96 | 780 | 32 |
| 3 | 5 | small, first page | 12 | 27 | 93 |
| 3 | 10 | giant, first page | 240 | 740 | 67 |
| 3 | 10 | giant, offset 400000 | 430 | 820 | 21 |
| 3 | 10 | giant, payment_conflict | 210 | 736 | 16 |
| 3 | 10 | medium, first page | 99 | 670 | 67 |
| 3 | 10 | small, first page | 13 | 48 | 220 |
| 3 | 20 | giant, first page | 260 | 1200 | 125 |
| 3 | 20 | giant, offset 400000 | 450 | 1300 | 33 |
| 3 | 20 | giant, payment_conflict | 160 | 1000 | 49 |
| 3 | 20 | medium, first page | 120 | 830 | 137 |
| 3 | 20 | small, first page | 13 | 120 | 411 |
