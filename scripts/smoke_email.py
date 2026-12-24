"""Against a running `docker compose up`: a new account gets an email, and only its link lets it in.

    python scripts/smoke_email.py        (needs httpx; reads the email from Mailpit's HTTP API)

Registers a company with a made-up address, checks that signing in is refused, fetches the email from
Mailpit (http://127.0.0.1:8025), opens its link the way the web page does, and signs in.
"""

import re
import sys
import time
import uuid

import httpx

API = "http://127.0.0.1:8000"
MAILPIT = "http://127.0.0.1:8025"


def fail(message: str):
    sys.exit(f"FAILED: {message}")


def main():
    address = f"smoke-{uuid.uuid4().hex[:10]}@smoke.example.com"
    password = "smoke-pass-123"
    with httpx.Client(timeout=15, trust_env=False) as http:
        registered = http.post(f"{API}/auth/register", json={"organization_name": "Smoke", "name": "Smoke", "email": address, "password": password})
        if registered.status_code != 202 or "access_token" in registered.text:
            fail(f"register answered {registered.status_code}: {registered.text[:200]}")
        before = http.post(f"{API}/auth/login", json={"email": address, "password": password})
        if before.status_code != 403:
            fail(f"an unconfirmed account got {before.status_code} instead of 403")

        message_id = None
        for _ in range(30):  # the email is sent after the answer, so it may take a moment
            found = http.get(f"{MAILPIT}/api/v1/search", params={"query": f"to:{address}"}).json()
            if found.get("messages"):
                message_id = found["messages"][0]["ID"]
                break
            time.sleep(1)
        if message_id is None:
            fail("no email arrived in Mailpit")
        text = http.get(f"{MAILPIT}/api/v1/message/{message_id}").json()["Text"]
        link = re.search(r"(http://\S+)/confirm#code=([\w-]+)", text)
        if link is None:
            fail("the email has no confirmation link")

        code = link.group(2)
        if http.post(f"{API}/auth/confirm", json={"code": code, "password": "not-" + password}).status_code != 401:
            fail("the link worked without the right password")
        confirmed = http.post(f"{API}/auth/confirm", json={"code": code, "password": password})
        if confirmed.status_code != 204:
            fail(f"confirming answered {confirmed.status_code}")
        if http.post(f"{API}/auth/confirm", json={"code": code, "password": password}).status_code != 404:
            fail("the code worked twice")
        after = http.post(f"{API}/auth/login", json={"email": address, "password": password})
        if after.status_code != 200:
            fail(f"a confirmed account got {after.status_code}")
    print("OK: unconfirmed refused, email received, link confirmed once, signed in")


if __name__ == "__main__":
    main()
