import hashlib
import pytest
from httpx import AsyncClient

HEADER = b"patient_id,visit_date,measurement,lab_test,notes\n"

@pytest.mark.asyncio
async def test_health_check(async_client: AsyncClient):
    response = await async_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

@pytest.mark.asyncio
async def test_upload_valid_csv(async_client: AsyncClient):
    csv_content = HEADER + b"P001,2024-01-01,100,blood_pressure,ok\nP002,2024-01-01,95,glucose,Fasting"
    files = {"file": ("test.csv", csv_content, "text/csv")}
    
    response = await async_client.post("/validate/upload", files=files)
    
    assert response.status_code == 200
    data = response.json()
    assert data["filename"] == "test.csv"
    assert data["summary"] == {"total": 2, "accepted": 2, "quarantined": 0}
    assert data["quarantined"] == []

@pytest.mark.asyncio
async def test_upload_quarantines_bad_rows(async_client: AsyncClient):
    csv_content = HEADER + (
        b"P001,2024-01-01,100,blood_pressure,ok\n"         # line 2: valid
        b"X01,2024-01-01,100,glucose,Fasting\n"            # line 3: bad patient_id
        b"P002,2024-01-01,5000,glucose,Fasting\n"          # line 4: glucose out of range
        b"P003,2024-01-01,60,blood_pressure,Normal\n"      # line 5: BP/notes mismatch
        b"P004,2024-01-02,200,cholesterol,Routine\n"       # lines 6-7: duplicate pair
        b"P004,2024-01-02,210,cholesterol,Routine\n"
    )
    files = {"file": ("test.csv", csv_content, "text/csv")}

    response = await async_client.post("/validate/upload", files=files)

    assert response.status_code == 200
    data = response.json()
    assert [record["patient_id"] for record in data["accepted"]] == ["P001"]
    reasons = {row["row"]: " ".join(row["reasons"]) for row in data["quarantined"]}
    assert sorted(reasons) == [3, 4, 5, 6, 7]
    assert "patient_id" in reasons[3]
    assert "outside the plausible range" in reasons[4]
    assert "Clinical Mismatch" in reasons[5]
    assert "duplicate" in reasons[6]
    assert "duplicate" in reasons[7]

@pytest.mark.asyncio
async def test_missing_measurement_is_quarantined(async_client: AsyncClient):
    files = {"file": ("test.csv", HEADER + b"P001,2024-01-01,,glucose,Fasting", "text/csv")}
    response = await async_client.post("/validate/upload", files=files)
    assert response.status_code == 200
    data = response.json()
    assert data["summary"]["quarantined"] == 1
    assert data["quarantined"][0]["reasons"] == ["measurement is missing"]

@pytest.mark.asyncio
async def test_empty_notes_are_accepted(async_client: AsyncClient):
    files = {"file": ("test.csv", HEADER + b"P001,2024-01-01,95,glucose,", "text/csv")}
    response = await async_client.post("/validate/upload", files=files)
    assert response.status_code == 200
    data = response.json()
    assert data["summary"]["accepted"] == 1
    assert data["accepted"][0]["notes"] is None

@pytest.mark.asyncio
async def test_missing_column_returns_400(async_client: AsyncClient):
    csv_content = b"patient_id,visit_date,measurement,lab_test\nP001,2024-01-01,95,glucose"
    files = {"file": ("test.csv", csv_content, "text/csv")}
    response = await async_client.post("/validate/upload", files=files)
    assert response.status_code == 400
    assert "notes" in response.json()["detail"]
    logs = (await async_client.get("/audit/logs")).json()
    assert logs[0]["action"] == "REJECT"

@pytest.mark.asyncio
async def test_upload_invalid_csv_format(async_client: AsyncClient):
    files = {"file": ("test.txt", b"content", "text/plain")}
    response = await async_client.post("/validate/upload", files=files)
    assert response.status_code == 400
    assert "Only CSV files" in response.json()["detail"]

@pytest.mark.asyncio
async def test_input_hash_is_hash_of_uploaded_bytes(async_client: AsyncClient):
    csv_content = HEADER + b"P001,2024-01-01,95,glucose,Fasting"
    files = {"file": ("test.csv", csv_content, "text/csv")}
    response = await async_client.post("/validate/upload", files=files)
    assert response.json()["input_hash"] == hashlib.sha256(csv_content).hexdigest()
