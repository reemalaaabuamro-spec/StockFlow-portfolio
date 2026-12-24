# ADR 0022: a forgotten password, and ending sessions

Date: 2026-12-24. Status: accepted.

## Decision

- `POST /auth/forgot-password` always answers 202 with the same text. One statement decides whether an email is sent:
  the address is confirmed, belongs to a company, and was not mailed in the last minute.
- The link is `/reset#code=...` on the web page. As for confirming an address (ADR 0016) the code is random, stored
  only as a hash, works once, and is sent with POST. It lasts **one hour**, not 24: it opens an account in use.
- `POST /auth/reset-password` changes the password and **ends every session of the account**: a stolen password may be
  the reason for the change. It does not sign in; the person does that with the new password.
- **Ending sessions:** `memberships.token_version` is written into each token, and a token with another version is
  refused. The membership is already read on every request, so this costs no extra query.
- Someone removed who joins the same company again gets a random version, so tokens from before stay refused.

## Alternatives

- **A table of sessions:** could end one session and list them. A write per sign-in and a read per request; nobody
  asked for that list yet.
- **Compare the token's time with the time of the change:** needs the user row on every request, and a token made in
  the same second is ambiguous.

## Consequences

- Logging out still only removes the cookie of that browser (ADR 0019).
- Tokens given out before this change have no version. They count as version 0 and work until they expire.

## Evidence

`tests/test_password_reset.py`, `tests/test_members.py::test_someone_removed_can_join_again_but_the_old_session_stays_ended`.
