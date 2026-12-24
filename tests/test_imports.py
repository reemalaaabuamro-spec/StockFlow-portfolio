"""CSV import: partial failures, repeated files, crashes, lost leases."""

import csv
import io
from decimal import Decimal
import os
import subprocess
import sys
import threading
import time

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.catalog.models import Product
from app.db import engine
from app.imports import service
from app.imports.models import ImportJob, ImportRowError, ImportSeenSku


@pytest.fixture(autouse=True)
def small_batches(tmp_path, monkeypatch):
    monkeypatch.setenv("IMPORT_DIR", str(tmp_path / "imports"))
    monkeypatch.setenv("IMPORT_BATCH_SIZE", "3")  # many batches even for small files


def make_csv(rows, header="sku,name,price"):
    return header + "\n" + "\n".join(rows) + "\n"


def upload(client, headers, content, name="products.csv"):
    response = client.post("/imports", files={"file": (name, content, "text/csv")}, headers=headers)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def import_file(client, headers, content):
    job_id = upload(client, headers, content)
    service.run_pending()
    return client.get(f"/imports/{job_id}", headers=headers).json()


def products(client, headers):
    listed = client.get("/products?limit=100", headers=headers).json()
    return {p["sku"]: p["price"] for p in listed}


def job_row(job_id):
    with Session(engine) as db:
        job = db.get(ImportJob, job_id)
        db.expunge(job)
        return job


def count(model):
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(model))


def test_import_creates_products_and_reports_the_result(client, register):
    noor = register("Noor", "admin@noor.example.com")
    report = import_file(client, noor, make_csv(["A-1,Laptop,500.00", "A-2,Mouse,20", "A-3,Cable,5.5"]))

    assert report["status"] == "completed"
    assert report["progress_percent"] == 100
    assert (report["created"], report["updated"], report["unchanged"], report["rejected"]) == (3, 0, 0, 0)
    assert products(client, noor) == {"A-1": "500.00", "A-2": "20.00", "A-3": "5.50"}


def test_existing_products_are_updated_and_the_report_separates_new_changed_unchanged(client, register):
    noor = register("Noor", "admin@noor.example.com")
    import_file(client, noor, make_csv(["A-1,Laptop,500", "A-2,Mouse,20", "A-3,Cable,5"]))

    report = import_file(client, noor, make_csv(["A-1,Laptop,550", "A-2,Mouse,20", "A-4,Screen,300"]))

    assert (report["created"], report["updated"], report["unchanged"]) == (1, 1, 1)
    assert products(client, noor) == {"A-1": "550.00", "A-2": "20.00", "A-3": "5.00", "A-4": "300.00"}


def test_importing_the_same_file_twice_creates_no_duplicates(client, register):
    noor = register("Noor", "admin@noor.example.com")
    content = make_csv([f"S-{i},Item {i},{i}.00" for i in range(1, 11)])

    first = import_file(client, noor, content)
    second = import_file(client, noor, content)

    assert first["created"] == 10
    assert (second["created"], second["updated"], second["unchanged"]) == (0, 0, 10)
    assert len(products(client, noor)) == 10


def test_bad_rows_are_rejected_with_their_line_and_the_rest_is_imported(client, register):
    noor = register("Noor", "admin@noor.example.com")
    content = make_csv(
        [
            "A-1,Laptop,500",  # line 2: ok
            "A-2,Mouse,-5",  # line 3: negative price
            ",NoSku,10",  # line 4: empty SKU
            "A-3,Cable,abc",  # line 5: not a number
            "A-4,Short",  # line 6: too few columns
            "A-5,Screen,300",  # line 7: ok
            "A-6,Case,1,extra",  # line 8: too many columns
        ]
    )

    report = import_file(client, noor, content)

    assert (report["created"], report["rejected"]) == (2, 5)
    assert set(products(client, noor)) == {"A-1", "A-5"}
    errors = client.get(f"/imports/{report['id']}/errors", headers=noor).json()
    assert [e["line_number"] for e in errors] == [3, 4, 5, 6, 8]
    assert "price" in errors[0]["reason"] and "sku" in errors[1]["reason"]
    assert errors[3]["reason"] == "too few columns" and errors[4]["reason"] == "too many columns"


def test_repeated_sku_in_one_file_is_rejected_even_across_batches(client, register):
    noor = register("Noor", "admin@noor.example.com")
    # Batch size is 3: line 2 and line 9 are in different batches.
    rows = ["A-1,First,10", "B-1,B,1", "B-2,B,1", "B-3,B,1", "B-4,B,1", "B-5,B,1", "B-6,B,1", "A-1,Second,99"]

    report = import_file(client, noor, make_csv(rows))

    assert (report["created"], report["rejected"]) == (7, 1)
    assert products(client, noor)["A-1"] == "10.00"  # the first one won
    error = client.get(f"/imports/{report['id']}/errors", headers=noor).json()[0]
    assert error["line_number"] == 9 and "first seen on line 2" in error["reason"]


def test_deleted_sku_gets_a_new_product_and_the_old_one_stays_deleted(client, register):
    noor = register("Noor", "admin@noor.example.com")
    old = client.post("/products", json={"sku": "A-1", "name": "Old", "price": "1"}, headers=noor).json()
    client.delete(f"/products/{old['id']}", headers=noor)

    report = import_file(client, noor, make_csv(["A-1,New,5"]))

    assert (report["created"], report["updated"]) == (1, 0)
    listed = client.get("/products", headers=noor).json()
    assert [(p["name"], p["id"] != old["id"]) for p in listed] == [("New", True)]
    with Session(engine) as db:
        assert db.get(Product, old["id"]).deleted_at is not None


def test_errors_can_be_downloaded_fixed_and_uploaded_again(client, register):
    noor = register("Noor", "admin@noor.example.com")
    report = import_file(client, noor, make_csv(["A-1,Laptop,500", "A-2,Mouse,-5", "A-3,Cable,x"]))

    download = client.get(f"/imports/{report['id']}/errors.csv", headers=noor)
    assert download.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(download.text)))
    assert [r["line_number"] for r in rows] == ["3", "4"]

    # Fix the prices and keep the extra columns as they were downloaded.
    fixed = "".join(f"{r['sku']},{r['name']},10,{r['line_number']},{r['reason']}\n" for r in rows)
    again = import_file(client, noor, "sku,name,price,line_number,reason\n" + fixed)

    assert (again["created"], again["rejected"]) == (2, 0)  # extra columns are ignored
    assert set(products(client, noor)) == {"A-1", "A-2", "A-3"}


def test_file_without_the_required_columns_fails_the_job(client, register):
    noor = register("Noor", "admin@noor.example.com")
    report = import_file(client, noor, make_csv(["A-1,Laptop"], header="sku,name"))

    assert report["status"] == "failed"
    assert "price" in report["error_message"]
    assert count(Product) == 0


def test_progress_is_visible_while_the_job_is_running(client, register):
    noor = register("Noor", "admin@noor.example.com")
    job_id = upload(client, noor, make_csv([f"S-{i},Item,1" for i in range(10)]))

    class Stop(Exception):
        pass

    def stop_after_two(batch_number):
        if batch_number == 2:
            raise Stop()

    worker = service.new_worker_id()
    service.claim_next(worker)
    with pytest.raises(Stop):
        service.process_job(job_id, worker, after_batch=stop_after_two)

    view = client.get(f"/imports/{job_id}", headers=noor).json()
    assert view["status"] == "running"
    assert (view["rows_done"], view["total_rows"], view["progress_percent"]) == (6, 10, 60.0)


def crash_then_recover(client, noor, content, crash_after_batch):
    job_id = upload(client, noor, content)

    class Crash(Exception):
        pass

    def die(batch_number):
        if batch_number == crash_after_batch:
            raise Crash()

    worker = service.new_worker_id()
    service.claim_next(worker)
    with pytest.raises(Crash):
        service.process_job(job_id, worker, after_batch=die)  # the "worker" dies here, mid-file
    assert job_row(job_id).status == "running"

    # Nobody can take it while the dead worker's heartbeat is fresh.
    assert service.claim_next("other") is None
    with Session(engine) as db:  # time passes: the heartbeat becomes stale
        db.execute(update(ImportJob).values(heartbeat_at=func.now() - text("interval '1 hour'")))
        db.commit()
    assert service.claim_next("rescuer") == job_id
    service.process_job(job_id, "rescuer")
    return job_id


def test_a_dead_worker_is_replaced_and_the_import_finishes_correctly(client, register):
    noor = register("Noor", "admin@noor.example.com")
    rows = [f"S-{i},Item {i},{i}" for i in range(1, 21)]
    rows[4] = "BAD,Bad,-1"  # line 6, handled before the crash
    rows[15] = "BAD2,Bad,-1"  # line 17, handled after the crash
    rows[18] = "S-1,Repeat,9"  # line 20: repeats a SKU seen before the crash

    job_id = crash_then_recover(client, noor, make_csv(rows), crash_after_batch=3)

    view = client.get(f"/imports/{job_id}", headers=noor).json()
    assert view["status"] == "completed"
    assert (view["created"], view["rejected"]) == (17, 3)
    assert count(Product) == 17  # nothing lost, nothing doubled
    assert [e["line_number"] for e in client.get(f"/imports/{job_id}/errors", headers=noor).json()] == [6, 17, 20]
    assert count(ImportRowError) == 3
    assert count(ImportSeenSku) == 0  # cleaned up at the end
    assert job_row(job_id).attempts == 1  # the second worker made progress, so the count started again


def test_a_crash_inside_a_batch_leaves_no_half_batch(client, register, monkeypatch):
    noor = register("Noor", "admin@noor.example.com")
    job_id = upload(client, noor, make_csv([f"S-{i},Item,1" for i in range(1, 10)]))
    worker = service.new_worker_id()
    service.claim_next(worker)

    real = service._validate
    calls = {"n": 0}

    def explode_on_the_5th_row(row):
        calls["n"] += 1
        if calls["n"] == 5:  # inside batch 2, after batch 1 committed
            raise RuntimeError("worker died mid-batch")
        return real(row)

    monkeypatch.setattr(service, "_validate", explode_on_the_5th_row)
    with pytest.raises(RuntimeError):
        service.process_job(job_id, worker)

    assert job_row(job_id).rows_done == 3  # only batch 1
    assert count(Product) == 3
    assert count(ImportSeenSku) == 3  # the seen set matches the products exactly


def test_a_worker_that_lost_its_lease_cannot_write(client, register):
    noor = register("Noor", "admin@noor.example.com")
    job_id = upload(client, noor, make_csv([f"S-{i},Item,1" for i in range(1, 10)]))
    slow = service.new_worker_id()
    service.claim_next(slow)

    def rescued_while_slow(batch_number):
        if batch_number == 1:  # the slow worker pauses (GC, network...); its lease expires
            with Session(engine) as db:
                db.execute(update(ImportJob).values(heartbeat_at=func.now() - text("interval '1 hour'")))
                db.commit()
            assert service.claim_next("fast") == job_id  # claimed, still running, not finished

    service.process_job(job_id, slow, after_batch=rescued_while_slow)  # next batch must be refused

    job = job_row(job_id)
    assert (job.status, job.claimed_by, job.rows_done) == ("running", "fast", 3)  # the slow worker wrote nothing more
    assert count(Product) == 3

    service.process_job(job_id, "fast")  # the new owner continues from row 3
    view = client.get(f"/imports/{job_id}", headers=noor).json()
    assert (view["status"], view["created"], view["rejected"]) == ("completed", 9, 0)
    assert count(Product) == 9


def test_two_workers_never_take_the_same_job(client, register):
    noor = register("Noor", "admin@noor.example.com")
    upload(client, noor, make_csv(["A-1,A,1"]))
    upload(client, noor, make_csv(["B-1,B,1"]))

    first, second, third = service.claim_next("w1"), service.claim_next("w2"), service.claim_next("w3")

    assert {first, second} == {1, 2} and third is None


def test_a_job_that_keeps_killing_its_worker_is_failed_not_retried_forever(client, register, monkeypatch):
    noor = register("Noor", "admin@noor.example.com")
    job_id = upload(client, noor, make_csv(["A-1,A,1"]))
    monkeypatch.setenv("IMPORT_LEASE_SECONDS", "0")  # every running job counts as abandoned

    def poison(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(service, "_run_batch", poison)
    for attempt in range(service.MAX_ATTEMPTS):
        worker = service.new_worker_id()
        assert service.claim_next(worker) == job_id
        with pytest.raises(RuntimeError):
            service.process_job(job_id, worker)

    assert service.claim_next("next") is None
    job = job_row(job_id)
    assert job.status == "failed" and "3 attempts" in job.error_message


def test_restarts_do_not_fail_a_job_that_moves_forward(client, register, monkeypatch):
    noor = register("Noor", "admin@noor.example.com")
    job_id = upload(client, noor, make_csv([f"S-{i:02},Item,1" for i in range(18)]))  # 6 batches of 3
    monkeypatch.setenv("IMPORT_LEASE_SECONDS", "0")

    def restart(batch_number):
        raise RuntimeError("the worker was restarted")

    for _ in range(6):
        worker = service.new_worker_id()
        assert service.claim_next(worker) == job_id
        with pytest.raises(RuntimeError):
            service.process_job(job_id, worker, after_batch=restart)
    service.run_pending()

    job = job_row(job_id)
    assert (job.status, job.rows_done, job.created_count) == ("completed", 18, 18)


def test_the_worker_outlives_a_database_that_does_not_answer(monkeypatch):
    class Stop(BaseException):
        pass

    calls = []

    def claim(worker_id):
        calls.append(worker_id)
        if len(calls) == 3:
            raise Stop  # only to leave the endless loop
        raise RuntimeError("connection refused")

    monkeypatch.setattr(service, "claim_next", claim)
    with pytest.raises(Stop):
        service.run_forever(poll_seconds=0)
    assert len(calls) == 3


def test_products_are_locked_in_sku_order_whatever_the_file_order(client, register):
    """Two imports that lock shared products in different orders deadlock. The test holds the first SKU: an import
    whose file lists it last must wait there, holding none of the others."""
    noor = register("Noor", "admin@noor.example.com")
    import_file(client, noor, make_csv(["A,Item,1", "B,Item,1", "C,Item,1"]))
    job_id = upload(client, noor, make_csv(["C,Item,2", "B,Item,2", "A,Item,2"]))
    worker = service.new_worker_id()
    assert service.claim_next(worker) == job_id
    waiting = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
    thread = threading.Thread(target=service.process_job, args=(job_id, worker))

    with engine.connect() as holder:
        holder.execute(text("SELECT id FROM products WHERE sku = 'A' FOR UPDATE"))
        thread.start()
        try:
            for _ in range(200):
                with engine.connect() as watcher:
                    if watcher.scalar(waiting) == 1:
                        break
                time.sleep(0.05)
            else:
                pytest.fail("the import never waited for the held product")
            with engine.connect() as other:
                free = other.scalars(text("SELECT sku FROM products WHERE sku <> 'A' FOR UPDATE SKIP LOCKED")).all()
        finally:
            holder.rollback()
            thread.join()

    assert sorted(free) == ["B", "C"]
    assert job_row(job_id).status == "completed"


def test_import_of_another_company_is_invisible_and_employees_cannot_upload(client, register):
    noor = register("Noor", "admin@noor.example.com")
    quds = register("Quds", "admin@quds.example.com")
    report = import_file(client, noor, make_csv(["A-1,Laptop,-1"]))

    for path in ("", "/errors", "/errors.csv"):
        assert client.get(f"/imports/{report['id']}{path}", headers=quds).status_code == 404

    with Session(engine) as db:
        db.execute(text("UPDATE memberships SET role = 'employee'"))
        db.commit()
    response = client.post("/imports", files={"file": ("a.csv", make_csv(["A-2,x,1"]), "text/csv")}, headers=noor)
    assert response.status_code == 403


def test_too_large_upload_is_rejected_and_leaves_no_file(client, register, monkeypatch, tmp_path):
    from app.imports import routes

    noor = register("Noor", "admin@noor.example.com")
    monkeypatch.setattr(routes, "MAX_UPLOAD_BYTES", 50)
    response = client.post("/imports", files={"file": ("a.csv", make_csv(["A-1,x,1"] * 20), "text/csv")}, headers=noor)

    assert response.status_code == 413
    assert count(ImportJob) == 0
    assert list((tmp_path / "imports").glob("*.csv")) == []


def test_killing_the_worker_process_for_real_still_gives_a_correct_import(client, register, monkeypatch):
    """kill -9 equivalent: no cleanup code runs. A second worker finishes after the lease expires."""
    noor = register("Noor", "admin@noor.example.com")
    total = 20_000
    rows = [f"S-{i},Item {i},{i % 500}.50" for i in range(total)]
    rows[100] = "BAD,Bad,-1"
    rows[19_000] = "S-5,Repeat,1"
    job_id = upload(client, noor, make_csv(rows))
    env = {**os.environ, "IMPORT_BATCH_SIZE": "200", "IMPORT_LEASE_SECONDS": "2"}

    worker = subprocess.Popen([sys.executable, "-m", "app.imports.worker"], env=env, cwd=os.getcwd(),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            done = job_row(job_id).rows_done
            if done >= 2000:
                break
            time.sleep(0.02)
    finally:
        worker.kill()
        worker.wait()
    stopped_at = job_row(job_id).rows_done
    assert 0 < stopped_at < total, f"the worker finished or never started (rows_done={stopped_at})"
    assert job_row(job_id).status == "running"

    # Wait for the lease to expire by asking for the job (not by sleeping a fixed time): slow machines
    # just take longer, they do not fail.
    monkeypatch.setenv("IMPORT_BATCH_SIZE", "200")
    monkeypatch.setenv("IMPORT_LEASE_SECONDS", "2")
    rescuer = service.new_worker_id()
    deadline = time.monotonic() + 60
    while (claimed := service.claim_next(rescuer)) is None:
        assert time.monotonic() < deadline, "the abandoned job was never handed to a new worker"
        time.sleep(0.2)
    assert claimed == job_id
    batches_run = []
    service.process_job(job_id, rescuer, after_batch=batches_run.append)

    # The rescuer must continue from the last committed row, not start again: it runs exactly
    # the batches that were left (a restart from the top would run 100).
    assert len(batches_run) == -(-(total - stopped_at) // 200)

    job = job_row(job_id)
    assert job.status == "completed"
    assert (job.created_count, job.rejected_count) == (total - 2, 2)
    assert count(Product) == total - 2
    assert count(ImportRowError) == 2
    # Values, not just counts: every accepted row has the price from the file.
    expected = sum(Decimal(i % 500) + Decimal("0.5") for i in range(total) if i not in (100, 19_000))
    with Session(engine) as db:
        assert db.scalar(select(func.sum(Product.price))) == expected
