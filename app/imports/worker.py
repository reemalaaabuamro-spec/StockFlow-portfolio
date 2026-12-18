"""Run with: python -m app.imports.worker"""

import logging

from app.imports.service import run_forever

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    run_forever()
