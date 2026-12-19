"""Client for the (simulated) shipping and notification service.

create/lookup return (answer, tracking_number). answer: "created", "not_found" (lookup only),
"unavailable" (503 or never connected: a create did nothing, a lookup told us nothing) or None (we do not know).
"""

import os

import httpx


def _client() -> httpx.Client:
    base = os.environ.get("SHIPPING_PROVIDER_URL", "http://127.0.0.1:8100")
    timeout = float(os.environ.get("SHIPPING_TIMEOUT_SECONDS", "10"))
    return httpx.Client(base_url=base, timeout=timeout, trust_env=False)


def _call(method: str, path: str, not_executed: str | None = None, **request) -> tuple[str | None, str | None]:
    try:
        with _client() as client:
            response = client.request(method, path, **request)
        if response.status_code == 503:
            return not_executed, None
        response.raise_for_status()
        data = response.json()
        return str(data["status"]), data.get("tracking_number")
    except (httpx.ConnectError, httpx.ConnectTimeout):  # the request never left
        return not_executed, None
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None, None


def create(reference: str, order_id: int) -> tuple[str | None, str | None]:
    return _call(
        "POST", "/shipments", "unavailable",
        json={"reference": reference, "order_id": order_id}, headers={"Idempotency-Key": reference},
    )


def lookup(reference: str) -> tuple[str | None, str | None]:
    return _call("GET", f"/shipments/{reference}", "unavailable")


def notify(key: str, order_id: int, kind: str) -> bool:
    answer, _ = _call("POST", "/notifications", json={"order_id": order_id, "kind": kind}, headers={"Idempotency-Key": key})
    return answer == "accepted"
