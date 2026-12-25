# ADR 0013: joining a company by invitation

Date: 2026-12-20. Status: accepted.

## Context

Registering creates a new company. A colleague needs a way into an existing one without being able to choose
the company or the role.

## Decision

An admin invites one email address with one role. The server returns a random code once and stores only its
SHA-256. The invitation lasts three days and works once. Accepting marks it used with one conditional
`UPDATE` and creates the account in the same transaction. Company and role are read from that row, never from
the request. The link carries the code after `#`, so it is not sent to the web server.

## Alternatives

- **Admin creates the account and password:** the admin would know the colleague's password.
- **A company join code:** cannot bind a role or a person, and leaks to everyone it is forwarded to.
- **Signed token without a table:** cannot be revoked or used only once without storing state anyway.
- **Check, then mark used:** two requests can both pass the check. `UNIQUE (email)` would still stop a second
  account, but the invitation itself would not be what protects it.

## Consequences

- No email is sent. The admin passes the link on, and the server cannot prove the person owns the address:
  whoever has the link and knows the address can use it.
- (Changed by [ADR 0024](0024-several-companies.md): an account can be in several companies.) One email belongs to one company, so a registered and confirmed address cannot be invited (409). This also tells an admin
  that the address has an account.
- Changing a role and removing a member: [ADR 0023](0023-members.md).
- `test_ten_accepts_at_once_make_one_account` holds the invitation's row until all ten requests wait on it,
  so a check-then-act version fails every time.
