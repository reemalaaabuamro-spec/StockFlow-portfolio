"""A pretend payment provider, as a separate HTTP service. For development and tests only.

    python -m app.payments.fake_provider        # listens on 127.0.0.1:8100

The payment token picks what happens to a charge; POST /_control changes status/void answers.
"""

import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from app.payments.signing import sign


class Charge(BaseModel):
    reference: str
    amount: str
    token: str


class Control(BaseModel):
    charge: str | None = None  # None (the token decides), "503": the provider is down
    status: str | None = None  # None (honest), "503", "processing", "not_found"
    void: str | None = None  # None (honest), "503"
    hang_seconds: float = 1.5
    # None, "503", "timeout_no_create", "create_then_timeout"
    shipping: str | None = None
    notifications: str | None = None  # None, "503"


class SendWebhook(BaseModel):
    url: str  # where our API listens, e.g. http://127.0.0.1:8000/webhooks/payments
    reference: str
    outcome: str
    amount: str
    event_id: str | None = None
    copies: int = 1  # sent at the same moment, to test duplicates


class NewShipment(BaseModel):
    reference: str
    order_id: int


class Notification(BaseModel):
    order_id: int
    kind: str


def create_app() -> FastAPI:
    app = FastAPI(title="Fake payment provider")
    lock = threading.Lock()
    records: dict[str, str] = {}  # reference -> succeeded | declined | voided
    state = {"control": Control(), "charged": [], "charge_calls": 0}
    failed_once: set[str] = set()

    @app.post("/charges")
    def charge(data: Charge, idempotency_key: str = Header()):
        if idempotency_key != data.reference:
            raise HTTPException(400, "Idempotency-Key must be the reference")
        hang = state["control"].hang_seconds
        with lock:
            state["charge_calls"] += 1
        if state["control"].charge == "503":
            raise HTTPException(503, "unavailable")
        with lock:
            if data.reference in records:  # same reference never charges twice; voided stays voided
                return {"status": records[data.reference]}
        if data.token == "tok_timeout_no_charge":  # the request is lost: nothing happens
            time.sleep(hang)
            raise HTTPException(504, "lost")
        if data.token == "tok_503":
            raise HTTPException(503, "unavailable")
        with lock:
            first_503 = data.token in ("tok_503_once", "tok_charge_then_503") and data.reference not in failed_once
            failed_once.add(data.reference)
        if data.token == "tok_503_once" and first_503:
            raise HTTPException(503, "unavailable")
        with lock:
            outcome = records.setdefault(data.reference, "declined" if data.token == "tok_decline" else "succeeded")
            if outcome == "succeeded":
                state["charged"].append(data.reference)
        if data.token == "tok_charge_then_timeout":  # money taken, answer too late
            time.sleep(hang)
        if data.token == "tok_charge_then_503" and first_503:  # a misleading 503: it DID charge
            raise HTTPException(503, "unavailable")
        return {"status": outcome}

    @app.get("/charges/{reference}")
    def status(reference: str):
        mode = state["control"].status
        if mode == "503":
            raise HTTPException(503, "unavailable")
        if mode:
            return {"status": mode}
        return {"status": records.get(reference, "not_found")}

    @app.post("/charges/{reference}/void")
    def void(reference: str):
        if state["control"].void == "503":
            raise HTTPException(503, "unavailable")
        with lock:
            if records.get(reference) == "succeeded":
                return {"status": "succeeded"}
            records[reference] = "voided"
        return {"status": "voided"}

    shipments: dict[str, str] = {}  # reference -> tracking number
    create_calls = [0]
    notifications: dict[str, int] = {}  # idempotency key -> order id

    @app.post("/shipments")
    def create_shipment(data: NewShipment, idempotency_key: str = Header()):
        control = state["control"]
        with lock:
            create_calls[0] += 1
        if control.shipping == "503":
            raise HTTPException(503, "unavailable")
        if control.shipping == "timeout_no_create":
            time.sleep(control.hang_seconds)
            raise HTTPException(504, "lost")
        with lock:
            tracking = shipments.setdefault(idempotency_key, f"TRK-{len(shipments) + 1}")  # once per key
        if control.shipping == "create_then_timeout":
            time.sleep(control.hang_seconds)
        return {"status": "created", "tracking_number": tracking}

    @app.get("/shipments/{reference}")
    def get_shipment(reference: str):
        if state["control"].shipping == "503":
            raise HTTPException(503, "unavailable")
        if reference not in shipments:
            return {"status": "not_found"}
        return {"status": "created", "tracking_number": shipments[reference]}

    @app.post("/notifications")
    def notification(data: Notification, idempotency_key: str = Header()):
        if state["control"].notifications == "503":
            raise HTTPException(503, "unavailable")
        with lock:
            notifications.setdefault(idempotency_key, data.order_id)  # the receiver deduplicates
        return {"status": "accepted"}

    @app.get("/_shipping_ledger")
    def shipping_ledger():
        return {"shipments": shipments, "create_calls": create_calls[0], "notifications": notifications}

    @app.post("/_webhook")
    def webhook(data: SendWebhook):
        event = data.model_dump(include={"reference", "outcome", "amount"})
        event["event_id"] = data.event_id or f"evt_{uuid.uuid4().hex}"
        body = json.dumps(event).encode()
        timestamp = str(int(time.time()))  # signed anew on every delivery
        headers = {
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": sign(os.environ["PAYMENT_WEBHOOK_SECRET"], timestamp, body),
        }
        with httpx.Client(trust_env=False, timeout=30) as client, ThreadPoolExecutor(data.copies) as pool:
            send = lambda _: client.post(data.url, content=body, headers=headers)  # noqa: E731
            responses = list(pool.map(send, range(data.copies)))
        return {"responses": [[r.status_code, r.json()] for r in responses]}

    @app.post("/_control")
    def control(data: Control):
        state["control"] = data
        return {}

    @app.post("/_reset")
    def reset():
        records.clear()
        failed_once.clear()
        shipments.clear()
        notifications.clear()
        create_calls[0] = 0
        state.update(control=Control(), charged=[], charge_calls=0)
        return {}

    @app.get("/_ledger")
    def ledger():
        return {"charged": state["charged"], "charge_calls": state["charge_calls"]}

    return app


if __name__ == "__main__":
    import uvicorn
    from dotenv import load_dotenv

    load_dotenv()  # for PAYMENT_WEBHOOK_SECRET

    # 0.0.0.0 only inside a container, where compose decides who can reach it.
    uvicorn.run(create_app(), host=os.environ.get("FAKE_PROVIDER_HOST", "127.0.0.1"), port=8100)
