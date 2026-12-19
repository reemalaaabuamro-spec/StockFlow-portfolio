# ADR 0008 — Payment webhooks

Design and state table: [milestone3-webhooks.md](../milestone3-webhooks.md).

## Decision
A signed `POST /webhooks/payments`. The event id is inserted in the same transaction that settles the
attempt, with the same function and lock order as the worker. A contradiction never moves stock: it is
recorded in `payment_conflicts`, the order becomes `payment_conflict`, and an admin closes it with a note
that goes to `audit_log`.

## Assumption to verify before using a real provider
The signature covers a timestamp and requests older than `PAYMENT_WEBHOOK_TOLERANCE_SECONDS` (300) are
rejected. This assumes **every redelivery is signed with a new timestamp**. If a provider re-sends the
original signature, its legitimate retries would be rejected. Check its documentation, and its signing
scheme, which will differ from ours.

## Consequences
- A wrong amount is recorded as a conflict but the order keeps its status, so the worker may still settle
  it. Shipping must refuse orders with an open conflict, not only the `payment_conflict` status.
- A closed conflict leaves the order in `payment_conflict` for good; there is no way back yet.
- `audit_log` is append-only by convention: nothing in the database prevents an update.
- `webhook_events` grows forever. One shared secret, no rotation.

## Evidence
`tests/test_webhooks.py`: forged, old and tampered requests; ten simultaneous copies; a crash while
settling; workers and webhooks racing; success after void with the stock sold to someone else; closing and
audit. Removing the signature check, saving the event before settling, ignoring `needs_review`, or settling
a voided attempt each makes a test fail.
