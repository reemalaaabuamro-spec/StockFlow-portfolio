# 10 users, before and after

2026-12-20 13:15. before = commit c0b26a7, schema 0010; after = head. 120 s per run
after a warm-up, think time 1-5 s, one uvicorn process, everything on one 2-core laptop. Ms.

## System

| run | side | req/s | errors | CPU mean | time at 100 % | min free RAM GB | pool mean / max |
|---|---|---|---|---|---|---|---|
| 1 | before | 3.2 | 1 | 63 % | 13% | 0.7 | 0.5 / 3 |
| 2 | after | 3.5 | 0 | 33 % | 0% | 0.7 | 0.0 / 1 |
| 3 | after | 3.3 | 0 | 29 % | 0% | 1.0 | 0.0 / 1 |
| 4 | before | 3.2 | 0 | 46 % | 0% | 1.0 | 0.3 / 2 |
| 5 | before | 3.1 | 0 | 62 % | 9% | 0.5 | 0.5 / 5 |
| 6 | after | 3.3 | 0 | 32 % | 0% | 0.8 | 0.0 / 1 |

## Cases

| run | side | case | p50 | p95 | requests |
|---|---|---|---|---|---|
| 2 | after | giant, after 400000 orders | 10 | 17 | 25 |
| 3 | after | giant, after 400000 orders | 9 | 150 | 16 |
| 6 | after | giant, after 400000 orders | 9 | 189 | 12 |
| 2 | after | giant, first page | 9 | 14 | 69 |
| 3 | after | giant, first page | 9 | 14 | 64 |
| 6 | after | giant, first page | 9 | 86 | 63 |
| 1 | before | giant, first page | 250 | 790 | 65 |
| 4 | before | giant, first page | 220 | 350 | 74 |
| 5 | before | giant, first page | 250 | 840 | 53 |
| 1 | before | giant, offset 400000 | 520 | 1781 | 26 |
| 4 | before | giant, offset 400000 | 500 | 820 | 18 |
| 5 | before | giant, offset 400000 | 490 | 1200 | 25 |
| 2 | after | giant, payment_conflict | 11 | 15 | 28 |
| 3 | after | giant, payment_conflict | 10 | 15 | 29 |
| 6 | after | giant, payment_conflict | 9 | 14 | 27 |
| 1 | before | giant, payment_conflict | 130 | 730 | 27 |
| 4 | before | giant, payment_conflict | 120 | 220 | 30 |
| 5 | before | giant, payment_conflict | 170 | 560 | 31 |
| 2 | after | medium, first page | 10 | 130 | 74 |
| 3 | after | medium, first page | 10 | 15 | 69 |
| 6 | after | medium, first page | 9 | 14 | 84 |
| 1 | before | medium, first page | 130 | 580 | 84 |
| 4 | before | medium, first page | 99 | 260 | 71 |
| 5 | before | medium, first page | 100 | 390 | 79 |
| 2 | after | small, first page | 10 | 14 | 216 |
| 3 | after | small, first page | 10 | 15 | 214 |
| 6 | after | small, first page | 9 | 14 | 206 |
| 1 | before | small, first page | 16 | 67 | 176 |
| 4 | before | small, first page | 13 | 77 | 191 |
| 5 | before | small, first page | 14 | 39 | 181 |

## Against the acceptance criteria

Criteria: first page p95 under 300 ms with 10 users, no errors, small companies not hurt by the giant.

| | before | after |
|---|---|---|
| giant, first page p95 | 350-840, fails in all 3 runs | 14-86, passes |
| medium, first page p95 | 260-580, fails in 2 of 3 | 14-130, passes |
| small, first page p95 | 39-77 | 14-15 |
| errors | 1 in run 1, cause not recorded | 0 |

Limits: the far page had only 12-26 requests per run, so its p95 is close to its maximum. Free RAM
went down to 0.5 GB. This compares two versions on one laptop; it is not a capacity figure.
