"""Run with: python -m app.imports.worker"""

from app.imports.service import run_forever
from app.observe import setup_logging

if __name__ == "__main__":
    setup_logging()
    run_forever()
