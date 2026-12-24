# ADR 0006 — CSV import with batches, a database queue and a lease

## Decision
- `POST /imports` stores the file on disk (streamed, sha256, 20 MB limit) and inserts an `import_jobs` row.
  A separate process (`python -m app.imports.worker`) imports it. No Redis/Celery yet.
- The file is read as a stream and processed in batches of 1000 rows. **Each batch is one transaction**
  that writes products, rejected lines (`import_errors`), seen SKUs (`import_seen_skus`) and the job's
  progress (`rows_done`, counters, heartbeat). A crash leaves the database with whole batches only.
- Resume = skip `rows_done` rows of the same stored file and continue.
- Products are upserted on (organization_id, sku) among live products. Identical rows are skipped and
  reported as "unchanged". A SKU repeated inside one file is rejected with the line of its first
  appearance, also across batches (`import_seen_skus`). A soft-deleted SKU gets a new product.
- Queue: `SELECT ... FOR UPDATE SKIP LOCKED` only at claim time (short transaction). A job is claimable
  when queued, or running with a heartbeat older than `IMPORT_LEASE_SECONDS` (60).
- Heartbeat is written by every batch, in the same transaction as the progress.
- Fencing: every batch first locks the job row and checks `claimed_by` and `status = running`. A worker
  that was slow and lost the job cannot write anything.
- Poison jobs: `attempts` is counted at claim and starts again at 1 with every finished batch; after 3
  attempts without progress the job is `failed`. (Before 2026-12-24, three restarts failed a healthy long import.)
- Products are written in SKU order, so two imports of one company cannot deadlock on the products they share.
- Rejected rows can be downloaded as CSV (sku,name,price + line_number,reason), fixed and uploaded again;
  extra columns are ignored.

## Alternatives not chosen
- One transaction for the whole file: a crash loses everything, long locks, big memory.
- Celery/Redis: a second system to run, and a broker visibility timeout can redeliver a task that is still
  running. Revisit in milestone 4 if a measured need appears.

## Evidence (tests/test_imports.py, scripts/bench_import.py)
- Dead worker mid-file and a second worker finishing: exact counts, no duplicate products or errors.
- Real `kill` of the worker process (20,000 rows): the job resumes and completes correctly.
- Lost-lease worker cannot write (test fails if the ownership check is removed).
- Measured on the developer machine (Windows, local PostgreSQL), synthetic data, batch 1000, 1% bad rows:
  | rows | first import | second import (same file) | peak memory |
  |---|---|---|---|
  | 10,000 | 1.7 s | 1.8 s, 0 created, 9,880 unchanged | 83 -> 93 MB |
  | 100,000 | 24.7 s | 21.8 s, 0 created, 98,800 unchanged | 83 -> 93 MB |
  Memory grew by the same ~10 MB for both sizes, so it does not depend on file size.
  Time grew 14.5x for 10x rows: a little worse than linear, not investigated further.

## Choosing the batch size (measured)
One run per size, same 100,000-row file (1% bad rows), first import only, same machine as above:

| batch size | total time | longest batch | peak memory (start 82 MB) |
|---|---|---|---|
| 100 | 24.9 s | 234 ms | 86 MB |
| 500 | 16.0 s | 250 ms | 89 MB |
| 1,000 | 15.1 s | 322 ms | 93 MB |
| 2,000 | 15.3 s | 438 ms | 96 MB |
| 5,000 | 16.1 s | 1,331 ms | 106 MB |
| 10,000 | 15.5 s | 1,724 ms | 122 MB |

Reading: small batches pay a fixed cost per transaction (100 is about 60% slower). From 500 up, time is flat,
while memory, the work lost on a crash and the time the job row stays locked all grow with the batch size.
The longest batch is far below the 60 s lease in every case.
Caution: the same 1,000 setting took 24.7 s in the earlier run and 15.1 s here, so single runs on this
machine vary a lot; the 500 vs 1,000 difference is inside that noise. The default stays 1,000
(`IMPORT_BATCH_SIZE`); repeat the runs before tuning further.

## Found while building
Building each batch with `insert().values([1000 dicts])` made SQLAlchemy compile and cache a new huge
statement every batch: batches got slower as the job went on (about 260 ms to 660 ms) and the 100,000-row
import took 58 s. Passing the rows as parameters (`execute(stmt, rows)`) built the statement once: 24.7 s.

## Known limits
- Heartbeat granularity is one batch: a batch longer than the lease lets another worker take the job
  (fencing keeps the data correct, the slow worker's batch is lost and redone).
- Error CSV is not protected against spreadsheet formula injection (values starting with = + - @).
- Uploaded files and seen SKUs of old jobs are never cleaned up; `import_seen_skus` is cleared on success only.
- The upload itself has no idempotency key: uploading twice makes two jobs (harmless: imports are upserts).
