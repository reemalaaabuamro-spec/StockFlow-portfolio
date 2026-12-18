# ADR 0003 — Soft delete for products

## Decision
`DELETE /products/{id}` sets `products.deleted_at`; it does not remove the row.
Lists and lookups filter `deleted_at IS NULL`. SKU uniqueness is a partial unique
index `(organization_id, sku) WHERE deleted_at IS NULL`, so a SKU can be reused.

## Why
Old orders are financial records and must stay complete. Cascade would destroy them.
Restrict would stop a shop from retiring a product it no longer sells.

## Trade-offs
- Every query on products must remember the `deleted_at IS NULL` filter (a forgotten
  filter leaks deleted rows). Tests cover list, get, put and delete.
- Order queries must read the product through its id regardless of `deleted_at`.
- Downgrading migration 0002 deletes soft-deleted rows (SKU may collide with a live one).
