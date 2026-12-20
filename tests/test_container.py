"""What a container needs: secrets made on first start, a readiness check, demo data."""

import os
import subprocess
import sys

import pytest

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import container
from app.db import engine

NAMES = ("secret_key", "webhook_secret", "db_password")


def test_secrets_are_made_once_and_never_printed(tmp_path, capsys):
    container.generate(tmp_path)
    first = {name: (tmp_path / name).read_text() for name in NAMES}
    container.generate(tmp_path)  # a second start must not change them

    assert {name: (tmp_path / name).read_text() for name in NAMES} == first
    assert len(set(first.values())) == 3 and all(len(value) >= 32 for value in first.values())
    output = capsys.readouterr()
    assert not any(value in output.out + output.err for value in first.values())


def test_generated_values_fill_the_gaps_and_given_ones_win(tmp_path):
    container.generate(tmp_path)
    key = (tmp_path / "secret_key").read_text()

    made = container.environment({"SECRET_KEY": "", "DB_HOST": "db"}, tmp_path)
    assert made["SECRET_KEY"] == key
    assert made["PAYMENT_WEBHOOK_SECRET"] == (tmp_path / "webhook_secret").read_text()
    password = (tmp_path / "db_password").read_text()
    assert made["DATABASE_URL"] == f"postgresql+psycopg://stockflow:{password}@db:5432/stockflow"
    assert made["TEST_DATABASE_URL"] == f"postgresql+psycopg://stockflow:{password}@db:5432/stockflow_test"

    given = {"SECRET_KEY": "g" * 40, "PAYMENT_WEBHOOK_SECRET": "w" * 40, "DATABASE_URL": "postgresql+psycopg://x/y"}
    assert given.items() <= container.environment(given, tmp_path).items()


def test_ready_only_with_the_current_schema(client):
    assert client.get("/ready").json() == {"status": "ready"}
    with Session(engine) as db:
        db.execute(text("UPDATE alembic_version SET version_num = '0001'"))
        db.commit()

    response = client.get("/ready")

    assert response.status_code == 503 and response.json() == {"detail": "not ready"}
    with Session(engine) as db:  # put it back: the next test downgrades from here
        db.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": container.head_revision()})
        db.commit()


def test_demo_data_can_be_seeded_twice_and_used(client):
    seed = [sys.executable, "-m", "scripts.demo_seed"]
    for _ in range(2):
        done = subprocess.run(seed, env=os.environ.copy(), capture_output=True, text=True, errors="replace")
        assert done.returncode == 0, done.stderr[-1500:]

    with Session(engine) as db:
        counts = [db.scalar(text(f"SELECT count(*) FROM {t}")) for t in ("organizations", "users", "products", "stock")]
    assert counts == [2, 6, 6, 6]
    for email in ("admin@noor.example.com", "manager@noor.example.com", "employee@quds.example.com"):
        login = client.post("/auth/login", json={"email": email, "password": "demo-pass-123"})
        assert login.status_code == 200, email


def test_the_published_openapi_file_matches_the_api():
    """Fix a failure with: python -m scripts.export_openapi"""
    from scripts.export_openapi import TARGET, document

    if not TARGET.exists():  # the container image holds no docs folder
        pytest.skip("docs are not here")
    assert TARGET.read_text(encoding="utf-8") == document()
