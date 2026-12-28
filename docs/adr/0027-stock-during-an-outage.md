# ADR 0027: reserved stock waits for the payment provider, however long that takes

Date: 2026-12-28. Status: accepted. Adds to [ADR 0007](0007-payments.md).

## Problem

An unpaid order holds stock. Two cases already had an answer:

| after 30 minutes | what happens |
|---|---|
| the charge was certainly never executed | the attempt is voided at the provider, then the stock goes back, once |
| the charge may have been executed | the stock stays reserved and a person decides |

The third had none: while the provider is down, the circuit breaker stops every call, and the void is a call too. A
three-hour outage holds the stock for three hours, not for thirty minutes.

## Decision

Keep it reserved. Stock is given back only after the provider confirms that the charge is void, never on the clock alone.

## Alternative

Give it back after the deadline without asking. The units could be sold to someone else during the outage. But we would
be guessing: if a charge did go through, two customers have paid for one unit, and one has to be refunded and disappointed. A lost
sale costs less than that, and new orders are refused during the pause anyway, so few could use the freed stock.

## Expiry and payment at the same moment

Both lock the attempt row, so one of them is first. If the payment is first, there is nothing left to expire. If the void
is first and a success still arrives, stock does not move: it is recorded as a conflict and an admin decides
([ADR 0008](0008-payment-webhooks.md), [ADR 0020](0020-conflict-decisions.md)).

## Known limit

There is no list of what an outage is holding. `GET /metrics` shows how many payments wait and for how long
([ADR 0026](0026-observability.md)).

## Evidence

`tests/test_payment_outage.py::test_an_outage_longer_than_the_deadline_keeps_the_stock_until_the_provider_confirms`,
`tests/test_webhooks.py::test_workers_and_webhooks_racing_release_stock_exactly_once`.
