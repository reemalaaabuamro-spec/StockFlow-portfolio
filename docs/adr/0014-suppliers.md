# ADR 0014: suppliers, an optional link, soft delete

Date: 2026-12-21. Status: accepted.

## Decision

- A supplier belongs to one company and has a name, an optional email and an optional phone.
- `products.supplier_id` is optional. The foreign key is **composite**, `(organization_id, supplier_id)`, as for
  stock, so the database refuses another company's supplier. The API checks first and answers 422, with the same
  text for another company's id and for an id that does not exist.
- Deleting a supplier is a **soft delete**, as for products ([ADR 0003](0003-product-soft-delete.md)). Its products
  keep the name and show it as deleted. The name can be used again (unique among live suppliers only).
- A product that already has a (now deleted) supplier can be edited with it unchanged; nobody can choose a
  deleted supplier for another product.
- `PUT /products/{id}` replaces the whole product, so leaving out `supplier_id` removes the supplier. The web
  form always sends it.

## Alternatives

- **Remove the supplier from its products when it is deleted:** loses who the goods came from.
- **Block deleting a supplier that has products:** the admin could not clean up.
- **Check only in the API:** one forgotten query would link two companies.

## Known limits

- A supplier deleted while someone saves a product with it can still end up on that product. It shows as
  deleted; nothing breaks.
- No index on `products.supplier_id`: nothing filters by supplier yet.
