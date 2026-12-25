# ADR 0025: logging out ends the session

Date: 2026-12-25. Status: accepted. Changes "the token itself is not revoked" of [ADR 0019](0019-session-cookie.md).

## Decision

- Every token has an id (`jti`). Logging out stores it in `ended_tokens` until the token would have expired, and every
  request looks there: a copy of the cookie stops working too. The lookup is part of the query that reads the
  membership, so it costs no extra round trip.
- `POST /auth/logout-everywhere` raises `token_version` of all the person's memberships, as a password change does
  ([ADR 0022](0022-password-reset.md)): every token given out so far ends, on every device and in every company.

## Alternative

A table of all sessions would also show a list of devices. It needs a write for every sign-in and is not needed to
end sessions.

## Known limits

- Switching the company does not end the token of the company left: it lasts for the rest of its hour.
- A token made before this change has no id; logging out does not end it, its hour does.

## Evidence

`tests/test_sessions.py`.
