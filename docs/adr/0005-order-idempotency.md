# ADR 0005 — Idempotency-Key for POST /orders

## Decision
`POST /orders` requires an `Idempotency-Key` header chosen by the client. Table
`idempotency_keys` has PRIMARY KEY (organization_id, key), a SHA-256 of the canonical request
(item order ignored) and the stored response.

- New key: create the order, store the response, commit everything in one transaction.
- Same key, same content: return the stored response (201, header `Idempotent-Replayed: true`).
- Same key, different content: 422.
- Failed requests (404, 409) roll back, including the key, so the client can retry with it.

## Concurrency
The key is claimed first with `INSERT ... ON CONFLICT DO NOTHING`. If another transaction holds
the same key uncommitted, the insert waits for it, then finds the committed row and replays it.
No extra lock is needed and the key claim, order and stock change commit atomically.

## Stuck first attempt
A retry waits at most 5 s (`IDEMPOTENCY_WAIT_MS`) for the first attempt with the same key. After
that it gets 409 with `Retry-After: 1` instead of holding a connection and a thread. 5 s is far
above a normal order (milliseconds) and below typical client timeouts and the pool timeout (30 s).
The timeout is reset right after the claim so it does not affect stock row locks.

## Evidence
`tests/test_idempotency.py`: 20 simultaneous requests with one key give one order, one stock
decrement and the same order id in every response. A negative control with check-then-insert
creates duplicates under the same burst.

## Known limits
- Keys are never deleted yet (needs a retention job, e.g. 24 h).
- Failures are not cached; a retry re-runs the request.
- The key is per organization, not per user.
