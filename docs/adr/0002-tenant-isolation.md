# ADR 0002 — Tenant isolation

Status: accepted

**Decision.** All tenants share tables with an `organization_id` column. The organization comes from the signed token, never from the request. Membership and role are read from the database on every request. Every query on tenant data filters by `organization_id`. Another tenant's record returns 404.

**Alternatives.** A database or schema per tenant (stronger isolation, harder migrations). PostgreSQL Row Level Security (a possible second layer in the security milestone).

**Risk.** One query without the filter leaks data. Cross-tenant tests are required for every new endpoint.
