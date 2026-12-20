# Incident 0001: a burst of orders froze the API (connection pool starvation)

| | |
|---|---|
| Date found | 2026-12-18, while writing the order concurrency tests (Milestone 2) |
| Where | the automated tests, on the development laptop. **Not production; no users were affected** |
| Fixed in | commit `b0a32cb`, before the orders feature was ever merged |
| Report written | 2026-12-20, with a fresh reproduction |

## Symptoms

- The concurrency tests did not finish. The tests that send one request at a time passed in under 2 s.
- Running the 100-order burst alone, with a time limit, ended in
  `sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached, connection timed out, timeout 30.00`.

## Impact

Real impact: none, it was caught before release.

Had it shipped (reasoning, not measured): a burst of authenticated requests would have stopped all
progress for 30 s and then failed requests, with the database itself idle. The smallest burst that
triggers it was never measured.

## Reproduction

1. In a copy of the project, delete `db.expunge(membership)` and `db.rollback()` at the end of
   `current_membership` (`app/auth/security.py`).
2. Run `pytest tests/test_stock_concurrency.py -k 100_orders`: 100 orders at once for 10 units.
3. It hangs for about 30 s and fails with the `QueuePool` error.

## Root cause

A circular wait between two limited resources: the **database connections** (5 + 10 overflow) and
the **worker threads** that FastAPI uses for synchronous code (40 by default).

1. The authentication dependency reads the membership. The request's session now holds a connection
   inside an open transaction.
2. The endpoint needs a worker thread to run. The connection stays held while the request waits.
3. Meanwhile the threads are busy with other requests' authentication, each waiting for a connection.

Connections wait for threads and threads wait for connections. Nothing moves until the pool's 30 s
timeout breaks the circle. The error names the pool, but a bigger pool would only move the threshold.

## Evidence

**At the time:** the `QueuePool` error above. The cause was found by reading the code and confirmed
by the fix working. No pool or thread figures were recorded.

**Reproduced on 2026-12-20** (current code, temporary PostgreSQL instance, sampled every 5 s):

| | connections checked out | connection state in `pg_stat_activity` | process threads | outcome |
|---|---|---|---|---|
| without the fix, 5 s to 30 s, every sample | 15 of 15 | 15 `idle in transaction` | 44 | `QueuePool` timeout after 30.9 s |
| with the fix | (finished before the first sample) | | | 10 × 201, 90 × 409 in 1.9 s |

`idle in transaction` is the telling part: the connections are taken and the database has nothing to
do. That all 40 worker threads were blocked waiting for a connection is inferred from the thread
count and the code; individual thread stacks were not recorded.

## Fix

`current_membership` gives the connection back as soon as it has read the membership
(`db.expunge(membership)` then `db.rollback()`). The endpoint takes a connection again when it runs,
so no request holds one while it waits for a thread.

## Verification

At the time: the 6 concurrency tests passed four runs in a row, and the full suite passed (23 tests).
Today: the table above. The full suite includes the same burst.

## Prevention

In place:
- `test_100_orders_for_10_units_sell_exactly_10` fails if the fix is removed.
- A comment at the fix explains why those two lines exist.
- [ADR 0004](../adr/0004-stock-reservation.md) records it.

Not in place:
- A new dependency that queries the database before the endpoint runs could reintroduce it. The
  burst test covers only the order endpoint.
- Nothing watches pool usage or `idle in transaction` in a running system, and there is no alert.
- The test takes 30 s to fail and reports a pool timeout, not the cause.

## What made it hard

The visible symptom (a hang) and the error (pool exhausted) both point at "not enough connections".
The cause was *when* a connection was held. It only appears when more requests arrive than there
are threads and connections, so every one-request-at-a-time test passed.
