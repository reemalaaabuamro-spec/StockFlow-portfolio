# ADR 0001 — Modular monolith

Status: accepted

**Context.** One developer, no measured load. Creating an order and changing stock must succeed or fail together.

**Decision.** One FastAPI application, one PostgreSQL database, code split into modules.

**Alternative.** Microservices with a database per service. Rejected: a lost network reply leaves the order and the stock in an unknown state, and solving that costs more than it gives at this size.

**Cost.** The whole application is deployed together, and one part cannot be scaled alone.
