# ADR 0024: one person in several companies

Date: 2026-12-25. Status: accepted. Changes "one email, one company" of [ADR 0013](0013-invitations.md).

## Decision

- An account may belong to several companies, with a role in each. The tables allowed it from the start.
- **A token is still for one company.** `POST /auth/switch` checks the membership and gives a new token, so no query
  changes and isolation stays as in [ADR 0012](0012-tenant-isolation-in-the-application.md). Sign-in enters the
  company chosen last.
- **Accepting an invitation with an account in use needs the password of that account.** The admin who invites also
  sees the code, so the code alone must not open someone's account in another company. These tries count towards the
  sign-in limits. The name and password of the account stay as they are.
- `POST /companies` makes a further company for someone signed in (5 a day). Registering is for new addresses.
- **Two tabs:** the page also sends `X-Expected-Company`. When another tab has switched, the answer is 409 and the tab
  follows, as for another account ([ADR 0019](0019-session-cookie.md)). The header is optional, for older pages.
- Registering an address that has an account answers the same as for a new one, and its owner gets an email saying so.
  An invitation does not say either whether the address has an account elsewhere.

## Known limits

- The live demo sends no email, so there registering a known address still answers 409.
- **Accepting** does tell that an account exists, but only to someone who holds a code made for that address.
- Someone removed from their only company needs an invitation: they can neither sign in nor register again.
- One browser shows one company at a time.

## Evidence

`tests/test_companies.py`, `frontend/src/Companies.test.tsx`.
