from fastapi import FastAPI

from app.assistant.routes import router as assistant_router
from app.auth.companies import router as companies_router
from app.auth.confirmation import router as confirmation_router
from app.auth.invitations import router as invitations_router
from app.auth.members import router as members_router
from app.auth.reset import router as reset_router
from app.auth.routes import me_router
from app.auth.routes import router as auth_router
from app.catalog.routes import router as catalog_router
from app.catalog.suppliers import router as suppliers_router
from app.dashboard import router as dashboard_router
from app.guards import protect
from app.health import router as health_router
from app.imports.routes import router as imports_router
from app.inventory.movements import router as movements_router
from app.inventory.routes import router as inventory_router
from app.observe import setup_logging
from app.orders.routes import router as orders_router
from app.payments.routes import router as payments_router

setup_logging()
app = FastAPI(title="StockFlow")
protect(app)
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(me_router)
app.include_router(confirmation_router)
app.include_router(reset_router)
app.include_router(invitations_router)
app.include_router(members_router)
app.include_router(companies_router)
app.include_router(suppliers_router)
app.include_router(catalog_router)
app.include_router(inventory_router)
app.include_router(movements_router)
app.include_router(dashboard_router)
app.include_router(orders_router)
app.include_router(assistant_router)
app.include_router(imports_router)
app.include_router(payments_router)
