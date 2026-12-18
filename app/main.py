from fastapi import FastAPI

from app.auth.routes import router as auth_router
from app.catalog.routes import router as catalog_router

app = FastAPI(title="StockFlow")
app.include_router(auth_router)
app.include_router(catalog_router)
