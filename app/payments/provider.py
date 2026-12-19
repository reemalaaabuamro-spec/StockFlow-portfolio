"""Client for the (simulated) payment provider.

Every function returns the provider's status word, or None when we do not know what happened
(timeout, broken connection, 5xx, nonsense). None never means "failed".

All three can also return "unavailable": the provider said 503, or we never connected. For charge()
it means the charge was not executed and may be sent again (the reference is its idempotency key, so even
a wrong 503 cannot take the money twice). For status() and void() it only means we learned nothing.
"""

import os
from decimal import Decimal

import httpx


def _call(method: str, path: str, body=None, headers=None, not_executed: str | None = None) -> str | None:
    base = os.environ.get("PAYMENT_PROVIDER_URL", "http://127.0.0.1:8100")
    timeout = float(os.environ.get("PAYMENT_TIMEOUT_SECONDS", "10"))
    try:
        with httpx.Client(base_url=base, timeout=timeout, trust_env=False) as client:
            response = client.request(method, path, json=body, headers=headers)
        if response.status_code == 503:
            return not_executed
        response.raise_for_status()
        return str(response.json()["status"])
    except (httpx.ConnectError, httpx.ConnectTimeout):  # the request never left
        return not_executed
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def charge(reference: str, amount: Decimal, token: str) -> str | None:
    body = {"reference": reference, "amount": str(amount), "token": token}
    return _call("POST", "/charges", body, {"Idempotency-Key": reference}, not_executed="unavailable")


def status(reference: str) -> str | None:
    return _call("GET", f"/charges/{reference}", not_executed="unavailable")


def void(reference: str) -> str | None:
    return _call("POST", f"/charges/{reference}/void", not_executed="unavailable")
