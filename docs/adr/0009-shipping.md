# ADR 0009 — Shipping and notifications

Design and state table: [milestone3-shipping.md](../milestone3-shipping.md).

## Decision
- The shipment row is written in the same transaction that marks the order `paid`, and is itself the work
  queue (`FOR UPDATE SKIP LOCKED`, lease, fencing token).
- One reference per order, used as the idempotency key. An unanswered call is looked up first; if the
  provider does not know it, it is created again with the same reference.
- A shipping failure never cancels an order. After 8 unanswered tries or 24 hours it goes to
  `shipping_review`; an admin can only retry, and that is audited.
- Payment conflicts are checked before every create.
- Shipping has its own circuit breaker, so its outage does not stop sales.
- The "order shipped" notification is an outbox row written with `shipped`, delivered at-least-once.

A held shipment has no state of its own: it stays `pending` and no worker claims it while its order has an
open conflict.

## Assumptions to verify before using a real provider
- The provider never creates two shipments for one idempotency key, for as long as we may retry it.
- The notification receiver deduplicates on the key. Without that, a crash after sending repeats the message.

## Consequences
- A conflict arriving between the check and the create call cannot stop the shipment. The conflict list
  shows the tracking number so the admin knows the goods left.
- A `payment_conflict` order stays on hold for good, also after the conflict is closed.
- A notification that fails 400 times (`NOTIFICATION_MAX_TRIES`, about a day) is given up: `outbox.gave_up_at` is set
  and an `ALERT` is logged. The order stays `shipped`, `GET /orders/{id}` says `notification: failed`, and an admin can
  send it again with `POST /orders/{id}/notification/retry` (audited, same key). The page of the order shows
  it, with a button for admins.
  (Added 2026-12-24; before, it was retried without limit.)
- The payment circuit table (`payment_circuit`) now also holds the shipping row; its name is out of date.

## Evidence
`tests/test_shipping.py`: success; lost answers with and without a shipment created; worker crashes around
the call; a lost lease; a long outage followed by recovery; 503 not using tries; review limits; conflicts
before and after sending; admin retry permissions and audit; a failed notification.

Breaking any of these makes a test fail: the conflict check at claim or before re-creating, protection of
`payment_conflict` from `shipped`, fencing, lookup before create, the separate circuit, 503 not using tries.

Found in the milestone review: a 503 on `lookup` used up tries, so an outage could send a shipment that
already existed to review. Fixed, with a test that failed first.

`scripts/demo_milestone3.py` runs real processes and kills the workers: one charge, one stock deduction,
one shipment, one notification.
