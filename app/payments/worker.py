"""Run with: python -m app.payments.worker"""

import logging

from app.auth import models as _auth  # noqa: F401  (all tables must be registered for foreign keys)
from app.catalog import models as _catalog  # noqa: F401
from app.inventory import models as _inventory  # noqa: F401
from app.payments.service import run_forever

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    run_forever()
