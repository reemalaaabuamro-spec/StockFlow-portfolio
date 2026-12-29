import os
import re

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
os.environ["REQUESTS_PER_MINUTE"] = "0"  # all tests come from one address; test_guards.py sets it
os.environ["ASSISTANT_API_KEY"] = ""  # no test may ask the real model; test_assistant.py answers in its place
os.environ["MAIL_BACKEND"] = "memory"  # nothing leaves the process: the tests read the "sent" list

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import mail  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client():
    """A fresh schema for every test, built by the real migrations."""
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def mailbox():
    """What the application "sent" during this test."""
    mail.sent.clear()
    return mail.sent


def code_in(message) -> str:
    """The code in the link of a confirmation or invitation email."""
    return re.search(r"#code=([\w-]+)", message.body).group(1)


@pytest.fixture
def register(client, mailbox):
    """Registers a company the way a person does (register, open the link in the email, sign in) and
    returns the headers of its admin."""

    def make(name: str, email: str):
        password = "test-pass-123"
        response = client.post("/auth/register", json={"organization_name": name, "name": name.split()[0], "email": email, "password": password})
        assert response.status_code == 202, response.text
        message = [m for m in mailbox if m.to == email.lower()][-1]
        assert client.post("/auth/confirm", json={"code": code_in(message), "password": password}).status_code == 204
        login = client.post("/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, login.text
        return {"Authorization": f"Bearer {login.json()['access_token']}"}

    return make
