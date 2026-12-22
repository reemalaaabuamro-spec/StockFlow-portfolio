# Milestone 3 — Payment webhooks

Status: **agreed**. Extends [milestone3-payments.md](milestone3-payments.md), which
listed webhooks as out of scope.

## Problem

The provider also calls us. A webhook can arrive twice, late, out of order, while the worker is settling
the same attempt, or from someone who is not the provider.

## Request

`POST /webhooks/payments`, no user token. Body: `event_id`, `reference`, `outcome`
(`succeeded` or `declined`), `amount`. Headers: timestamp and signature.

1. **Signature:** HMAC-SHA256 of `timestamp + "." + raw body` with a shared secret
   (`PAYMENT_WEBHOOK_SECRET`, at least 32 characters, in `.env`), compared in constant time. A timestamp
   further off than `PAYMENT_WEBHOOK_TOLERANCE_SECONDS` (default 300) is rejected. **Assumption to verify
   against a real provider's documentation:** every redelivery is signed anew.
2. **One transaction:** insert `event_id` (unique), settle, commit, then answer 200. A duplicate answers
   200 and changes nothing. A crash before the commit loses nothing: the redelivery is processed.
3. **Settling** uses the same function as the worker, locking the attempt and then the order. The worker
   that finds the attempt already settled discards its result.

## What an event does

| Attempt is | Event | Result | Stock |
|---|---|---|---|
| `pending`, `sent`, `needs_review` | succeeded | attempt `succeeded`, order `paid` | stays taken |
| `pending`, `sent`, `needs_review` | declined | attempt `declined`, order `payment_failed` | released |
| `succeeded` | succeeded | nothing | unchanged |
| `declined`, `voided` | declined | nothing | unchanged |
| `voided`, `declined` | succeeded | conflict; order `payment_conflict` | unchanged |
| `succeeded` | declined | conflict; order `payment_conflict` | unchanged (still taken) |
| any, amount differs | any | conflict; nothing settled | unchanged |

An unknown `reference` answers 404 and is logged.

## Conflicts

A conflict means the provider contradicts itself or us. It is logged as an error and stored in
`payment_conflicts`; the attempt keeps its earlier status, so the history stays true.

- The stock rule does not depend on how much is available: a conflict never takes or returns stock, and
  never touches another order.
- Admins list conflicts: order id, who created the order, amount, provider reference, void time, webhook
  time, what the provider claimed, and the current available quantity of each item.
- An admin closes a conflict with a note, after refunding or contacting the customer outside the system.
  There is no automatic refund. A conflict that holds its order is closed with a decision, continue or cancel
  ([ADR 0020](adr/0020-conflict-decisions.md)); a wrong amount is closed with a note only.
- Closing is written to an append-only `audit_log` (who, when, note) in the same transaction.
- **Shipping (not built yet) must refuse an order that is `payment_conflict` or has an open conflict.**
- There is no customer record yet, so "customer" is the user who created the order.

## Acceptance criteria

1. Wrong or missing signature, or an old timestamp: rejected, nothing changes.
2. The same event twice, one after the other and at the same moment: applied once.
3. A crash between storing the event and settling: the redelivery applies it.
4. A webhook settles a `needs_review` order.
5. Webhook and worker settle the same attempt at the same time: one result, stock changed at most once.
6. Void, then the product is sold to another order, then "succeeded" arrives: this order is
   `payment_conflict`, stock is unchanged, the other order is untouched, the conflict is listed.
7. "Declined" for a paid order, and a wrong amount: conflict.
8. Another company cannot see or close a conflict; a non-admin cannot either.

The fake provider gets a control to send signed webhooks, including duplicates.
