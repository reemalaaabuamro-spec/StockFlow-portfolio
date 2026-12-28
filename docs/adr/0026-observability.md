# ADR 0026: following a request, structured logs and metrics

Date: 2026-12-28. Status: accepted.

## Problem

An order passes through four processes: the API, the payment worker, the shipping worker and the notification. Each
wrote plain text lines with its own numbers. "My order is stuck" could only be answered by matching times by hand, and a
stopped worker was noticed by nobody until customers complained.

## Decision

- **One id per request.** The API makes it (or keeps a harmless `X-Request-ID` it was given), returns it in the header, and
  stores it with the order or the import. A worker that takes the job writes its lines under the same id. An unexpected
  error answers 500 with the id as a code, so that a user can quote it.
- **Logs:** `LOG_FORMAT=json` writes one object per line (time, level, logger, message, request id, and for a request the
  route, status and milliseconds). The route is the pattern, `/orders/{order_id}`, never the address or its query.
- **Metrics:** `GET /metrics` for Prometheus. Requests and their time by route; for each queue how many jobs wait and how
  long the oldest has waited; whether a provider is paused by its circuit breaker. It needs `METRICS_TOKEN`, because the
  numbers cover all companies. Without the token configured it answers 404.
- **`/health` and `/ready` are different questions.** `/health`: does the process answer? If not, restart it. `/ready`: can
  it work now, with the database and the right schema? If not, send no requests, but do not restart: that would not
  repair a database.

## What to watch

The age of the oldest job, not only the number of jobs. A thousand jobs that move are a busy day; one job that has waited
for ten minutes is a stopped worker.

## Alternatives

- **OpenTelemetry with a trace viewer** shows the same journey as a picture with the time of each step. It needs another
  service to run and learn. One id and a search answer our questions; the id could become a trace id later.
- **Workers count their own queue.** Refused: a stopped worker reports nothing, exactly when the number matters. The API
  asks the database when Prometheus asks the API.

## Known limits

- With several API processes behind one address, each keeps its own request numbers, and `/metrics` shows those of the process
  that answers. The queues come from the database and are always complete.
- The queue numbers read all waiting rows, which are few. Not measured with a very long queue.
- No alerts and no Prometheus server come with the project; the host of the demo keeps logs only.
- Orders and imports made before migration 0022 have no request id.

## Evidence

`tests/test_observe.py`.
