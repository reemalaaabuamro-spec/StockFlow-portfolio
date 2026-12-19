from alembic import context

from app.audit import models as audit_models  # noqa: F401
from app.auth import models as auth_models  # noqa: F401  (registers the tables)
from app.catalog import models as catalog_models  # noqa: F401
from app.imports import models as imports_models  # noqa: F401
from app.inventory import models as inventory_models  # noqa: F401
from app.orders import models as orders_models  # noqa: F401
from app.payments import models as payments_models  # noqa: F401
from app.shipping import models as shipping_models  # noqa: F401
from app.db import Base, engine

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
