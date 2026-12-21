# ADR 0018: the dashboard, one endpoint, a count only where an index makes it cheap

Date: 2026-12-21. Status: accepted.

## Context

The home page (the order list) needs, above the list: what waits for a person, what is running low, a checklist for a
company that has just been created, and a greeting by name. Each number costs a statement on every page load, and an
admin's sidebar shows the open conflicts on every page. Measured by
[scripts/bench_dashboard.py](../../scripts/bench_dashboard.py) ([report](../perf/dashboard.md)) on a copy of the
benchmark database (giant company 500,000 orders; stock added by the script: 20,000 rows, about 15 % under 10 pieces).

## Decision

- **`GET /dashboard`**, no parameters, always the company of the token. It replaces `GET /orders/summary`, which it
  contains. It returns `needs_attention` (counts of `payment_review`, `shipping_review`, `payment_conflict`, and
  `open_conflicts`, admins only), `low_stock` (`below: 10`, `count`) and `get_started` (four booleans, or `null`).
- **Needs attention** = the three statuses of the partial index `ix_orders_org_status_rare` (ADR 0011). `payment_failed`
  is not in it: it is a final state and no person has to decide anything.
- **Tabs: All, Active, Shipped, Needs attention.** `GET /orders` takes several statuses (`?status=a&status=b`); the
  cursor remembers the set. Only Needs attention shows a count. Active (`payment_pending`, `paid`, `shipping_pending`) and
  Shipped have none: they have no index, a count would read every order of the company (hundreds of thousands) on every
  page load, and "Shipped: 487,213" changes nothing anyone does. `payment_failed` is only in All.
- **Low stock** = stock rows of live products with fewer than 10 pieces, one fixed number for every product.
- **Checklist** (admin and manager; none for an employee): has a warehouse, has a live product, has an order, and for an
  admin, has a teammate or an invitation. Ticked from the data, so doing a step anywhere ticks it. The team step is
  `null` for a manager, who cannot invite.
- **Name:** `users.name`, asked when registering and joining (migration 0017; existing users get the first part of their
  email, tidied). The top bar says "Good morning, Reem" (the first word, the part of the day by the browser's clock).

## Measurements (in one process, no HTTP, laptop: compare, do not quote)

| | giant | medium | small |
|---|---|---|---|
| `GET /dashboard`, p50 / p95 | 26.8 / 39.8 ms | 26.3 / 39.3 | 30.0 / 57.9 |
| its statements together | 11 ms | 9 | 7 |
| low stock count alone | 6.9 ms (3,053 rows of 20,000) | 2.6 | 1.2 |
| each `EXISTS` of the checklist | 0.5 ms | 0.6 | 0.7 |
| `GET /orders`, tab Active / Shipped / Needs attention | 15 / 14 / 20 ms | 15 / 18 / 25 | 16 / 28 / 14 |

The rest of the 27 ms is the request itself (a plain `GET /orders` page took 14-20 ms in the same setup).

- **A partial index on low stock** (`stock (organization_id) WHERE quantity < 10`) did not help: 6.9 ms without, 8.6 ms
  with it (giant company; medium 2.6 and 2.1, small 1.2 and 1.1, so no gain worth an index). Not added.
- **The first run found a bug of mine:** the checklist's "is there any order?" took 190-370 ms. `select(exists().where(...)).select_from(orders)`
  made the outer query read every order. Without the outer `FROM` it is 0.5 ms. The same mistake on products
  (18-37 ms) was found with it.

## Consequences

- An admin's sidebar asks `/dashboard` on each page it shows (its cache is shared with the home page, which refetches when
  it is opened): about 27 ms of work per navigation. Fine now; a lighter endpoint for the badge alone is the first thing
  to do if it is not.
- Low stock counts a row of `stock`, so a product that was never received is not counted, and a product in two warehouses
  counts twice. The same threshold for a pallet of nails and for a forklift is wrong. **Known limit**, written in the README;
  next step: a threshold per product.
- **A closed conflict keeps counting.** Closing a payment conflict does not change its order (ADR 0008), so an order
  in `payment_conflict` stays in Needs attention for good, although nobody can act on it any more (found in the demo
  data: one order, its conflict closed with a note). Counting only orders with an open conflict was refused: the card
  would then disagree with the Needs attention tab, which filters by status. **Known limit**, in the README. Next step,
  its own milestone: Continue or Cancel when closing, locking the attempt, then the order, as the webhook does (ADR
  0008), and a conditional update (`WHERE status = 'payment_conflict'`): if a webhook changed the order first, Continue
  gets a 409 instead of deciding on a status that is no longer there.
- The Stock page could not add a warehouse or receive stock, so the checklist's first step led nowhere: the page now has
  both (admin and manager). The server always checked the role; the page only hides the forms.

## Revisit when

A company has so many stock rows that the low stock count is slow (repeat the benchmark), or someone needs a count for Active.
