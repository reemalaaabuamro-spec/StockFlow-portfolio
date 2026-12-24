# ADR 0016: confirming email addresses

Date: 2026-12-21. Status: accepted.

## Decision

- `POST /auth/register` creates the company and its admin, answers 202 and sends an email. The account cannot
  sign in until `users.confirmed_at` is set. `POST /auth/login` checks the password first, then the
  confirmation: `403 Email not confirmed` is said only to someone who knows the password.
- The code is 256 random bits; only its SHA-256 is stored, in the `users` row (one code per account). It works
  once and for 24 hours. `POST /auth/confirm` is one `UPDATE ... WHERE hash matches AND not expired AND not
  confirmed RETURNING id`, as for invitations.
- The link is `/confirm#code=...` on the web page, which sends the code with **POST**. A GET that changes
  something would be used up by mail scanners and link previews; and what follows `#` never reaches a server
  or its logs.
- `POST /auth/resend-confirmation` always answers 202 with the same text. One statement decides whether a
  new code is made: the account exists, is unconfirmed, and was mailed more than a minute ago. The new code
  replaces the old one.
- Registering again with an address that is **unconfirmed** replaces that account (and its empty company),
  unless it was mailed within the minute; then nothing changes. Otherwise anyone could hold an address by
  registering it. A confirmed address still gets 409 (a known limit: it reveals which addresses exist).
- Invitations are emailed as well, and still returned once for copying. Someone who joins through one is
  confirmed at once: the code came to their address.
- Email is sent by `BackgroundTasks` after the answer, over SMTP (Mailpit in `docker compose`). Without
  `SMTP_HOST` (or without `FRONTEND_ORIGIN`, needed for the link) the endpoints that must send answer 503
  and nobody is confirmed automatically; an invitation still works and says `emailed: false`.
- Existing users are confirmed by the migration; demo and benchmark seeds create confirmed users.
- The tests use `MAIL_BACKEND=memory` and read the code from the captured message, so a code is never stored
  in clear text, in the database or elsewhere.

- **Confirming also needs the password chosen when registering** (added 2026-12-24). A stranger can register an
  address after its owner did, and the link still goes to the owner. With the code alone, the owner's click switched
  on an account with the stranger's password. A wrong password is 401 and leaves the code usable. A mail scanner that
  runs JavaScript can no longer use the code up either.
- An unconfirmed account does not block an invitation to the same address, and accepting one replaces it
  (added 2026-12-24).

## Alternatives

- **An outbox table and a worker:** no email lost by a crash, retries. It needs a new table and process, and
  the code would sit in clear text until it was sent. Not needed yet: the person can ask again.
- **GET link that confirms:** simpler for the user; see above.
- **Answering the same for registered addresses:** removes the 409 leak, but registration would then need an
  email for every address, and the invitation flow still says 409.

## Known limits

Listed in the README and in [security.md](../security.md): at most once delivery, no bounce handling, only
Mailpit tried, no limit except one confirmation email a minute per account, unconfirmed accounts kept until
replaced.
