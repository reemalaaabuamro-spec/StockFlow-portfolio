import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from app import logsafe  # noqa: F401  (masks secrets in the logs of every process)

load_dotenv()

# hide_parameters: a failed statement must not print password hashes or tokens with the error.
# timezone: times without a zone (created_at and friends) are then UTC on every installation,
# whatever the database server's own setting. The frontend relies on this.
engine = create_engine(
    os.environ["DATABASE_URL"], hide_parameters=True, connect_args={"options": "-c timezone=UTC"}
)


class Base(DeclarativeBase):
    pass


def get_db():
    """One database session per request."""
    with Session(engine) as session:
        yield session
