# ADR 0011: partial index for the rare order statuses

Date: 2026-12-20. Status: accepted.

## Context

`GET /orders?status=payment_conflict` scanned the whole orders table (about 150 ms for the largest
company with one user). These screens are about customers' money. Common statuses were already fast
(10-14 ms) through the list index.

## Decision

`(organization_id, status, created_at, id)` only `WHERE status IN ('payment_conflict',
'payment_review', 'shipping_review')`, built with `CREATE INDEX CONCURRENTLY`
([measurements](../perf/status-index.md)).

## Alternatives

- Composite on all statuses: same speed for conflicts, a little faster for common statuses,
  50 MB against 0.1 MB, more WAL per status change.
- No index: the conflict screen stays slow and would likely get worse under load.

## Cost: no more HOT updates on status changes

A column in an index, or in a partial index's condition, counts as indexed. Status changes went from
95 % HOT to 0 %, and from about 175 to 365 WAL bytes per change. This is the larger cost, and the
composite index pays it too. Measured with one client on newly inserted orders.

## Watch

- The application sends the status as a parameter. With a generic plan PostgreSQL could not use a
  partial index. Mixing rare and common statuses on one connection did not trigger that in two
  sequences tried, which does not prove it cannot happen. Sign: a rare-status page suddenly slow.

## Revisit when

- A common status filter becomes slow for large companies: add it to the condition, or go composite.
- Status changes become frequent enough that the lost HOT updates show (table and index bloat, WAL).
  Dropping the index is then an option. `GET /payment-conflicts` would cover payment conflicts only,
  not `payment_review` or `shipping_review`, which would be slow again.
