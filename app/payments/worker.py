"""Run with: python -m app.payments.worker"""

from app.auth import models as _auth  # noqa: F401  (all tables must be registered for foreign keys)
from app.catalog import models as _catalog  # noqa: F401
from app.inventory import models as _inventory  # noqa: F401
from app.observe import setup_logging
from app.payments.service import run_forever

if __name__ == "__main__":
    setup_logging()
    run_forever()
