# ADR 0023: changing a role and removing a member

Date: 2026-12-24. Status: accepted.

## Decision

- Admins list members, change a role (`PUT /members/{id}`) and remove one (`DELETE /members/{id}`). Both changes are
  in the audit log and work at once: the membership is read on every request.
- **A company always keeps an admin.** Every change first locks all the company's admins and the member, in one fixed
  order, then reads. Two admins who remove each other at the same moment run one after the other, and the second is
  refused (it is no longer an admin). A plain count before the change would let both pass.
- Removing deletes the membership, **not the user**: orders, imports and the audit log name the user.
- Someone removed can be invited again, by any company, and chooses a new password then. Registering a new company with
  that address makes no new account: a known limit ([ADR 0024](0024-several-companies.md)).
- The page shows no buttons on one's own row. The server does allow it while another admin remains.

## Evidence

`tests/test_members.py`.
