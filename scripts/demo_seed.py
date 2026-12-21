"""A small demo: two companies, three users each, a warehouse with stocked products. Safe to repeat.

    python -m scripts.demo_seed        # SEED_DEMO=false skips it

The password is public (it is in the README): never seed an installation other people can reach.
"""

import os
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.main  # noqa: F401  (registers every table, so foreign keys between them resolve)
from app.auth.models import Membership, Organization, User
from app.auth.security import hash_password
from app.catalog.models import Product
from app.db import engine
from app.inventory import service as inventory
from app.inventory.models import Warehouse

PASSWORD = "demo-pass-123"
NAMES = {"admin": "Layla", "manager": "Omar", "employee": "Sami"}  # synthetic first names, for the greeting
COMPANIES = {"noor": "Noor", "quds": "Quds"}
# Different names per company, so that isolation can be seen on screen. The same SKUs on purpose:
# a SKU is unique within a company only.
PRODUCTS = {
    "noor": [("A-100", "Laptop", "500.00"), ("B-200", "Mouse", "10.00"), ("C-300", "Screen", "150.00")],
    "quds": [("A-100", "Desk", "120.00"), ("B-200", "Chair", "60.00"), ("C-300", "Lamp", "25.00")],
}


def seed_company(db: Session, slug: str, name: str) -> bool:
    if db.scalar(select(User.id).where(User.email == f"admin@{slug}.example.com")):
        return False
    organization = Organization(name=name)
    db.add(organization)
    db.flush()
    password_hash = hash_password(PASSWORD)
    for role in ("admin", "manager", "employee"):
        user = User(email=f"{role}@{slug}.example.com", name=NAMES[role], password_hash=password_hash, confirmed_at=func.now())  # no email step for the demo
        db.add(user)
        db.flush()
        db.add(Membership(organization_id=organization.id, user_id=user.id, role=role))
    warehouse = Warehouse(organization_id=organization.id, name="Main")
    db.add(warehouse)
    db.flush()
    for sku, product_name, price in PRODUCTS[slug]:
        product = Product(organization_id=organization.id, sku=sku, name=product_name, price=Decimal(price))
        db.add(product)
        db.flush()
        inventory.receive(db, organization.id, warehouse.id, product.id, 100)
    return True


def main():
    if os.environ.get("SEED_DEMO", "true").lower() == "false":
        return print("demo data skipped (SEED_DEMO=false)")
    for slug, name in COMPANIES.items():
        with Session(engine) as db:  # one transaction per company: all of it or nothing
            created = seed_company(db, slug, name)
            db.commit()
        print(f"{name}: {'created' if created else 'already there'}")


if __name__ == "__main__":
    main()
