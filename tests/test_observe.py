"""One id from the request to the workers' logs, one JSON object per line, and the numbers (ADR 0026)."""

import ast
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_payments import fake, provider_url, shop  # noqa: F401
from test_shipping import shipping_env  # noqa: F401

from app import health
from app.db import engine
from app.imports import service as imports
from app.main import app
from app.observe import JsonLines, following, request_id
from app.payments import service as payments
from app.shipping import service as shipping


class Lines(logging.Handler):
    """Keeps the log as the server would write it."""

    def __init__(self):
        super().__init__()
        self.lines = []
        self.setFormatter(JsonLines())

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


@pytest.fixture
def lines():
    handler = Lines()
    logging.getLogger().addHandler(handler)
    yield handler.lines
    logging.getLogger().removeHandler(handler)


def test_every_answer_carries_an_id_and_leaves_one_line(client, lines):
    answers = [client.get("/orders/7?secret=hunter2"), client.get("/nothing-here"), client.get("/ready")]
    ids = [a.headers["x-request-id"] for a in answers]
    assert len(set(ids)) == 3
    mine = [line for line in lines if line["logger"] == "stockflow.api"]
    # The pattern and not the address, no query, and nothing for the health check.
    assert [(line["route"], line["status"], line["request_id"]) for line in mine] == [
        ("/orders/{order_id}", 401, ids[0]), ("unknown", 404, ids[1])]
    assert mine[0]["ms"] > 0 and "hunter2" not in str(lines)


@pytest.mark.parametrize("given, kept", [
    ("trace-1234", True), ("short", False), ("x" * 65, False), ('a"},{"level":"ERROR', False)])
def test_an_id_from_outside_is_kept_only_when_it_is_harmless(client, given, kept):
    assert (client.get("/health", headers={"X-Request-ID": given}).headers["x-request-id"] == given) is kept


def test_an_unexpected_error_answers_its_code_and_logs_the_cause(client, lines, monkeypatch):
    def broken():
        raise RuntimeError("password=hunter2")

    app.dependency_overrides[health.get_db] = broken
    try:
        answer = client.get("/ready", headers={"Origin": "http://127.0.0.1:5173"})
    finally:
        app.dependency_overrides.clear()
    code = answer.headers["x-request-id"]
    assert answer.status_code == 500 and answer.json() == {"detail": f"Something went wrong on our side. Code: {code}"}
    assert answer.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"  # the page can show it
    [line] = [line for line in lines if line.get("error")]
    assert line["request_id"] == code and "RuntimeError" in line["error"] and "hunter2" not in line["error"]


def test_an_order_can_be_followed_from_the_request_to_the_notification(client, shop, fake, lines):
    shop.headers["X-Request-ID"] = "follow-me-1"
    number = shop.order()
    payments.run_pending()
    shipping.run_pending()
    said = [line["message"] for line in lines if line.get("request_id") == "follow-me-1"]
    assert [m.split(" in ")[0] for m in said] == [
        "POST /orders 201", f"order {number}: payment charge answered succeeded",
        f"order {number}: shipping answered created", f"order {number}: notification order_shipped delivered"]
    assert request_id.get() is None  # the next job does not inherit it


def test_a_line_break_cannot_forge_a_second_line():
    record = logging.LogRecord("x", logging.INFO, "", 0, "one\n%s", ('{"level": "ERROR"}',), None)
    with following("abc"):
        assert "\n" not in JsonLines().format(record)


def metrics(client, token="metrics-token"):
    return client.get("/metrics", headers={"Authorization": f"Bearer {token}"})


def test_the_numbers_are_for_the_operator_only(client, register, monkeypatch):
    admin = register("Noor", "admin@noor.example.com")
    assert metrics(client).status_code == 404  # not set up
    monkeypatch.setenv("METRICS_TOKEN", "metrics-token")
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers=admin).status_code == 401  # they cover every company
    assert metrics(client).status_code == 200


def test_the_queues_show_how_many_wait_and_how_long(client, shop, fake, monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", "metrics-token")

    def number(name):
        return float(next(line for line in metrics(client).text.splitlines() if line.startswith(name)).split()[-1])

    shop.order()
    shop.order()
    with engine.begin() as db:
        db.execute(text("UPDATE payment_attempts SET created_at = now() - interval '90 seconds' WHERE id = 1"))
    assert number('stockflow_queue_depth{queue="payments"}') == 2
    assert 90 <= number('stockflow_queue_oldest_seconds{queue="payments"}') < 120
    payments.run_pending()
    assert number('stockflow_queue_depth{queue="payments"}') == 0
    assert number('stockflow_queue_oldest_seconds{queue="payments"}') == 0
    assert number('stockflow_queue_depth{queue="shipping"}') == 2
    shipping.run_pending()
    assert [number(f'stockflow_queue_depth{{queue="{q}"}}') for q in ("shipping", "notifications", "imports")] == [0, 0, 0]
    assert number('stockflow_circuit_open{provider="payment"}') == 0
    with engine.begin() as db:
        db.execute(text("UPDATE payment_circuit SET opened_at = now() WHERE id = 1"))
    assert number('stockflow_circuit_open{provider="payment"}') == 1
    assert number('stockflow_http_requests_total{method="POST",route="/orders",status="201"}') >= 2


def test_health_answers_without_the_database(monkeypatch):
    monkeypatch.setattr("app.db.Session", None)
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_an_import_is_followed_into_its_worker(client, register, tmp_path, monkeypatch, lines):
    monkeypatch.setenv("IMPORT_DIR", str(tmp_path))
    headers = register("Noor", "admin@noor.example.com") | {"X-Request-ID": "import-me-1"}
    file = {"file": ("p.csv", b"sku,name,price\nA-1,Chair,5\n", "text/csv")}
    assert client.post("/imports", files=file, headers=headers).status_code == 202
    imports.run_pending()
    assert any(line.get("request_id") == "import-me-1" and line["logger"] == "stockflow.imports" for line in lines)


def test_no_endpoint_runs_on_the_event_loop():
    """Our database calls block. In an async def endpoint one of them would stop every other request
    (docs/perf/async-vs-sync.md). Only the webhook's body, which has to be awaited, is read on the loop."""
    found = [
        f"{path.as_posix()}: {node.name}"
        for path in Path("app").rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.AsyncFunctionDef) and node.name != "__call__"
    ]
    assert sorted(found) == ["app/guards.py: counted", "app/observe.py: answer", "app/payments/routes.py: raw_body"]
