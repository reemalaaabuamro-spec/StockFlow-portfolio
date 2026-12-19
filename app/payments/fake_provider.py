"""A pretend payment provider, as a separate HTTP service. For development and tests only.

    python -m app.payments.fake_provider        # listens on 127.0.0.1:8100

The payment token picks what happens to a charge; POST /_control changes status/void answers.
"""

import threading
import time

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


class Charge(BaseModel):
    reference: str
    amount: str
    token: str


class Control(BaseModel):
    charge: str | None = None  # None (the token decides), "503": the provider is down
    status: str | None = None  # None (honest), "503", "processing", "not_found"
    void: str | None = None  # None (honest), "503"
    hang_seconds: float = 1.5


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

    @app.post("/_control")
    def control(data: Control):
        state["control"] = data
        return {}

    @app.post("/_reset")
    def reset():
        records.clear()
        failed_once.clear()
        state.update(control=Control(), charged=[], charge_calls=0)
        return {}

    @app.get("/_ledger")
    def ledger():
        return {"charged": state["charged"], "charge_calls": state["charge_calls"]}

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8100)
