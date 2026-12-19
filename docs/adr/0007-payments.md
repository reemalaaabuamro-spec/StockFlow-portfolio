# ADR 0007 — Payments through a worker, never retried blindly

The design, state table and acceptance criteria are in [milestone3-payments.md](../milestone3-payments.md).

## Decision
The order request only reserves stock and writes a `pending` attempt. A worker calls the provider outside
any database transaction. An attempt that may have reached the provider (`sent`) is never charged again:
the worker asks `status`, and fails the order only after `void` is confirmed.

## Consequences
- A 503 (or a failed connection) on `charge` means "not executed": the attempt returns to `pending` and is
  charged again with the same reference after backoff. The first version treated it like a timeout, so one
  brief provider error failed a good customer's order. A timeout stays `sent` and is never re-charged.
  This relies on the provider deduplicating by reference; if a 503 was wrong, that is what prevents a
  second charge. After the retry limit the order goes to review, where it may turn out to be paid.
- A worker handles one attempt at a time. A hanging provider limits each worker to one attempt per timeout
  (10 s), so throughput needs several workers. Not measured yet.
- `payment_review` orders keep their stock and there is no list endpoint for them yet.

## Evidence
`tests/test_payments.py`: every row of the state table, simulated crashes between the three steps, a real
kill of the worker after the charge succeeded, and a mixed-fault invariant check. Removing the claim-number
check, charging again on retry, or failing without `void` each makes tests fail.

## Addendum: circuit breaker
Retrying 503s alone would, in a one-hour outage, push hundreds of orders through their retry limit. A
breaker in the database stops the calls, refuses new orders while paused, and resumes the backlog over a
window. Expired "not executed" attempts are voided rather than reviewed or failed blindly. The alert is
a log line only; nothing sends it anywhere yet.

Consequences: if the payment worker itself is stopped for more than 30 minutes, orders still `pending`
are voided and failed when it returns, without being tried.

## Later correction
A 503 on `status` or `void` used up tries, so a short outage could send sent attempts to review. It no
longer does (`tests/test_payment_outage.py`, which failed first). The admin resolve answers 503 as before.
