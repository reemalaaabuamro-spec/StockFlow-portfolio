# StockFlow

[![CI](https://github.com/reemalaaabuamro-spec/StockFlow-portfolio/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/reemalaaabuamro-spec/StockFlow-portfolio/actions/workflows/ci.yml)
[![Dependencies](https://github.com/reemalaaabuamro-spec/StockFlow-portfolio/actions/workflows/audit.yml/badge.svg?branch=master)](https://github.com/reemalaaabuamro-spec/StockFlow-portfolio/actions/workflows/audit.yml)

A web application that lets several companies, each seeing only its own data, run their catalog and warehouses,
take orders, load product files, and pay and ship through simulated providers. A learning and portfolio
project: the point is to stay correct when requests collide, processes die and data grows, and to show
the evidence.

**[Live demo](https://stockflow-demo-zkta.onrender.com)**: sign in as `admin@noor.example.com` with `demo-pass-123`,
or create a company of your own (no email is sent there, so it works at once). The demo sleeps when nobody visits:
the first page can take a minute, and everything entered is erased when it starts again.

**Stack:** Python, FastAPI, PostgreSQL, SQLAlchemy, Alembic, pytest, Locust, Docker Compose, GitHub
Actions. A modular monolith with one database; queues are tables in it. A web page in React and
TypeScript (Vite, TanStack Query, Tailwind CSS) uses the same API as any other client.

![The orders of a demo company on a board, one column for each stage, with what needs attention above it](docs/images/orders.png)

| | |
|---|---|
| ![An order and the steps it went through](docs/images/order.png) | ![A payment conflict waiting for an admin's decision](docs/images/conflict.png) |
| ![The stock of a warehouse](docs/images/stock.png) | ![The members of a company and their roles](docs/images/team.png) |

## What it does

- **Orders:** choose products, pay, ship and notify the customer; each order shows the steps it went through.
- **Stock:** several warehouses, receiving goods, the history of every change, a low stock count.
- **Catalog:** products with search, suppliers, and CSV import with progress and a file of the rejected rows.
- **Payment conflicts:** when the provider contradicts itself, an admin decides to continue or cancel the order.
- **Team:** admin, manager and employee roles; invitations; changing a role or removing a member.
- **Assistant:** what may run out next week, calculated from stock and sales. With an API key there is also a chat with an
  AI; it can only read, and only the company of the person who asks ([how](docs/adr/0030-a-conversation-with-the-assistant.md)).
- **Accounts:** confirmed email addresses, password reset, several companies per person, logging out on every device.

## What it guarantees, and where to see it

- 100 simultaneous orders for 10 units sell exactly 10.
- A retried order with the same `Idempotency-Key` creates nothing new.
- Killed workers, provider timeouts and repeated webhooks do not charge, ship or notify twice.
  A contradiction from a provider goes to a person instead of moving stock.
- An interrupted CSV import resumes without duplicates.
- One company cannot read or change another's data; [every endpoint is checked](docs/security.md).
- Logging out, removing a member or resetting a password ends the session itself, not only the cookie.

## Architecture

```mermaid
flowchart LR
    client([Client]) -->|HTTP + JWT| api[API<br/>FastAPI]
    api --> db[(PostgreSQL<br/>data and job queues)]
    api -->|uploaded CSV| files[(files)]
    imports[import worker] --> db
    imports --> files
    payments[payment worker] --> db
    shipping[shipping and<br/>notification worker] --> db
    payments -->|charge, status, void| fake[fake providers]
    shipping -->|create, look up, notify| fake
    fake -->|signed webhook| api
```

## Data model

Every business table carries `organization_id`, and references between them are composite, so the
database itself rejects a row that mixes two companies. Main tables and keys:

```mermaid
erDiagram
    organizations ||--o{ memberships : has
    users ||--o{ memberships : has
    organizations ||--o{ products : owns
    organizations ||--o{ suppliers : owns
    suppliers |o--o{ products : supplies
    organizations ||--o{ warehouses : owns
    warehouses ||--o{ stock : holds
    products ||--o{ stock : "stored as"
    stock ||--o{ stock_movements : "explained by"
    warehouses ||--o{ orders : fulfils
    users ||--o{ orders : places
    orders ||--|{ order_items : contains
    products ||--o{ order_items : "bought as"
    orders ||--o{ payment_attempts : "paid by"
    payment_attempts ||--o{ payment_conflicts : "disputed in"
    orders ||--o{ shipments : "shipped by"
    orders ||--o{ outbox : announces
    organizations ||--o{ import_jobs : runs
    import_jobs ||--o{ import_errors : rejects
    organizations ||--o{ idempotency_keys : remembers
    organizations ||--o{ audit_log : records
    organizations ||--o{ invitations : invites
```

Also: `import_seen_skus` (duplicates within one import), `webhook_events` (replays), `payment_circuit`
(pause while a provider is down), `attempt_counts` (limits on sign-in and emails), `ended_tokens` (sessions
someone logged out of).

## Try it locally

Needs only Docker.

```
docker compose up
```

Open the web page at **http://127.0.0.1:5173** (not `localhost`: the API allows exactly this origin) and sign
in with one of the demo accounts in the table below. With the demo data, the top bar can switch between the
two companies, to show that each sees only its own data. (**Companies** next to it is for one person who works in
several.)

You can also create your own company from the login page. A new account must confirm its email address
before it can sign in, and the application sends its emails to **Mailpit**, a small mail server that only
catches them: open **http://127.0.0.1:8025**, open the message, click the link and enter your password. The demo accounts are
confirmed already. Invitations (the **Team** page) are emailed the same way, and their link is also shown once,
to copy. Mailpit is for development: nothing leaves this computer, and it has no login. For real mail put
`STOCKFLOW_SMTP_HOST`, `STOCKFLOW_SMTP_PORT`, `STOCKFLOW_SMTP_STARTTLS`, `STOCKFLOW_SMTP_USER`,
`STOCKFLOW_SMTP_PASSWORD` and `STOCKFLOW_MAIL_FROM` in `.env` (which Git ignores). Without a mail server,
registering and asking for a new confirmation email answer 503: nobody is confirmed automatically.

The same behind HTTPS, on <https://localhost> (Caddy signs the certificate itself, so the browser warns):

```
docker compose -f compose.yaml -f compose.https.yaml up --build
```

To work on the web page with live reload (Node 24):

```
docker compose stop web
cd frontend
npm ci
npm run dev        # the same address
npm test
```

Open http://127.0.0.1:8000/docs, call `POST /auth/login`, press **Authorize** with the token. (The web page itself
uses an HttpOnly cookie and never sees a token: [ADR 0019](docs/adr/0019-session-cookie.md).)
The API description is also in [docs/openapi.json](docs/openapi.json).

| company | users (password `demo-pass-123`) |
|---|---|
| Noor | `admin@noor.example.com`, `manager@noor.example.com`, `employee@noor.example.com` |
| Quds | `admin@quds.example.com`, `manager@quds.example.com`, `employee@quds.example.com` |

To place an order as Noor: `POST /orders` with an `Idempotency-Key` header, `warehouse_id` 1, a product
id from `GET /products` and `payment_token` `tok_ok`. `GET /orders/{id}` goes from `payment_pending`
to `shipped`. Other tokens make the fake provider misbehave: `tok_decline`, `tok_503`, `tok_503_once`,
`tok_timeout_no_charge`, `tok_charge_then_timeout`, `tok_charge_then_503`.

| | command |
|---|---|
| start in the background | `docker compose up --detach --wait` |
| end-to-end check | `python scripts/smoke.py` (needs `httpx`) |
| logs, one JSON object per line | `docker compose logs -f api payment-worker` |
| everything about one request | `docker compose logs --no-log-prefix \| grep <request id>` ([how](docs/adr/0026-observability.md)) |
| stop, keep the data | `docker compose down` |
| reset everything, data and secrets | `docker compose down --volumes` |

Secrets are generated on the first start and kept in a volume. For a real installation set
`STOCKFLOW_SECRET_KEY`, `STOCKFLOW_WEBHOOK_SECRET`, `STOCKFLOW_DATABASE_URL` and `SEED_DEMO=false`:
the demo password is public. If port 8000 is taken, set `STOCKFLOW_PORT`.

On Windows with little memory, limit Docker's virtual machine in `%USERPROFILE%\.wslconfig`
(`[wsl2]`, `memory=3GB`).

## Tests

```
docker compose run --rm tests
```

Concurrency, recovery after killed workers, provider failures, access for every endpoint, hostile
input, secrets. The tests use their own database (`stockflow_test`) and erase it. At the end of 2026 there are 538
for the backend and 111 for the web page (`npm test`).

On every push, [CI](.github/workflows/ci.yml) checks the code with Ruff and Oxlint, runs both, starts the whole stack and places an order, restores a
backup into an empty installation, repeats the start behind HTTPS, runs the demo image with the memory of a free host,
and scans the whole Git history for secrets. Dependencies are checked for known vulnerabilities every week. The
[demo](docs/deploy.md) is updated from `master` when these checks pass.

159 protections were removed on purpose, one at a time, to see that a test fails
([how it went](docs/security.md)).

## Performance

About 1 million orders, one company with 500,000. One 2-core laptop runs the API, the database and the
load generator, so these compare versions; they are **not capacity figures**. Ms, p95.

| order list | before | after | details |
|---|---|---|---|
| first page, largest company, 1 user | 219-350 | 8-14 | [index](docs/perf/index-orders-created-at.md) |
| after 400,000 orders, 1 user | 105-301 (offset) | 9-11 (cursor) | [cursor](docs/perf/cursor-vs-offset.md) |
| rare status filter, 1 user | 149-158 | 7-8 | [partial index](docs/perf/status-index.md) |
| first page, largest company, 10 users | 350-840 | 14-86 | [10 users](docs/perf/ten-users-before-after.md) |
| highest requests per second (no think time) | 15-20 | 132-172 | [stress](docs/perf/stress-before-after.md) |

[Blocking, threads and async](docs/perf/async-vs-sync.md) compares the ways to wait for a slow service, and why the
endpoints here are plain `def`.

The first two rows were measured on flawed data (see Lessons); they do not filter by status.
"10 users" and "stress" were measured on the corrected data, with all changes together.
Costs: [the list index on writes](docs/perf/index-write-cost.md); the status index ends HOT updates of
status changes ([ADR 0011](docs/adr/0011-status-filter-index.md)).

The benchmarks are separate from Docker and run on the computer itself:
`pip install -r requirements-bench.txt`, `python -m scripts.bench_seed --scale 1` (creates
`<database>_bench`, about 500 MB), then `scripts/bench_*.py`; each file says what it does.

## Decisions

| ADR | |
|---|---|
| [0001](docs/adr/0001-modular-monolith.md) | Modular monolith |
| [0002](docs/adr/0002-tenant-isolation.md) | Tenant isolation |
| [0003](docs/adr/0003-product-soft-delete.md) | Soft delete for products |
| [0004](docs/adr/0004-stock-reservation.md) | Reserving stock with an atomic `UPDATE` |
| [0005](docs/adr/0005-order-idempotency.md) | `Idempotency-Key` for orders |
| [0006](docs/adr/0006-csv-import.md) | CSV import: batches, a database queue, a lease |
| [0007](docs/adr/0007-payments.md) | Payments through a worker, never retried blindly |
| [0008](docs/adr/0008-payment-webhooks.md) | Payment webhooks |
| [0009](docs/adr/0009-shipping.md) | Shipping and notifications |
| [0010](docs/adr/0010-order-list-pagination.md) | Cursor pagination |
| [0011](docs/adr/0011-status-filter-index.md) | Partial index for rare statuses |
| [0012](docs/adr/0012-tenant-isolation-in-the-application.md) | Isolation in the application, not Row Level Security |
| [0013](docs/adr/0013-invitations.md) | Joining a company by invitation |
| [0014](docs/adr/0014-suppliers.md) | Suppliers, an optional link, soft delete |
| [0015](docs/adr/0015-product-search.md) | Product search without an index |
| [0016](docs/adr/0016-email-confirmation.md) | Confirming email addresses |
| [0017](docs/adr/0017-stock-movement-history.md) | Stock movement history: two indexes, a custom plan for one query |
| [0018](docs/adr/0018-dashboard.md) | The dashboard: one endpoint, counts only where an index makes them cheap |
| [0019](docs/adr/0019-session-cookie.md) | The browser's session: an HttpOnly cookie, Origin checked, one account per tab |
| [0020](docs/adr/0020-conflict-decisions.md) | Closing a payment conflict continues or cancels its order |
| [0021](docs/adr/0021-attempt-limits.md) | Limits on sign-in attempts and emails, counted in the database |
| [0022](docs/adr/0022-password-reset.md) | A forgotten password, and ending every session |
| [0023](docs/adr/0023-members.md) | Changing roles and removing members, never the last admin |
| [0024](docs/adr/0024-several-companies.md) | One person in several companies, one token for each |
| [0025](docs/adr/0025-ending-sessions.md) | Logging out ends the token, here or on every device |
| [0026](docs/adr/0026-observability.md) | Following one request through the workers, JSON logs, metrics |
| [0027](docs/adr/0027-stock-during-an-outage.md) | Reserved stock waits for the payment provider, however long |
| [0028](docs/adr/0028-assistant.md) | An assistant that explains numbers and cannot do anything else |
| [0029](docs/adr/0029-any-provider-for-the-assistant.md) | The assistant works with any provider, also a free one |
| [0030](docs/adr/0030-a-conversation-with-the-assistant.md) | A conversation with the assistant, open to every visitor |

Incident report: [a burst of orders froze the API](docs/incidents/0001-connection-pool-starvation.md).

## Known limits

- **Emails are sent by the API process itself, after the answer**, and tried three times within seconds. If the
  process stops in between or the mail server is away for longer, the email is lost (the person asks again with
  "Resend email"). Bounces are not handled. Only Mailpit was tried; real mail would also need SPF and DKIM.
- An invitation shows the company name its registrant typed (on one line, plain text).
- **Product search has no index.** It looks inside the name and the SKU with `ILIKE`. On the largest benchmark
  company (20,000 products) the worst case, a word that matches nothing, took about 20 ms in the database; most
  companies are far smaller ([ADR 0015](docs/adr/0015-product-search.md)). The new order form
  searches the same way; the stock page has no search.
- **The stock history asks for one product or one warehouse, never both, and never the whole company.** A
  warehouse with a very long history is the weakest case. That query tells PostgreSQL to plan it for its values
  (`SET LOCAL plan_cache_mode`), because a generic plan made it 25-30x slower; turning prepared statements off for
  the whole API was measured and made `POST /orders` about 9 % slower, so it was not kept
  ([ADR 0017](docs/adr/0017-stock-movement-history.md)).
- **Low stock means fewer than 10 pieces in one warehouse, for every product.** A product that was never received is
  not counted. Next step: a threshold per product ([ADR 0018](docs/adr/0018-dashboard.md)). The Active and Shipped
  tabs of the order list show no count, on purpose: counting them would read every order of the company.
- **One account and one company per browser.** The session is one cookie for every tab: signing in or switching the
  company in one tab moves the others to it (each says so). The session ends after its hour, also while working.
  `/docs` with **Authorize** in a browser also signed in to the page sends both and is refused (400): use another
  browser profile ([ADR 0019](docs/adr/0019-session-cookie.md)).
- What the security measures do not cover: the end of [docs/security.md](docs/security.md).
- A program that walks the list with the cursor can miss an order that was committed late
  ([ADR 0010](docs/adr/0010-order-list-pagination.md)).
- **A refresh during an order with an unknown outcome can create a duplicate.** When no answer arrives, the
  web page keeps the order's `Idempotency-Key` in memory and repeats it. Reloading or closing the page loses
  the key; the browser warns first, but ordering the same thing again then makes a second order. Check the
  order list before reordering.
- The web page cannot list past CSV imports, because the API has no such endpoint. An import is reachable
  only by its address (`/import?job=3`).
- Logs, request ids and metrics exist, but nothing collects them or sends an alert
  ([ADR 0026](docs/adr/0026-observability.md)). Backups are made by hand ([how](docs/backup.md)). Only the
  [demo](docs/deploy.md) is online, not a real installation.
- An unpaid reservation ends after 30 minutes, but only when the payment provider confirms that nothing was charged. While
  the provider is down it waits, on purpose ([ADR 0027](docs/adr/0027-stock-during-an-outage.md)).
- Payments and shipping are simulated. All data is synthetic.

## Lessons

**The benchmark data was wrong, and the numbers looked fine.** The generator was meant to mix order
statuses at random. It used `ORDER BY random()` next to `random() AS r` in one `SELECT`, which
PostgreSQL treats as the same value: orders came out sorted by `r`, and `r` picks the status. So each
status sat in its own period, and every payment conflict was among the newest orders.

It showed when a query with no suitable index found 51 rare orders by reading 7 pages. An earlier hint
was missed: `pg_stats` reported a correlation of 0.55 for `status`. Measurements that filter by status
were thrown away. The generator now draws the status after shuffling and stops if the newest orders
do not look like all the orders. Since then: compare the data with what you expect **before** measuring
on it.

**A hang is not always too little of something.** See the incident report.

## How I used AI

I built this with Claude Code as a mentor and pair programmer. Claude wrote most of the code, the tests
and the measurement scripts. For the major parts of the core (orders, payments, shipping, imports, performance)
it explained the problem first, I proposed a design, it challenged the design, and we implemented what we agreed on.

The later parts went differently: attempt limits, password reset, members, several companies per person, ending
sessions, logs and metrics, and the assistant (ADR 0021 to 0026, 0028 to 0030). I decided that they should be built, Claude designed
and wrote them and explained them to me, and I approved the result. In ADR 0027 the choice was mine: Claude set out two
options, and I kept the stock reserved during an outage.

The look came last. Claude drew three directions; I chose the embroidery and had it combined with the order tickets of another.

I also used Claude in a separate chat to learn concepts I had not met before and to prepare my answers
to design questions. Many of my proposals took shape in those conversations, so the reasoning is mine
to defend, but it was not formed alone.

Some decisions from that process:

- **Soft delete for products**, so an old order keeps its product, with SKUs unique only among live
  products ([ADR 0003](docs/adr/0003-product-soft-delete.md)).
- **Cursor pagination** on `(created_at, id)`: the `id` settles orders with the same time. Questioned
  about it, we found that a late commit can be skipped, and wrote that down with a test
  ([ADR 0010](docs/adr/0010-order-list-pagination.md)).
- **A partial index** for the rare statuses, chosen over a composite one after measuring both. I had
  suspected that either would cost the HOT updates, and both did
  ([ADR 0011](docs/adr/0011-status-filter-index.md)).
- **A shipping outage must not stop sales.** A paid order waits for shipping instead of failing. Claude
  pointed out that sharing the payment circuit breaker would break this rule, so shipping got its own
  ([ADR 0009](docs/adr/0009-shipping.md)).

Mistakes we found, in code that had passed its tests or looked right:

- An HTTP 503 to a status or lookup question used up a retry, so an outage alone could push an order to
  manual review. It came out while I was reasoning about a failure scenario; a failing test was written
  first, then the fix, in both shipping and payments.
- The data generator Claude wrote sorted order statuses by time. An implausibly fast query gave it away
  (see Lessons).

How we checked: tests for failures and races, mutation checks (break a protection on purpose and a test
must fail), and before/after measurements run alternately in one session. AI output was not trusted
without one of these. The commits carry a `Co-Authored-By` line.

## Without Docker (development)

Needs Python 3.12+ and PostgreSQL.

1. `python -m venv .venv`, then `.venv\Scripts\python -m pip install -r requirements.txt`
2. Create two empty databases, `stockflow` and `stockflow_test`.
3. Copy `.env.example` to `.env` and fill it in.
4. `.venv\Scripts\alembic upgrade head` (also after pulling new code)
5. `.venv\Scripts\uvicorn app.main:app --reload`

Orders and imports need their processes, each in its own terminal:
`python -m app.payments.fake_provider`, `python -m app.payments.worker`,
`python -m app.shipping.worker`, `python -m app.imports.worker`.
Tests: `.venv\Scripts\python -m pytest`. A kill-the-workers demonstration:
`python -m scripts.demo_milestone3` (erases the `_test` database).

## License

[MIT](LICENSE)
