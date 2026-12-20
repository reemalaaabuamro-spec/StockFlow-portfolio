# Stress (no think time), before and after

2026-12-20 13:37. before = commit c0b26a7, schema 0010; after = head. 30 s per step
after a warm-up, one uvicorn process, the load generator and database on the same 2-core laptop. Ms.

## System

| run | side | users | req/s | errors | CPU mean | time at 100 % | min free RAM GB | pool mean / max |
|---|---|---|---|---|---|---|---|---|
| 1 | before | 2 | 11.2 | 0 | 98 % | 67% | 0.9 | 1.9 / 2 |
| 1 | before | 5 | 14.0 | 0 | 99 % | 90% | 1.0 | 4.6 / 6 |
| 1 | before | 10 | 20.1 | 0 | 98 % | 90% | 1.1 | 9.1 / 11 |
| 2 | after | 2 | 172.1 | 0 | 69 % | 0% | 0.9 | 1.4 / 2 |
| 2 | after | 5 | 161.2 | 0 | 78 % | 0% | 1.0 | 3.3 / 5 |
| 2 | after | 10 | 108.5 | 0 | 99 % | 93% | 1.1 | 5.9 / 10 |
| 3 | after | 2 | 132.3 | 0 | 63 % | 0% | 1.0 | 1.3 / 2 |
| 3 | after | 5 | 128.8 | 0 | 87 % | 19% | 0.9 | 2.9 / 6 |
| 3 | after | 10 | 94.0 | 0 | 98 % | 90% | 0.9 | 6.3 / 10 |
| 4 | before | 2 | 10.9 | 0 | 95 % | 68% | 0.8 | 1.8 / 2 |
| 4 | before | 5 | 14.7 | 0 | 98 % | 90% | 0.9 | 4.6 / 6 |
| 4 | before | 10 | 20.0 | 0 | 99 % | 93% | 0.5 | 9.3 / 11 |

## Cases

| run | side | users | case | p50 | p95 | requests |
|---|---|---|---|---|---|---|
| 2 | after | 2 | giant, after 400000 orders | 11 | 17 | 247 |
| 3 | after | 2 | giant, after 400000 orders | 14 | 21 | 207 |
| 2 | after | 5 | giant, after 400000 orders | 29 | 40 | 211 |
| 3 | after | 5 | giant, after 400000 orders | 34 | 56 | 185 |
| 2 | after | 10 | giant, after 400000 orders | 64 | 340 | 152 |
| 3 | after | 10 | giant, after 400000 orders | 71 | 330 | 123 |
| 2 | after | 2 | giant, first page | 11 | 16 | 923 |
| 3 | after | 2 | giant, first page | 14 | 21 | 660 |
| 1 | before | 2 | giant, first page | 360 | 520 | 68 |
| 4 | before | 2 | giant, first page | 360 | 580 | 62 |
| 2 | after | 5 | giant, first page | 28 | 47 | 864 |
| 3 | after | 5 | giant, first page | 34 | 68 | 709 |
| 1 | before | 5 | giant, first page | 810 | 1200 | 70 |
| 4 | before | 5 | giant, first page | 710 | 1000 | 83 |
| 2 | after | 10 | giant, first page | 62 | 330 | 565 |
| 3 | after | 10 | giant, first page | 73 | 360 | 490 |
| 1 | before | 10 | giant, first page | 1300 | 1800 | 117 |
| 4 | before | 10 | giant, first page | 1300 | 1900 | 91 |
| 1 | before | 2 | giant, offset 400000 | 810 | 1100 | 14 |
| 4 | before | 2 | giant, offset 400000 | 910 | 1281 | 16 |
| 1 | before | 5 | giant, offset 400000 | 1700 | 1900 | 16 |
| 4 | before | 5 | giant, offset 400000 | 1100 | 1600 | 21 |
| 1 | before | 10 | giant, offset 400000 | 1800 | 2600 | 27 |
| 4 | before | 10 | giant, offset 400000 | 2000 | 2800 | 29 |
| 2 | after | 2 | giant, payment_conflict | 11 | 16 | 350 |
| 3 | after | 2 | giant, payment_conflict | 14 | 21 | 278 |
| 1 | before | 2 | giant, payment_conflict | 210 | 360 | 23 |
| 4 | before | 2 | giant, payment_conflict | 220 | 400 | 17 |
| 2 | after | 5 | giant, payment_conflict | 29 | 47 | 320 |
| 3 | after | 5 | giant, payment_conflict | 33 | 65 | 287 |
| 1 | before | 5 | giant, payment_conflict | 530 | 1100 | 30 |
| 4 | before | 5 | giant, payment_conflict | 460 | 810 | 30 |
| 2 | after | 10 | giant, payment_conflict | 63 | 310 | 248 |
| 3 | after | 10 | giant, payment_conflict | 74 | 290 | 186 |
| 1 | before | 10 | giant, payment_conflict | 500 | 1500 | 32 |
| 4 | before | 10 | giant, payment_conflict | 500 | 1600 | 40 |
| 2 | after | 2 | medium, first page | 11 | 16 | 1015 |
| 3 | after | 2 | medium, first page | 14 | 21 | 764 |
| 1 | before | 2 | medium, first page | 190 | 460 | 68 |
| 4 | before | 2 | medium, first page | 190 | 320 | 70 |
| 2 | after | 5 | medium, first page | 29 | 44 | 903 |
| 3 | after | 5 | medium, first page | 34 | 67 | 747 |
| 1 | before | 5 | medium, first page | 490 | 1100 | 70 |
| 4 | before | 5 | medium, first page | 390 | 900 | 100 |
| 2 | after | 10 | medium, first page | 61 | 270 | 662 |
| 3 | after | 10 | medium, first page | 72 | 350 | 574 |
| 1 | before | 10 | medium, first page | 160 | 1800 | 116 |
| 4 | before | 10 | medium, first page | 510 | 1600 | 119 |
| 2 | after | 2 | small, first page | 11 | 16 | 2516 |
| 3 | after | 2 | small, first page | 14 | 21 | 1987 |
| 1 | before | 2 | small, first page | 14 | 21 | 158 |
| 4 | before | 2 | small, first page | 15 | 21 | 155 |
| 2 | after | 5 | small, first page | 29 | 45 | 2388 |
| 3 | after | 5 | small, first page | 34 | 65 | 1886 |
| 1 | before | 5 | small, first page | 15 | 25 | 222 |
| 4 | before | 5 | small, first page | 14 | 31 | 199 |
| 2 | after | 10 | small, first page | 60 | 300 | 1577 |
| 3 | after | 10 | small, first page | 74 | 350 | 1377 |
| 1 | before | 10 | small, first page | 14 | 25 | 302 |
| 4 | before | 10 | small, first page | 14 | 31 | 312 |
