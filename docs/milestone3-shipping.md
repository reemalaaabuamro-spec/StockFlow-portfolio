# Milestone 3 — Shipping

Status: **agreed**.

## Problem

After payment we ask a (simulated) shipping service to create a shipment. It can answer 503 or nothing.
A failure must not cancel a paid order, and a retry must not send the goods twice.

## Design

- The transaction that makes an order `paid` (worker, webhook or admin resolve) also writes one shipment
  row, `pending`. So no paid order can be forgotten.
- One reference per order, sent as the idempotency key on every call. Assumption to verify with a real
  service: it never creates two shipments for one reference.
- Same worker pattern as payments: `SKIP LOCKED`, lease, claim number, call outside the transaction,
  backoff with jitter. Shipping has **its own** circuit breaker row, so a shipping outage does not stop
  payments or new orders.
- No void, no stock movement, no new reference per try.

## States

Order: `paid` → `shipping_pending` (first claim) → `shipped`; or `shipping_review`.

| Shipment is | Event | Becomes | Order |
|---|---|---|---|
| `pending` | worker claims it | `sent`, then create | `shipping_pending` |
| `sent` | created | `created` (tracking number) | `shipped` + outbox row |
| `sent` | 503 or no connection | `pending` | `shipping_pending` |
| `sent` | timeout or worker died | `sent` | `shipping_pending` |
| `sent` (retry) | lookup finds it | `created` | `shipped` + outbox row |
| `sent` (retry) | lookup: not found | create again, same reference | `shipping_pending` |
| `pending`, `sent` | limit reached | `needs_review` | `shipping_review` |
| `needs_review` | admin: retry | back to `sent` (lookup first) | `shipping_pending` |

## Payment conflicts

The eligibility rule is checked **before every create**, not only when the row is written: the order has no
open payment conflict and is not `payment_conflict`.

- Not eligible and `pending`: it stays `pending` and no worker claims it until it is eligible again.
- Not eligible and `sent`: lookup only, never create. If it exists it is recorded, and the conflict list
  shows that goods were shipped. The order stays `payment_conflict`; it is never overwritten by `shipped`.
- A conflict can still arrive between the check and the call. That cannot be prevented, only shown.
- After the admin closes a conflict: a `payment_conflict` order stays on hold. An order that only had an
  amount mismatch (still `paid`) becomes eligible again.

## Limits

A 503 does not use up tries. On `create` it means nothing was done (back to `pending`); on `lookup` it means we
learned nothing (stays `sent`, never create). 8 ambiguous tries, or **24 hours** since the order was queued,
lead to review. A 30-minute limit like
payments would send every order to review during a one-hour outage, and nothing here is urgent enough:
the money is taken and the stock is already set aside.

## Notification

`outbox` row "order shipped", unique on (order, kind), written in the same transaction as `created`.
The shipping worker delivers it to a fake notification endpoint with the row id as idempotency key.
Delivery is at-least-once; the receiver deduplicates. After 400 failed tries, about a day, it is given up until an
admin asks for it again.

## Acceptance criteria

1. Success: `shipped`, one shipment, one notification, stock unchanged.
2. 503 for a long time, then recovery: no order in review, each shipped once.
3. Timeout after the shipment was created: found by lookup, not created again.
4. Timeout with nothing created: created on retry with the same reference.
5. Worker killed before and after the call: a second worker finishes; one shipment.
6. Open payment conflict: nothing is created.
7. Shipping down: new orders are still accepted and paid.
8. Admin retry is admin-only, tenant-scoped and audited.
9. **Demo:** stop workers in the middle of their work, lose the answer to a charge that succeeded, and send the same webhook again. Exactly one
   charge, one stock deduction, one shipment, one notification.

## Out of scope

Carrier tracking updates, delivery confirmation, returns, real e-mail.
