# StockFlow — Phase 1 design

Status: the first proposal of Phase 1, kept as written. **It is not the current schema**: see the [README](../README.md).

## Acceptance criteria (Milestone 1)

1. A user of organization A cannot read or change anything of organization B, even with a known ID.
2. SKU is unique inside one organization. Two organizations may use the same SKU.
3. Stock quantity never goes below zero.
4. A basic order flow works end to end.
5. Each point above is covered by automated tests.

## Modules

| Module | Owns |
|---|---|
| `auth` | organizations, users, memberships, roles |
| `catalog` | products, suppliers |
| `inventory` | warehouses, stock, stock movements |
| `orders` | orders, order items |

`orders` changes stock only through functions of `inventory`, never by updating the table itself.

## ERD

```mermaid
erDiagram
    organizations ||--o{ memberships : has
    users ||--o{ memberships : has
    organizations ||--o{ products : owns
    organizations ||--o{ suppliers : owns
    organizations ||--o{ warehouses : owns
    suppliers |o--o{ products : supplies
    warehouses ||--o{ stock : holds
    products ||--o{ stock : "stored as"
    stock ||--o{ stock_movements : explains
    organizations ||--o{ orders : owns
    warehouses ||--o{ orders : fulfils
    orders ||--|{ order_items : contains
    products ||--o{ order_items : "ordered as"
```

## Tables

| Table | Columns | Unique / check |
|---|---|---|
| organizations | id, name, created_at | |
| users | id, email, name, password_hash, confirmed_at, confirm_code_hash, confirm_expires_at, confirm_sent_at, reset_code_hash, reset_expires_at, reset_sent_at | unique(email); unique(confirm_code_hash); unique(reset_code_hash) |
| memberships | organization_id, user_id, role, token_version | PK(organization_id, user_id); role in admin, manager, employee |
| suppliers | id, organization_id, name, email, phone, deleted_at | unique(organization_id, name) among live ones; unique(organization_id, id) |
| products | id, organization_id, supplier_id, sku, name, price | unique(organization_id, sku); price >= 0; (organization_id, supplier_id) refers to suppliers |
| warehouses | id, organization_id, name | unique(organization_id, name) |
| stock | id, organization_id, warehouse_id, product_id, quantity | unique(warehouse_id, product_id); quantity >= 0 |
| stock_movements | id, organization_id, stock_id, change, reason, order_id, created_at | change <> 0 |
| orders | id, organization_id, warehouse_id, status, created_by, created_at | |
| order_items | order_id, product_id, organization_id, quantity, unit_price | PK(order_id, product_id); quantity > 0; unit_price >= 0 |

Tenant integrity: references between tenant tables are composite, for example
`stock(organization_id, warehouse_id) -> warehouses(organization_id, id)`,
so the database itself rejects a row that mixes two organizations.

## Deletion policy

- Foreign keys use `RESTRICT`: a product, warehouse or supplier that is referenced cannot be deleted.
- `order_items` are deleted with their order (`CASCADE`), but orders are cancelled, not deleted.
- `stock_movements` are never updated or deleted.

## Simplifications and later work

- One order is fulfilled from one warehouse.
- Login uses the user's first membership. Switching organization is not built yet.
- Later milestones: import jobs and errors, reservations with expiry, payment attempts, audit logs, idempotency keys.
- No Redis or Celery until something shows they are needed.

## Built so far

`organizations`, `users`, `memberships`, `products` (without `supplier_id`).
