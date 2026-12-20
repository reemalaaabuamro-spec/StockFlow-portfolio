# ADR 0010: cursor pagination for the order list

Date: 2026-12-20. Status: accepted.

## Context

`GET /orders` returns a company's orders, newest first. The largest company in the benchmark data
has 500,000 orders. With offset pagination and no index on time, every page read and sorted all of
them; far pages sorted on disk.

## Decision

- Index `(organization_id, created_at, id)`, built with `CREATE INDEX CONCURRENTLY`.
- The client sends back `next_cursor`, which holds `created_at` and `id` of the last order it got,
  and the status filter. The query is `(created_at, id) < (:at, :id)`, newest first.
- `id` is needed because several orders can have the same `created_at`.
- The query asks for one row more than the page, to know whether `next_cursor` is null.
- The cursor is opaque (base64) and not signed: the company comes from the token.
- A cursor used with a different status filter is rejected (422).

## Alternatives

- Offset with the index: the first page is fast, but the database still walks and discards every
  skipped row ([before and after](../perf/index-orders-created-at.md)).
- A covering index: fewer table reads, same counting, bigger index. Not tried.
- A signed cursor: nothing to protect, because it cannot reach another company's rows.

## Consequences

- No jumping to page N and no total count. No screen needs either today.
- Far pages cost the same as the first ([measured](../perf/cursor-vs-offset.md)).
- One more index to maintain on inserts ([measured](../perf/index-write-cost.md)).
- The filter by a rare status is not helped by this index. Still open.

## Known limit: a late commit can be skipped

`created_at` is set when the transaction starts, the row becomes visible when it commits. If order A
starts before order B but commits after a client has read past A's time, the following pages never
show A. A new read from the first page does. Reproduced in `tests/test_order_list.py`
(`test_known_limit_...`).

- Accepted for a person browsing the list: refreshing shows the order.
- Not acceptable for a program that copies all orders (accounting, export). No such consumer exists.
  It needs its own design before one is added, for example:
  - reading again a safety window behind the last position and skipping ids already seen. This holds
    only if no order transaction can stay open longer than the window, which nothing enforces today;
  - a feed of events numbered in commit order. An outbox alone does not give that: a sequence number
    taken at insert time has the same problem.
