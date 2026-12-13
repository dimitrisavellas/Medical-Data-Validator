# Clinical Data Validation Pipeline

A FastAPI + PostgreSQL service that validates clinical CSV data, quarantines invalid rows with clear reasons, and keeps a tamper-evident audit trail of every step.

**Python 3.11 · FastAPI · Pandas · Pandera · Pydantic · SQLAlchemy · PostgreSQL · Loguru · Docker · pytest**

<br>

## Quick start

```bash
docker compose up --build -d
```

Then open the interactive docs at [http://localhost:8000/docs](http://localhost:8000/docs), or use the API directly:

```bash
curl -F "file=@data/manual_test.csv" http://localhost:8000/validate/upload
curl http://localhost:8000/audit/verify
```

Stop it with `docker compose down` (add `-v` to also delete the data).

<br>

## How validation works

The CSV needs the columns `patient_id`, `visit_date`, `measurement`, `lab_test` and `notes`.

Each row goes through three checks. Every problem found is recorded as a reason for that row.

1. **Schema (Pandera):** the patient ID looks like `P001`, the lab test is a known one, and the measurement is a number.
2. **Duplicates:** rows with the same patient, date and lab test are all quarantined, since there's no way to tell which one is correct.
3. **Records (Pydantic):** the date is valid, the measurement is present and plausible for its test, and for blood pressure the value doesn't contradict the notes (for example a reading below 90 with notes saying "normal").

Plausible ranges per test:

| Lab test | Range |
|---|---|
| Blood pressure | 40 – 300 mmHg |
| Glucose | 20 – 1000 mg/dL |
| Cholesterol | 50 – 500 mg/dL |

Rows that pass every check are **accepted**. The rest are **quarantined**, each with its CSV line number and the reasons. If the file itself is broken, for example a missing column, it is rejected as a whole with `400`.

<br>

## How the audit trail works

Every upload writes its steps to an `audit_log` table in PostgreSQL:

- **EXTRACT:** the file arrived, with a SHA-256 hash of its raw bytes
- **VALIDATE:** the counts, plus every quarantined row and its reasons
- **OUTPUT:** a hash of the accepted records
- **REJECT:** only when the whole file is rejected

Two layers protect this record:

- **Prevention:** database triggers block any `UPDATE`, `DELETE` or `TRUNCATE` on the table, so entries can only be added.
- **Detection:** each entry stores a hash of its own content plus the previous entry's hash, forming a chain. `GET /audit/verify` recomputes the whole chain and points to the first entry that was changed.

<br>

## GxP concepts

The project is GxP-inspired: it shows how data-integrity principles from regulated clinical work translate into code.

- **ALCOA+:** every step is timestamped, the original file is fingerprinted before processing, invalid data is kept with reasons rather than dropped, and the record is append-only and verifiable.
- **21 CFR Part 11:** a time-stamped audit trail, protected against changes, with integrity checked through a SHA-256 hash chain.
- **Computer system validation:** documented validation rules, automated tests including a tamper-detection test, and a reproducible Docker environment.

<br>

## Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/validate/upload` | Upload a `.csv` file |
| `GET` | `/audit/logs` | Audit entries, newest first |
| `GET` | `/audit/verify` | Verify the audit chain |

<br>

## Try it out

| File | What it shows |
|---|---|
| `data/manual_test.csv` | 100 rows: 92 accepted, 8 quarantined |
| `data/samples/row_problems.csv` | bad rows are quarantined, the good row is accepted |
| `data/samples/missing_column.csv` | the whole file is rejected with `400` |
| `data/samples/not_a_csv.txt` | wrong file type, rejected with `400` |

<br>

## Tests

```bash
pip install -r requirements.txt
pytest
```

Each test runs against its own fresh SQLite database, so no PostgreSQL is needed. To run them inside the Docker image instead:

```bash
docker compose run --rm --no-deps web pytest
```

<br>

> [!NOTE]
> This is a personal project to become a better scientist. I'm not encouraging anyone to use it for medical data handling without proper testing.