# ADR 0007 — Payments through a worker, never retried blindly

The design, state table and acceptance criteria are in [milestone3-payments.md](../milestone3-payments.md).

## Decision
The order request only reserves stock and writes a `pending` attempt. A worker calls the provider outside
any database transaction. An attempt that may have reached the provider (`sent`) is never charged again:
the worker asks `status`, and fails the order only after `void` is confirmed.

## Consequences
- One brief provider error (a 503 on the first call) ends the order as `payment_failed`, because the retry
  voids instead of charging again. Safe, but it loses sales. Re-sending `charge` with the same reference
  (the provider is idempotent) is the alternative to weigh if this matters.
- A worker handles one attempt at a time. A hanging provider limits each worker to one attempt per timeout
  (10 s), so throughput needs several workers. Not measured yet.
- `payment_review` orders keep their stock and there is no list endpoint for them yet.

## Evidence
`tests/test_payments.py`: every row of the state table, simulated crashes between the three steps, a real
kill of the worker after the charge succeeded, and a mixed-fault invariant check. Removing the claim-number
check, charging again on retry, or failing without `void` each makes tests fail.
