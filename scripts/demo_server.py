"""The whole demo in one container, for a free host: page, API, workers, fake providers and PostgreSQL.

    python -m scripts.demo_server prepare   # while the image is built: an empty database, demo data, a few orders
    python -m scripts.demo_server           # serves on $PORT

For showing the project only. Nothing is kept: every start begins with the data in the image. A real installation runs
these parts separately (compose.yaml). One process with threads, because free hosts give about 512 MB.
"""

import logging
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

DATA = Path(os.environ.get("DEMO_DATA", "/demo"))
PAGE = Path(os.environ.get("DEMO_PAGE", "/app/page"))
PORT = int(os.environ.get("PORT", "8000"))
HEADERS = {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
           # As in frontend/nginx.conf, where the reasons are. The API is on the same address here.
           "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; font-src 'self' data:; "
           "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"}


def configure():
    os.environ.update(
        DATABASE_URL=f"postgresql+psycopg://stockflow@/stockflow?host={DATA}",  # a socket: no network, no password
        SECRET_KEY=secrets.token_urlsafe(48),
        PAYMENT_WEBHOOK_SECRET=secrets.token_urlsafe(48),
        PAYMENT_PROVIDER_URL="http://127.0.0.1:8100",
        SHIPPING_PROVIDER_URL="http://127.0.0.1:8100",
        IMPORT_DIR=str(DATA / "imports"),
        DEMO_SKIP_CONFIRMATION="true",  # no mail server here, and visitors should be able to make a company
        # Render tells a service its own address.
        FRONTEND_ORIGIN=os.environ.get("RENDER_EXTERNAL_URL", f"http://127.0.0.1:{PORT}"),
    )


def tool(name: str) -> str:
    found = shutil.which(name) or next(iter(sorted(Path("/usr/lib/postgresql").glob(f"*/bin/{name}"), reverse=True)), None)
    if not found:
        sys.exit(f"{name} is not installed")
    return str(found)


def start_database() -> subprocess.Popen:
    # Losing data in a crash is fine here, so nothing waits for the disk.
    settings = {"listen_addresses": "", "unix_socket_directories": DATA, "shared_buffers": "24MB", "max_connections": 25,
                "fsync": "off", "synchronous_commit": "off", "full_page_writes": "off", "autovacuum_max_workers": 1}
    process = subprocess.Popen([tool("postgres"), "-D", DATA / "pg", *(f"--{k}={v}" for k, v in settings.items())])
    for _ in range(600):
        if process.poll() is not None:
            break
        if subprocess.run([tool("pg_isready"), "-q", "-h", DATA], check=False).returncode == 0:
            return process
        time.sleep(0.2)
    sys.exit("the database did not start")


class Site:
    """/api/... is the API; everything else is the page. One address, so the session cookie is never cross-site."""

    def __init__(self, api, page):
        self.api, self.page = api, page

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            path = scope["path"][len("/api"):]
            scope = {**scope, "path": path, "raw_path": path.encode(), "root_path": "/api"}
            # On Render every request comes through Cloudflare, which sets this header itself. X-Forwarded-For would
            # not do: its first entry is whatever the visitor sent, a way around the sign-in limits.
            visitor = dict(scope["headers"]).get(b"cf-connecting-ip")
            if visitor and os.environ.get("RENDER"):
                scope["client"] = (visitor.decode("latin-1"), 0)
            return await self.api(scope, receive, send)
        if scope["type"] == "http":
            return await self.page(scope, receive, send)
        return await self.api(scope, receive, send)


def page():
    from starlette.applications import Starlette
    from starlette.exceptions import HTTPException
    from starlette.routing import Mount
    from starlette.staticfiles import StaticFiles

    class Page(StaticFiles):
        async def get_response(self, path, scope):
            try:
                response = await super().get_response(path, scope)
            except HTTPException as error:
                if error.status_code != 404 or path.startswith("assets"):
                    raise
                response = await super().get_response("index.html", scope)  # /orders/7 is a screen, not a file
            response.headers.update(HEADERS)
            return response

    return Starlette(routes=[Mount("/", Page(directory=PAGE, html=True))])


def server(application, host: str, port: int):
    import uvicorn

    return uvicorn.Server(uvicorn.Config(application, host=host, port=port, log_level="warning"))


def start_parts():
    """Imported here, because the modules read the environment when they load."""
    from app.imports import service as imports
    from app.main import app
    from app.payments import fake_provider
    from app.payments import service as payments
    from app.shipping import service as shipping

    provider = server(fake_provider.create_app(), "127.0.0.1", 8100)  # inside only: it has no login
    for work in (provider.run, payments.run_forever, shipping.run_forever, imports.run_forever):
        threading.Thread(target=work, daemon=True).start()
    return Site(app, page())


def some_orders():
    """So that a visitor finds orders in different states, one of them waiting for a decision."""
    import httpx
    from sqlalchemy import text

    from app.db import engine

    with httpx.Client(base_url=f"http://127.0.0.1:{PORT}/api", timeout=20, trust_env=False) as client:
        for _ in range(100):
            try:
                if client.get("/ready").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        login = client.post("/auth/login", json={"email": "admin@noor.example.com", "password": "demo-pass-123"})
        client.headers["Authorization"] = f"Bearer {login.raise_for_status().json()['access_token']}"
        warehouse = client.get("/warehouses").json()[0]["id"]
        products = {p["sku"]: p["id"] for p in client.get("/products").json()}

        def order(token: str, **quantities) -> int:
            created = client.post("/orders", headers={"Idempotency-Key": uuid.uuid4().hex}, json={
                "warehouse_id": warehouse, "payment_token": token,
                "items": [{"product_id": products[sku.replace("_", "-")], "quantity": n} for sku, n in quantities.items()]})
            number = created.raise_for_status().json()["id"]
            for _ in range(150):
                if client.get(f"/orders/{number}").json()["status"] in ("shipped", "payment_failed"):
                    return number
                time.sleep(0.2)
            sys.exit(f"demo order {number} did not finish")

        order("tok_ok", A_100=2, C_300=2)
        order("tok_decline", A_100=1)
        disputed = order("tok_ok", C_300=1)
        order("tok_ok", B_200=94)
        order("tok_ok", A_100=1, B_200=1)
        with engine.connect() as db:
            reference, amount = db.execute(
                text("SELECT reference, amount FROM payment_attempts WHERE order_id = :id"), {"id": disputed}).one()
        httpx.post("http://127.0.0.1:8100/_webhook", trust_env=False, timeout=20, json={
            "url": f"http://127.0.0.1:{PORT}/api/webhooks/payments", "reference": reference, "outcome": "declined",
            "amount": str(amount)}).raise_for_status()
        if client.get(f"/orders/{disputed}").json()["status"] != "payment_conflict":
            sys.exit("the demo conflict was not made")


def prepare():
    (DATA / "imports").mkdir(parents=True, exist_ok=True)
    subprocess.run([tool("initdb"), "-D", DATA / "pg", "-U", "stockflow", "--auth=trust", "--encoding=UTF8",
                    "--locale=C.UTF-8", "--no-sync"], check=True, stdout=subprocess.DEVNULL)
    database = start_database()
    try:
        subprocess.run([tool("createdb"), "-h", DATA, "-U", "stockflow", "stockflow"], check=True)
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        subprocess.run([sys.executable, "-m", "scripts.demo_seed"], check=True)
        web = server(start_parts(), "127.0.0.1", PORT)
        threading.Thread(target=web.run, daemon=True).start()
        some_orders()
        time.sleep(3)  # let the last notification be sent
    finally:
        database.send_signal(signal.SIGINT)  # "fast": disconnect everyone and write everything
        database.wait(60)


def serve():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so that "finally" below runs when the host stops us
    database = start_database()

    def stop_with_database():
        database.wait()
        os._exit(1)  # without its database the demo is of no use; the host starts it again

    try:
        site = start_parts()
        threading.Thread(target=stop_with_database, daemon=True).start()
        server(site, "0.0.0.0", PORT).run()  # until the host stops it
    finally:
        database.send_signal(signal.SIGINT)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    configure()
    prepare() if sys.argv[1:] == ["prepare"] else serve()
