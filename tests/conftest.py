import os

import pytest
from dotenv import load_dotenv
from sqlalchemy.engine import make_url

load_dotenv()

# Point the application at the test database BEFORE importing it.
test_url = os.environ["TEST_DATABASE_URL"]
if not make_url(test_url).database.endswith("_test"):
    raise RuntimeError("Refusing to run: the test database name must end with _test")
os.environ["DATABASE_URL"] = test_url
os.environ["FRONTEND_ORIGIN"] = "http://127.0.0.1:5173"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture
def client():
    """A fresh schema for every test, built by the real migrations."""
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def register(client):
    """Registers a company and returns the headers of its admin."""

    def make(name: str, email: str):
        response = client.post(
            "/auth/register",
            json={"organization_name": name, "email": email, "password": "test-pass-123"},
        )
        assert response.status_code == 201, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return make
