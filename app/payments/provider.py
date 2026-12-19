"""Client for the (simulated) payment provider.

Every function returns the provider's status word, or None when we do not know what happened
(timeout, connection error, 5xx, nonsense). None never means "failed".
"""

import os
from decimal import Decimal

import httpx


def _call(method: str, path: str, body: dict | None = None) -> str | None:
    base = os.environ.get("PAYMENT_PROVIDER_URL", "http://127.0.0.1:8100")
    timeout = float(os.environ.get("PAYMENT_TIMEOUT_SECONDS", "10"))
    try:
        with httpx.Client(base_url=base, timeout=timeout, trust_env=False) as client:
            response = client.request(method, path, json=body)
        response.raise_for_status()
        return str(response.json()["status"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def charge(reference: str, amount: Decimal, token: str) -> str | None:
    return _call("POST", "/charges", {"reference": reference, "amount": str(amount), "token": token})


def status(reference: str) -> str | None:
    return _call("GET", f"/charges/{reference}")


def void(reference: str) -> str | None:
    return _call("POST", f"/charges/{reference}/void")
