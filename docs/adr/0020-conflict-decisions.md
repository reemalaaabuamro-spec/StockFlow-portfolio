# ADR 0020: closing a payment conflict continues or cancels its order

Date: 2026-12-22. Status: accepted.

## Context

Two kinds of payment conflict set their order to `payment_conflict` (ADR 0008): the provider reports success for a
payment we failed (`succeeded_after_failure`), or a decline for a payment we recorded as paid
(`declined_after_success`). Closing the conflict only wrote a note, so the order stayed held for good: never shipped,
never failed, counted under "Needs attention" although nobody could act on it (ADR 0018, a Known limit).

The two kinds leave the stock in opposite states. After a failure the stock was given back, and may have been sold
since. After a success the stock is taken, and the goods may already be at the shipping provider.

## Decision

`POST /payment-conflicts/{id}/close` takes `{note, decision}`. `decision` is `continue` or `cancel`: required for a
conflict that holds its order, refused (422) for a wrong amount, which never moved its order.

| Reason | Continue | Cancel |
|---|---|---|
| `succeeded_after_failure` | stock taken again (409 if there is not enough, nothing changes), order `paid`, shipment queued | order `payment_failed`, stock untouched |
| `declined_after_success` | order back to where its shipment is: `pending` → `paid`, `sent` → `shipping_pending`, `needs_review` → `shipping_review`, `created` → `shipped` | only while the shipment is `pending`: stock given back, shipment `cancelled`, order `payment_failed` |

- **Cancel once the goods may have left is refused (409).** `sent` or `created`: they may be at the provider.
  `needs_review`: nobody knows yet, so the message says to resolve the shipping review first. Allowing it would let
  goods arrive unpaid while the system says the stock is back; a note cannot repair that.
- **The shipment gets a status of its own, `cancelled`.** The shipping worker reads the shipment, not the order. A
  `pending` shipment of a failed order with no open conflict would be sent on the worker's next round.
- **Locks, in the order every other writer uses:** the payment attempt (as the webhook and the payment worker do),
  then the shipment (as the shipping worker does, before the order), then the order, then the stock. The conflict is
  read after the attempt lock, so a second admin waits there and then sees it closed (409).
- **The order is moved by a conditional update** (`WHERE status = 'payment_conflict'`). If it changed meanwhile,
  nothing is decided on a status that is no longer there (409). It does not rely on the lock above being taken.
- **Another open conflict on the same order: 409**, naming it. Two open questions about one payment are answered one
  at a time.
- **The 24-hour shipping limit restarts on Continue** for a `pending` shipment (`queued_at`, as the shipment retry
  does). The hold was not the shipment's fault; without this, a conflict held for a day sends it straight to review.
- **Conflicts closed before this change** (their order still `payment_conflict`, no decision): they may be decided
  once, with the same request and the same conditional update. The audit row is `payment_conflict.decided`, so the
  original closing stays as it was written.
- `payment_conflicts.decision` stores the choice (`continue`, `cancel` or NULL) and the list shows it. The audit
  log keeps who and when, in the same transaction as everything else.
- The page shows two buttons, each with what it does to the stock and the shipment. Cancel is off, with the reason,
  when the shipment is no longer `pending`; the server refuses it anyway.

- **Added 2026-12-24.** The provider repeating a decided answer under a new event id changes nothing (`already
  decided`, logged): there is one conflict per reason, so holding the order again would leave nothing to close.
  Continue announces goods that shipped during the hold. Closing a wrong amount restarts the shipping limit too.

## Alternatives refused

- **Leave it a Known limit and fix the data by hand.** The demo data already had such an order; a real company would
  collect them.
- **Cancel by hand later, through another endpoint.** The order would be released by closing and cancelled by a
  second step: between them it is shippable.
- **Always allow Cancel and note the risk.** See above: the stock would be wrong and stay wrong.
- **Lock the order before the shipment.** The shipping worker locks the shipment and then the order; the opposite
  order deadlocks with it.

## Consequences

- The attempt keeps its status (`voided`, `succeeded`): the history stays true, the decision is on the conflict.
- There is still no refund: Cancel after a late success assumes the admin refunded the payment in the provider's
  dashboard, as the note says.

## Evidence

`tests/test_conflict_decisions.py` (15 tests, 13 functions): each reason with each decision; Continue without the stock (409,
nothing changes, the conflict stays open); Cancel refused for a `sent`, `created` or `needs_review` shipment; the
shipping worker ships after Continue (also after a two-day hold) and never after Cancel; the 422 cases; another open
conflict first; a conflict closed before this change decided once, and refused once its order moved on; ten admins
deciding at once (Continue and Cancel mixed): one 200, nine 409, the stock moved at most once; ten admins closing a
wrong amount at once: one closing; the shipping worker holding the shipment while a decision waits: no deadlock, and
the decision uses what the worker recorded.

Mutation checks (each break made in a copy of `app/`, the tests run against it):

| Break | Caught by |
|---|---|
| order update not conditional | the old closed conflict whose order moved on |
| no closed check | closing a wrong amount twice |
| no attempt lock | ten admins closing a wrong amount at once |
| Continue without enough stock goes on / does not take the stock | the two Continue tests |
| shipment stays `pending` after Cancel / stock not given back | the Cancel test (the worker would ship it) |
| Cancel allowed for `created` / for `needs_review` | the goods-may-have-left tests |
| order locked before the shipment | the worker test (deadlock) |
| shipment read without its lock | the worker test |
| other open conflicts ignored | another open conflict first |
| shipping limit not restarted | the two-day hold |
| decision not required / not stored | the 422 test / the Continue test |

Two checks were found redundant by surviving mutants and removed, not kept as dead code: a second test of the order's
status on the late path (the conditional update already refuses it), and on the page a guard against Enter, which a
`textarea` never turns into a submit.
