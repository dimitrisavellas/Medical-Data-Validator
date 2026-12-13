# Clinical Data Validation Pipeline

## Overview
A FastAPI + PostgreSQL service that validates clinical CSV data with Pandera and Pydantic, quarantines invalid rows with per-row reasons, and records every step in an append-only, SHA-256 hash-chained audit trail that can be verified through an endpoint. Containerised with Docker, tested with pytest.

Python 3.11 | FastAPI | Pandas | Pandera | Pydantic | SQLAlchemy (async) | PostgreSQL | Loguru | Docker | Pytest

## How validation works
The CSV needs the columns `patient_id`, `visit_date`, `measurement`, `lab_test` and `notes`. Column names are trimmed, lower-cased and spaces become underscores before anything else.

Each row is checked in three steps, and every problem found is recorded as a reason for that row:

1. **Pandera (schema):** `patient_id` is `P` followed by three digits, `patient_id`, `visit_date` and `lab_test` are present, `measurement` is a number (it may be empty here), `lab_test` is one of the tests below. A missing column rejects the whole file with `400`.
2. **Duplicates:** rows that share `patient_id`, `visit_date` and `lab_test` are all quarantined, not just the second copy.
3. **Pydantic (rows with no reasons yet):** `visit_date` is an ISO date, `measurement` is present and inside the plausible range for its test, and for blood pressure the notes don't contradict the value: below 90 or above 140 with notes saying "normal", or 90-120 with notes saying "abnormal" (whole words, so "Abnormal" doesn't count as "normal").

| lab_test | min | max | unit |
|---|---|---|---|
| `blood_pressure` | 40 | 300 | mmHg |
| `glucose` | 20 | 1000 | mg/dL |
| `cholesterol` | 50 | 500 | mg/dL |

These bounds (inclusive) only catch data-entry errors. They are not clinical reference ranges.

Rows without reasons are **accepted**; the rest are **quarantined** as `{"row", "patient_id", "reasons"}`, where `row` is the line number in the CSV (the header is line 1). The response also contains `filename`, `input_hash`, `output_hash` and a `summary` with `total`, `accepted` and `quarantined` counts.

## How the audit trail works
Every upload writes these entries to the `audit_log` table:

| action | details | record_hash |
|---|---|---|
| `EXTRACT` | file name and row count | SHA-256 of the raw uploaded bytes |
| `VALIDATE` | the summary counts and the quarantined rows with their reasons | same as `EXTRACT` |
| `OUTPUT` | number of accepted records | SHA-256 of the accepted records as JSON |
| `REJECT` | the error message (only when the file is rejected after reading) | same as `EXTRACT` |

The entries form a chain. Each one stores `prev_hash` (the `entry_hash` of the entry before it, or 64 zeros for the first) and `entry_hash`, the SHA-256 of `prev_hash | timestamp | action | details | user | record_hash`. Changing any of those fields, or removing an entry from the middle, breaks the chain.

`GET /audit/verify` walks all entries in `id` order, recomputes every `entry_hash` and checks every link. It returns `{"valid": true/false, "entries_checked": n, "first_invalid_id": id or null}`.

On startup the service installs database triggers that reject `UPDATE` and `DELETE` on `audit_log` (PostgreSQL and SQLite). An admin with database access can still drop the trigger and edit rows. The chain makes such edits detectable, not impossible. It also cannot detect someone who rewrites an entry and recomputes every hash after it, or who deletes the newest entries, unless the latest `entry_hash` is kept somewhere outside the database.

## GxP concepts
This project is GxP-inspired: it shows how the data-integrity ideas used in regulated
pharma and clinical work map onto code. It is not a validated or certified system.

### ALCOA+ data integrity
| Principle | How the project addresses it | Limit |
|---|---|---|
| Attributable | Every audit entry has a `user` field | Always `system`; there is no login |
| Legible | Audit entries and JSON logs are structured and human-readable | |
| Contemporaneous | Each entry is timestamped (UTC) when the step happens | |
| Original | The raw uploaded bytes are hashed before any processing | The file itself is not stored |
| Accurate | Three validation layers: schema, duplicates, record and clinical rules | Ranges are plausibility bounds, not clinical ranges |
| Complete | Invalid rows are quarantined with reasons, never silently dropped | |
| Consistent | Every upload goes through the same steps and writes the same audit entries | |
| Enduring | Audit trail stored in PostgreSQL; UPDATE and DELETE are blocked | See the audit trail limits above |
| Available | `GET /audit/logs` and `GET /audit/verify` | |

### 21 CFR Part 11 concepts
| Concept | In this project |
|---|---|
| Time-stamped audit trail | Every pipeline step is recorded in `audit_log` |
| Record integrity | SHA-256 hash chain, verifiable with `/audit/verify` |
| Audit trail protection | Append-only database triggers |
| Access controls and electronic signatures | Not implemented |

### Computer system validation
- Validation rules are written down (this README) and version-controlled with the code
- Automated tests with pytest, including a tamper-detection test
- Reproducible environment with Docker

## Endpoints
| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/validate/upload` | Upload a `.csv` file (multipart field `file`) |
| `GET` | `/audit/logs?limit=100` | Audit entries, newest first |
| `GET` | `/audit/verify` | Verify the audit chain |

Interactive docs: [http://localhost:8000/docs](http://localhost:8000/docs)

## Run
```bash
docker compose up --build
curl -F "file=@data/manual_test.csv" http://localhost:8000/validate/upload
curl http://localhost:8000/audit/verify
```
`data/manual_test.csv` gives 92 accepted and 8 quarantined rows. The files in `data/samples/` show the other cases: `row_problems.csv` (row-level quarantine: a missing measurement and an out-of-range glucose, while the valid row is accepted), `missing_column.csv` (the whole file is rejected with `400` and a `REJECT` audit entry) and `not_a_csv.txt` (wrong file type, rejected with `400`). Application logs are JSON, written to stderr and to `/logs/app.log` in the `app_logs` volume.

## Test
```bash
pip install -r requirements.txt
pytest
```
The tests run against a fresh SQLite database per test (no PostgreSQL or mocks needed), including the triggers and a tamper test.


Important note: This is a personal project to become a better scientist, I'm not encouraging anyone to use it for medical data handling without proper testing.
