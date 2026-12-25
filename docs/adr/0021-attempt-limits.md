# ADR 0021: limits on sign-in attempts and on emails

Date: 2026-12-24. Status: accepted.

## Decision

| What | Limit | Per |
|---|---|---|
| Sign-in tries | 10 in 15 minutes | address and client |
| Sign-in tries | 100 in 15 minutes | client (guessing many addresses) |
| Sign-in tries | 100 in 15 minutes | address (guesses from many clients) |
| Registering, a new confirmation email, a forgotten password | 20 an hour, each | client |
| Invitations | 50 a day | company |
| New companies | 5 a day | person |
| All requests (added 2026-12-25) | 600 a minute | client |

- Over a limit the answer is 429 with `Retry-After`. The right password is refused too: otherwise the answer would
  tell a guesser when they found it.
- **Counted before the password check**, in one upsert, so guesses sent together are all counted.
- **A refused client no longer counts for the address.** Otherwise one client could reach the limit of the address
  and keep its owner out. Many clients together still can: the price of limiting them at all.
- The right password clears the count of the address and gives the client back that one try, not more: otherwise
  signing in to an account of one's own would clear the tries on others.
- An unknown address is counted like any other, so the limit does not tell which addresses exist.
- The counts are rows in PostgreSQL (`attempt_counts`), shared by every API process. Keys are hashes, so the table
  holds no addresses. Ended rows are deleted now and then by the requests themselves.

## Alternatives

- **In memory:** each process would count on its own, and a restart would forget.
- **Redis:** a second system to run, for a few writes per sign-in.
- **Locking the account after N tries:** anyone could lock anyone out.

## Known limits

- A client is an IP address. Behind a reverse proxy uvicorn must be started with `--forwarded-allow-ips`, else every
  visitor is one client. In `docker compose` every browser on the computer is one client.
- The limit on all requests is counted in the memory of each API process, not in the database: a write for every
  request would cost more than it protects. Several processes therefore allow several times as much. Set
  `REQUESTS_PER_MINUTE=0` for load tests.
- The table is not cleaned while nobody signs in.

## Evidence

`tests/test_login_limits.py`, among others: twenty guesses sent together give ten 401 and ten 429.
