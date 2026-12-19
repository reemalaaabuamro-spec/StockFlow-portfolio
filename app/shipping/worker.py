"""Run with: python -m app.shipping.worker"""

import logging

from app.audit import models as _audit  # noqa: F401  (all tables must be registered for foreign keys)
from app.auth import models as _auth  # noqa: F401
from app.catalog import models as _catalog  # noqa: F401
from app.inventory import models as _inventory  # noqa: F401
from app.shipping.service import run_forever

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    run_forever()
