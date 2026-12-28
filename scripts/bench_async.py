"""The same endpoint written in several ways, while the service it asks needs 100 ms to answer (docs/perf/async-vs-sync.md).

    python -m scripts.bench_async        # about a minute and a half; needs no database

One server process, one slow service, one load generator, each a process of its own.
"""

import asyncio
import http.client
import json
import random
import statistics
import subprocess
import sys
import threading
import time

SERVER, SLOW = 8321, 8322
WAIT = 0.1
SECONDS, ROUNDS = 2.0, 3
# "blocking" answers one request at a time, so more users only make it take longer.
CASES = [("blocking", 1), ("blocking", 40), ("threads", 1), ("threads", 40), ("threads", 100),
         ("async", 1), ("async", 40), ("async", 100), ("async-httpx", 40), ("async-httpx", 100)]


def slow_service():
    from fastapi import FastAPI

    app = FastAPI()

    @app.get("/")
    async def answer():
        await asyncio.sleep(WAIT)
        return {}

    return app


def server():
    from contextlib import asynccontextmanager

    import httpx
    from fastapi import FastAPI

    late: list[float] = []
    # Plain connections, one per thread or per waiting request: httpx has a cost of its own, measured apart.
    own, idle = threading.local(), []
    no_limit = httpx.Limits(max_connections=None, max_keepalive_connections=None)
    client = httpx.AsyncClient(trust_env=False, timeout=30, limits=no_limit)

    def ask_slowly():
        if not hasattr(own, "connection"):
            own.connection = http.client.HTTPConnection("127.0.0.1", SLOW)
        own.connection.request("GET", "/")
        own.connection.getresponse().read()

    async def watch():
        """How late does the event loop wake a task that asked for 10 ms?"""
        while True:
            start = time.perf_counter()
            await asyncio.sleep(0.01)
            late.append((time.perf_counter() - start - 0.01) * 1000)

    @asynccontextmanager
    async def life(_):
        task = asyncio.create_task(watch())
        yield
        task.cancel()

    app = FastAPI(lifespan=life)

    @app.get("/blocking")
    async def blocking():  # the mistake: a blocking call on the event loop
        ask_slowly()
        return {}

    @app.get("/threads")
    def threads():  # FastAPI runs a plain def in a thread (40 of them)
        ask_slowly()
        return {}

    @app.get("/async")
    async def nonblocking():
        connection = idle.pop() if idle else await asyncio.open_connection("127.0.0.1", SLOW)
        await ask(*connection, "/")
        idle.append(connection)
        return {}

    @app.get("/async-httpx")
    async def with_httpx():
        await client.get(f"http://127.0.0.1:{SLOW}/")
        return {}

    @app.get("/lag")
    async def lag():
        worst = max(late, default=0)
        late.clear()
        return {"max": worst}

    return app


async def ask(reader, writer, path: str) -> bytes:
    writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    head = await reader.readuntil(b"\r\n\r\n")
    assert b" 200 " in head.split(b"\r\n")[0], head
    size = next(int(line.split(b":")[1]) for line in head.lower().split(b"\r\n") if line.startswith(b"content-length"))
    return await reader.readexactly(size)


async def load(variant: str, users: int) -> dict:
    times, end = [], time.perf_counter() + SECONDS

    async def user():
        reader, writer = await asyncio.open_connection("127.0.0.1", SERVER)
        while time.perf_counter() < end:
            start = time.perf_counter()
            await ask(reader, writer, f"/{variant}")
            times.append((time.perf_counter() - start) * 1000)
        writer.close()

    async def lag() -> dict:
        reader, writer = await asyncio.open_connection("127.0.0.1", SERVER)
        answer = json.loads(await ask(reader, writer, "/lag"))
        writer.close()
        return answer

    await lag()  # forget what came before
    began = time.perf_counter()
    await asyncio.gather(*(user() for _ in range(users)))
    took = time.perf_counter() - began
    worst = (await lag())["max"]
    times.sort()
    return {"rps": len(times) / took, "p95": times[int(len(times) * 0.95)], "lag": worst}


def run():
    parts = [
        subprocess.Popen([sys.executable, "-m", "uvicorn", f"scripts.bench_async:{name}", "--factory", "--port", str(port),
                          "--log-level", "warning", "--timeout-keep-alive", "60"])
        for name, port in (("slow_service", SLOW), ("server", SERVER))
    ]
    try:
        time.sleep(3)
        results: dict = {}
        for number in range(ROUNDS):
            cases = list(CASES)
            random.Random(number).shuffle(cases)
            for case in cases:
                results.setdefault(case, []).append(asyncio.run(load(*case)))
        print("| endpoint | users | requests/s | p95 ms | worst event-loop lag ms |\n|---|---|---|---|---|")
        for case in CASES:
            cells = []
            for key in ("rps", "p95", "lag"):
                values = [r[key] for r in results[case]]
                cells.append(f"{statistics.median(values):.0f} ({min(values):.0f}-{max(values):.0f})")
            print(f"| {case[0]} | {case[1]} | " + " | ".join(cells) + " |")
    finally:
        for part in parts:
            part.terminate()


if __name__ == "__main__":
    run()
