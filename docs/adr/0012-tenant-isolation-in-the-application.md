# ADR 0012: tenant isolation stays in the application, no Row Level Security

Date: 2026-12-20. Status: accepted. Follows [ADR 0002](0002-tenant-isolation.md).

## Context

The company comes from the token in one place (`current_membership`), but **each query adds its own
`organization_id` filter**. There is no central filter that applies it automatically. Composite
foreign keys stop rows of two companies from being linked. Workers serve all companies.

## Decision

Keep isolation in the application, guarded by tests: every endpoint must be listed with its roles
and an attack by another company (`tests/test_security_access.py`).

## Alternative: PostgreSQL Row Level Security

The database would refuse foreign rows even when a query forgets the filter. Not chosen now: the
company has to be set for every transaction and must not stay on a pooled connection, and the
workers need an exception.

## What the tests do not catch

- A new query inside an existing endpoint (a new filter or branch) that the listed attack does not reach.
- A weak attack written for a new endpoint: the test forces an entry, not a good one.
- Workers, scripts and queries run by hand.

## Revisit when

The team grows, manual queries become common, compliance requires it, or a leak happens.
