# Demo script (about 4.5 minutes)

## Before recording (not on camera)

From the project folder:

```
docker compose down --volumes     # fresh start: ERASES the Docker demo data
docker compose build              # so the video does not wait for a build
```

Open these, with a large font:

1. A terminal in the project folder.
2. A browser tab for http://127.0.0.1:8000/docs (it loads after step 1).
3. A browser tab with the README on GitHub, scrolled to **Performance**.

Practice once, then run the first two commands again.

---

## 0:00 – 0:20 | What it is

**Show:** the top of the README.

**Say:**
> This is StockFlow. It is a backend for stock and orders.
> Many companies use the same system, and each company sees only its own data.
> I built it with FastAPI and PostgreSQL.

## 0:20 – 1:00 | One command

**Show:** the terminal. Run:

```
docker compose up --detach --wait
docker compose ps
```

Then open `/docs` in the browser.

**Say (while it starts, about 30 seconds):**
> One command starts everything: the database, the migrations, demo data,
> the API, three background workers, and a fake payment and shipping provider.
> Secrets are created on the first start. They are not in the repository.

**Say (on /docs):**
> Here is the API. Payments and shipping are simulated, so no real money is involved.

## 1:00 – 1:45 | Company isolation

**Show:**

```
python scripts/demo.py isolation
```

**Say:**
> There are two companies here, Noor and Quds.
> Noor creates an order. Noor can read it.
> Quds asks for the same order id and gets 404, "not found", not "forbidden".
> So Quds cannot even learn that the order exists.
> Quds also cannot order or delete Noor's product.
> Every query filters by the company id from the login token,
> and a test tries every endpoint as the other company.

## 1:45 – 2:30 | 100 orders, 10 units

**Show:**

```
python scripts/demo.py stock
```

**Say:**
> Now a race. There are 10 units, and 100 orders arrive at the same moment.
> Exactly 10 succeed and 90 are refused. The database shows 0 units left.
> The reason: checking the stock and taking it is one atomic UPDATE.
> If I read the stock first and wrote it later, two buyers could both take the last unit.

## 2:30 – 3:45 | A worker dies in the middle of a payment

**Show:**

```
python scripts/demo.py crash
```

**Say (steps 1 to 3):**
> The worker sends the charge. The provider takes the money, but answers slowly.
> At that moment I kill the worker.
> Money is taken, but our database does not know it.

**Say (step 4, while waiting):**
> Before calling the provider, the worker saved "I am sending this".
> So the new worker knows the charge may have happened.
> It waits for the dead worker's lease to end. I made the lease short for this video;
> the default is two minutes.

**Say (step 5 and the log):**
> The new worker does not charge again. It asks the provider what happened.
> One charge request, one charge, and the order is shipped.

## 3:45 – 4:30 | Performance

**Show:** the README, **Performance** table.

**Say:**
> I measured the order list with about one million orders.
> With 10 users, for the largest company, the first page p95 went from 350–840 ms to 14–86 ms,
> and the highest throughput went from about 15–20 to 130–170 requests per second.
> The main changes were indexes and cursor pagination.
> Indexes are not free: one of them makes status updates more expensive.
> These numbers are from my 2-core laptop, with the load generator on the same machine.
> They compare before and after. They are not production capacity.

## 4:30 – 4:45 | Close

**Show:** the README, **Known limits**.

**Say:**
> It is not finished for production. The known limits are written here,
> for example there is no login rate limit yet.
> I built it with Claude Code as a mentor and pair programmer,
> and the README explains how. Thank you.

---

## If something goes wrong

| problem | fix |
|---|---|
| port 8000 or 8100 is in use | stop the other program, or the old `docker compose` stack |
| a scene prints `DEMO FAILED` | `docker compose logs payment-worker api`, then run the scene again |
| you stopped the crash scene with Ctrl+C | `docker compose up -d payment-worker` |
