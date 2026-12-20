"""Inside the tests container: create the _test database if it is missing, then run pytest."""

import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main():
    url = make_url(os.environ["TEST_DATABASE_URL"])
    assert url.database.endswith("_test")
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as db:
        if not db.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}):
            db.execute(text(f'CREATE DATABASE "{url.database}"'))
    server.dispose()
    os.execvp(sys.executable, [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *sys.argv[1:]])


if __name__ == "__main__":
    main()
