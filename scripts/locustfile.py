"""The order list as different companies use it. Started by scripts/bench_load.py, which passes one
admin token per company in BENCH_TOKENS and the far page's cursor in
BENCH_FAR_CURSOR. Think time is 1-5 s; BENCH_NO_WAIT=1 makes it a stress test.
"""

import json
import os
import random

from locust import FastHttpUser, between, constant, task

TOKENS = json.loads(os.environ["BENCH_TOKENS"])
SMALL, MEDIUM, GIANT = list(range(7, 101)), list(range(2, 7)), [1]

# name: (weight, companies, query string)
CASES = {
    "small, first page": (50, SMALL, ""),
    "medium, first page": (20, MEDIUM, ""),
    "giant, first page": (18, GIANT, ""),
    "giant, payment_conflict": (7, GIANT, "?status=payment_conflict"),
    "giant, after 400000 orders": (5, GIANT, f"?cursor={os.environ['BENCH_FAR_CURSOR']}"),
}


class Reader(FastHttpUser):
    wait_time = constant(0) if os.environ.get("BENCH_NO_WAIT") else between(1, 5)

    @task
    def list_orders(self):
        [name] = random.choices(list(CASES), weights=[c[0] for c in CASES.values()])
        _, companies, query = CASES[name]
        headers = {"Authorization": f"Bearer {TOKENS[str(random.choice(companies))]}"}
        self.client.get(f"/orders{query}", headers=headers, name=name)
