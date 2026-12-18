# ADR 0004 — Reserving stock with an atomic UPDATE

## Decision
`inventory.reserve` runs, per product, one statement:
`UPDATE stock SET quantity = quantity - n WHERE ... AND quantity >= n RETURNING id`.
No row returned = not enough stock (HTTP 409). All items of an order, the order row and
the stock movements are one transaction; any failure rolls everything back.
Products are processed in id order. `CHECK (quantity >= 0)` is the last line of defence.

## Why not the alternatives
- Read then write: two buyers both read 1 and both decrement (oversell).
- `SELECT ... FOR UPDATE`: correct and allows complex logic, but holds locks longer. Not
  needed while the rule is only "enough quantity".
- Python lock: only works inside one process.

## Evidence
`tests/test_stock_concurrency.py`: 100 concurrent orders for 10 units give exactly 10 x 201
and 90 x 409. A negative-control test runs the same burst against a read-then-write version
and shows it oversells, so the burst is strong enough to detect the bug.

## Found while testing
Under 100 concurrent requests the auth dependency kept a pooled connection while waiting for
a worker thread, so connections and threads waited on each other until the 30 s pool timeout.
Fix: `current_membership` releases its connection right after reading the membership.

## Known limits
Isolation level must stay READ COMMITTED (the default). No idempotency key yet: a client
retry creates a second order (later milestone).
