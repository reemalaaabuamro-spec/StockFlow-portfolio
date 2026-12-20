# StockFlow

Stock and orders for many companies in one system (learning project). Design: [docs/design.md](docs/design.md).

## Run with Docker (one command)

Needs only Docker.

```
docker compose up
```

Then open http://127.0.0.1:8000/docs. Log in with `POST /auth/login`, press **Authorize** with the token.

| company | users (password `demo-pass-123`) |
|---|---|
| Noor | `admin@`, `manager@`, `employee@noor.example.com` |
| Quds | `admin@`, `manager@`, `employee@quds.example.com` |

For an order as Noor use `warehouse_id` 1, a product id from `GET /products` and `payment_token` `tok_ok`;
`GET /orders/{id}` goes from `payment_pending` to `shipped`.

| | command |
|---|---|
| start in the background | `docker compose up --detach --wait` |
| end-to-end check | `python scripts/smoke.py` (needs `httpx`) |
| tests (own database) | `docker compose run --rm tests` |
| logs | `docker compose logs -f api payment-worker` |
| stop, keep the data | `docker compose down` |
| reset everything, data and secrets | `docker compose down --volumes` |

The secrets are generated on the first start and kept in a volume. For a real installation set
`STOCKFLOW_SECRET_KEY`, `STOCKFLOW_WEBHOOK_SECRET`, `STOCKFLOW_DATABASE_URL` and `SEED_DEMO=false`
(the demo password is public). If port 8000 is taken set `STOCKFLOW_PORT`.

The benchmarks are not part of this: see `scripts/bench_*.py`, which run on the computer itself.

**Little memory (Windows):** limit Docker's virtual machine in `%USERPROFILE%\.wslconfig`
(`[wsl2]`, `memory=3GB`), and stop the local PostgreSQL while Docker runs.

## Without Docker: start it every day (after the first setup)

Works in cmd and in PowerShell. Open a terminal in the project folder (`StockFlow`).

1. **Database:** PostgreSQL runs as a Windows service and normally starts with Windows.
   To check: `sc query postgresql-x64-17` must show `RUNNING`.
   If it is stopped, start it from an Administrator terminal: `net start postgresql-x64-17`.
2. **Server:** `.venv\Scripts\uvicorn app.main:app --reload`
3. **Open** http://127.0.0.1:8000/docs (the interactive API page).
4. **Stop** the server with `Ctrl+C` in the same terminal.

If a request returns `401`, the token expired (it lasts 1 hour). Call `POST /auth/login`
and press **Authorize** again with the new token.

If the server says port 8000 is already in use, an older server is still running: close its terminal, or use `--port 8001`.

## Orders, payments, shipping and imports

`POST /orders` answers `payment_pending`; a worker does the rest. Each in its own terminal:

- Fake payment provider: `.venv\Scripts\python -m app.payments.fake_provider` (port 8100)
- Payment worker: `.venv\Scripts\python -m app.payments.worker`
- CSV import worker: `.venv\Scripts\python -m app.imports.worker`
- Shipping worker: `.venv\Scripts\python -m app.shipping.worker` (ships paid orders and sends notifications)

`payment_token` in the order picks what the fake provider does: `tok_ok`, `tok_decline`,
`tok_timeout_no_charge`, `tok_charge_then_timeout`, `tok_503`, `tok_503_once`, `tok_charge_then_503`. To see a timeout, lower
`PAYMENT_TIMEOUT_SECONDS` below 1.5. Then poll `GET /orders/{id}`.

**Webhooks:** set `PAYMENT_WEBHOOK_SECRET` (at least 32 random characters) in `.env`, then restart the
API and the fake provider. To send one, call `POST http://127.0.0.1:8100/_webhook` with
`{"url": "http://127.0.0.1:8000/webhooks/payments", "reference": "pay_...", "outcome": "succeeded",
"amount": "20.00"}`. Admins see contradictions at `GET /payment-conflicts`.

**Demo:** `.venv\Scripts\python -m scripts.demo_milestone3` kills workers mid-way and checks that nothing
happens twice. It starts its own servers and **erases the `_test` database**.

After pulling new code run `.venv\Scripts\alembic upgrade head`.

## First-time setup (Windows, PowerShell)

Needs Python 3.12+ and PostgreSQL.

1. `python -m venv .venv`
2. `.venv\Scripts\python -m pip install -r requirements.txt`
3. Create two empty databases: `stockflow` and `stockflow_test`.
4. Copy `.env.example` to `.env` and fill it in.
5. `.venv\Scripts\alembic upgrade head`
6. `.venv\Scripts\uvicorn app.main:app --reload`, then open http://127.0.0.1:8000/docs

## Tests

`.venv\Scripts\python -m pytest`

The tests erase the `_test` database.
