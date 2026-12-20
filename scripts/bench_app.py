"""The application plus one benchmark-only route. Never run this in production.

async, so it still answers when every worker thread is busy.
"""

from app.db import engine
from app.main import app


@app.get("/_pool")
async def pool():
    return {"in_use": engine.pool.checkedout()}
