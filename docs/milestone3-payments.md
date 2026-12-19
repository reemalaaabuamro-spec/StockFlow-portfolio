# Milestone 3 — Payments that survive failures

Status: **agreed**.

## Problem

Payment is an external call that can succeed, be declined, or give no answer. No answer does not
mean failure: the money may have been taken. A crash of our own process has the same effect.

## Agreed design

- `POST /orders` reserves stock and writes the order and a payment attempt in **one transaction**, then
  returns `payment_pending`. It never calls the provider.
- A worker calls the provider, **outside any database transaction**: short transaction to claim and mark,
  the call, short transaction to record the result.
- Normal processing and recovery are the same worker code. Jobs are claimed with `FOR UPDATE SKIP LOCKED`
  and a lease; a claim number (fencing token) stops an old worker from writing a result.
- Every attempt has its own reference, which the provider uses for idempotency.
- The client polls `GET /orders/{id}`.

## Provider contract (simulated)

| Operation | Answers |
|---|---|
| `charge(ref, amount, payment_token)` | succeeded, declined, or no answer. Same `ref` never charges twice. |
| `status(ref)` | succeeded, declined, processing, voided, not found |
| `void(ref)` | voided (every later `charge(ref)` is rejected), or "already succeeded" |

Without a `void` that blocks late charges, "not found" could never safely become "failed".

## States

Order: `payment_pending`, `paid`, `payment_failed`, `payment_review`.

Payment attempt: `pending` (nobody has called the provider), `sent` (a call **may** have reached it),
`succeeded`, `declined`, `voided`, `needs_review`.

`pending` and `sent` must be different: a `pending` attempt is safe to charge; a `sent` one must be
checked first. The worker commits `sent` immediately before calling `charge`.

| Attempt | Event | Attempt becomes | Order becomes | Stock |
|---|---|---|---|---|
| (new) | `POST /orders` | `pending` | `payment_pending` | reserved |
| `pending` | worker claims it | `sent`, then `charge` | `payment_pending` | reserved |
| `sent` | succeeded | `succeeded` | `paid` | stays taken |
| `sent` | declined | `declined` | `payment_failed` | released |
| `sent` | charge answers 503, or we never connected | `pending` (charge again after backoff) | `payment_pending` | reserved |
| `pending` | older than the deadline, `void` confirmed | `voided` (or `succeeded` if void says so) | `payment_failed` (or `paid`) | released (or taken) |
| `sent` | no answer, or worker died | `sent` (retry later) | `payment_pending` | reserved |
| `sent` (on retry) | `status` = succeeded / declined | as above | as above | as above |
| `sent` (on retry) | `status` = processing | `sent` | `payment_pending` | reserved |
| `sent` (on retry) | `status` = not found, `void` confirmed | `voided` | `payment_failed` | released |
| `sent` (on retry) | `void` says already succeeded | `succeeded` | `paid` | stays taken |
| `sent` | retry limit or deadline reached | `needs_review` | `payment_review` | reserved |
| `needs_review` | admin resolves as paid, `status` = succeeded | `succeeded` | `paid` | stays taken |
| `needs_review` | admin resolves as failed, `void` confirmed | `voided` | `payment_failed` | released |

`succeeded`, `declined` and `voided` are final.

## Rules

1. Stock is released in the same transaction that makes the order `payment_failed`, through
   `inventory`, with a `release` stock movement. So it happens exactly once.
2. A `sent` attempt never calls `charge` again: it asks `status`, and voids if the reference is unknown.
   Only an explicit "not executed" answer to `charge` (503, or no connection) puts it back to `pending`.
   The reference is sent as the idempotency key, so even a wrong 503 cannot charge twice. The time
   limit counts from the first send.
3. Fencing protects our database, not the provider. A stalled worker that wakes up and calls `charge`
   after the reference was voided is stopped by the provider.
4. A declined payment ends the order. Trying another card means a new order.
5. No card data: the request carries a fake `payment_token` (part of the idempotency request hash).
   The amount is computed from `order_items`.

## Proposed values

| Setting | Value | Reason |
|---|---|---|
| Provider call timeout | 10 s | the slow case in the scenario |
| Lease | 120 s | far longer than `status` + `void` both timing out; the margin costs little |
| Delay between retries | 5 s, doubling, max 5 min, with random jitter (50-100 %) | do not hammer a provider that is down, and do not return all at once |
| Move to review after | 8 tries or 30 minutes | only for doubt (`sent`); calls that were not executed do not use up tries |

No heartbeat: one claim covers at most two calls (20 s), well inside the lease. Imports need one because
a job runs much longer than its lease.

## Acceptance criteria

Each is an automated test against a fake provider that keeps its own ledger of charges.

1. With the provider delayed 10 s, `POST /orders` answers `payment_pending` in under 1 s.
2. Success ends `paid`. Decline ends `payment_failed` with stock back to its earlier value.
3. Charge taken but answer lost: ends `paid`, exactly one charge in the ledger.
4. Request never arrived: the reference is voided, then `payment_failed`, stock released once;
   a late `charge` with that reference is rejected.
5. Worker killed (a) after committing `sent`, before the call, and (b) after the call, before recording:
   a second worker finishes; at most one charge per order.
6. A worker that lost its lease cannot write a result.
7. Provider down for a long time, then back: no order goes to review, every order is paid once.
   Only real doubt (timeouts past the limit) reaches `payment_review`.
8. While a provider call hangs, another order for the same product still completes.
9. Repeating `POST /orders` with the same `Idempotency-Key` creates no second attempt.
10. Another company gets 404 on the order and cannot resolve it; an employee cannot resolve.
11. **Demo (from the project guide):** the payment succeeds but the answer times out, and the worker
    process is killed in the middle. A second worker finishes: one charge, stock taken once, order `paid`.
12. After a mixed run of faults: every `paid` order has exactly one successful charge, no other order has
    one, and stock equals the initial amount minus the items of orders that are not `payment_failed`.

## Provider outage (circuit breaker)

State is one row in `payment_circuit`, shared by the API and all workers.

- 5 calls in a row without a usable answer (503, no connection, timeout) open the circuit and log one alert.
- While open: no provider calls; `POST /orders` answers 503 with `Retry-After` and reserves nothing
  (an idempotent replay is still answered). Every 30 s one worker sends one probe.
- When the pause ends the API accepts orders again, so there is always something to probe.
- A not-executed (503) call or a failed probe does not use up the attempt's tries. This includes a 503 to a
  `status` or `void` question: we learned nothing, so the attempt stays `sent` and is asked again. The
  30-minute limit still applies.
- On recovery the backlog is rescheduled randomly over 60 s.
- A `pending` attempt older than 30 minutes is voided, never sent to manual review. Its stock stays held
  until the provider is back to confirm the void.

## Fake provider

A small separate HTTP service with its own ledger, so it survives a killed worker and timeouts are real.
Tests control it in two ways:

- per order, by `payment_token`: success, decline, timeout without charging, charge then timeout before
  answering, 503;
- globally, by a control endpoint: make `status` or `void` answer "processing" or 503.

## Out of scope

Refunds, order cancellation by the customer, partial payment, webhooks from the provider.

## Migration

Existing orders are `confirmed` (synthetic data); they become `paid`, with no payment attempt.
