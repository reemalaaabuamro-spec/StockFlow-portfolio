# Blocking, threads or async: waiting for a slow service

2026-12-28. `python -m scripts.bench_async`. One endpoint, written in several ways, asks a service that answers after 100 ms.
One server process, the slow service and the load generator each in a process of their own, all on one 4-core cloud
machine: compare the rows, do not quote them as capacity. Median of 3 runs of 2 s (lowest-highest).

| endpoint | users | requests/s | p95 ms | worst event-loop lag ms |
|---|---|---|---|---|
| `async def` with a blocking call | 1 | 10 (10-10) | 105 (104-106) | 100 (96-102) |
| | 40 | 10 (10-10) | 4120 (4118-4121) | 5754 (4221-6075) |
| plain `def` (FastAPI uses a thread) | 1 | 10 (10-10) | 105 (105-106) | 2 (2-2) |
| | 40 | 342 (333-344) | 134 (126-138) | 25 (12-31) |
| | 100 | 363 (359-365) | 316 (304-325) | 21 (13-26) |
| `async def` with a non-blocking call | 1 | 10 (10-10) | 104 (104-105) | 2 (2-2) |
| | 40 | 377 (366-377) | 110 (108-115) | 6 (5-23) |
| | 100 | 922 (897-928) | 127 (112-151) | 12 (10-22) |
| the same through `httpx.AsyncClient` | 40 | 302 (143-337) | 233 (187-702) | 36 (35-46) |
| | 100 | 90 (79-149) | 2582 (1961-2952) | 132 (56-135) |

## What it shows

- **With one user all are the same.** This mistake cannot be seen while developing alone.
- **A blocking call in `async def` stops everything.** One loop serves all requests, so 40 users wait in line: 4 s instead of 0.1 s.
  The lag column is the proof: a task that asked to sleep for 10 ms was woken seconds later. `/health` would be as late, and a host
  would restart a process that is not broken.
- **Threads are fine up to their number.** FastAPI has 40: at 100 ms each that is at most 400 requests/s, and more users only wait.
- **Async has no such ceiling here:** a waiting request costs a little memory, not a thread.

## A wrong first result

The first version used `httpx` everywhere, and async with 100 users was slower than with 40 (90 requests/s, 335 before). That
contradicted the theory, so it was profiled instead of published: `httpcore` 1.0.9 looks through its whole list of connections for
every request, over 5 million steps in 2 s. With plain connections the pattern itself shows. The last two rows keep the `httpx` numbers,
because they are what one would really get.

## Decision for StockFlow

Endpoints stay plain `def`. Their time goes to PostgreSQL through a pool of 15 connections, fewer than the 40 threads, so async
endpoints would wait for the same 15. Slow providers are called by workers, one call at a time, not while a customer waits.
Revisit if an endpoint has to wait for outside services for many users at once.

`tests/test_observe.py::test_no_endpoint_runs_on_the_event_loop` keeps the first mistake out.
