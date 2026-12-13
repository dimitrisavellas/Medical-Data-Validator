import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

CSV = b"patient_id,visit_date,measurement,lab_test,notes\nP001,2024-01-01,95,glucose,Fasting"

@pytest.mark.asyncio
async def test_audit_chain_is_valid(async_client: AsyncClient):
    for _ in range(2):
        await async_client.post("/validate/upload", files={"file": ("test.csv", CSV, "text/csv")})
    response = await async_client.get("/audit/verify")
    assert response.json() == {"valid": True, "entries_checked": 6, "first_invalid_id": None}

@pytest.mark.asyncio
async def test_audit_log_rejects_update(async_client: AsyncClient, db_engine: AsyncEngine):
    await async_client.post("/validate/upload", files={"file": ("test.csv", CSV, "text/csv")})
    async with db_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("UPDATE audit_log SET details = 'changed' WHERE id = 2"))

@pytest.mark.asyncio
async def test_tampering_is_detected(async_client: AsyncClient, db_engine: AsyncEngine):
    await async_client.post("/validate/upload", files={"file": ("test.csv", CSV, "text/csv")})
    # An admin with database access can drop the trigger and edit the table
    async with db_engine.begin() as conn:
        await conn.execute(text("DROP TRIGGER audit_log_no_update"))
        await conn.execute(text("UPDATE audit_log SET details = 'changed' WHERE id = 2"))
    response = await async_client.get("/audit/verify")
    assert response.json() == {"valid": False, "entries_checked": 2, "first_invalid_id": 2}

@pytest.mark.asyncio
async def test_validate_entry_keeps_reasons(async_client: AsyncClient):
    bad_row = b"patient_id,visit_date,measurement,lab_test,notes\nP001,2024-01-01,,glucose,Fasting"
    await async_client.post("/validate/upload", files={"file": ("test.csv", bad_row, "text/csv")})
    logs = (await async_client.get("/audit/logs")).json()
    assert logs[1]["action"] == "VALIDATE"
    assert "measurement is missing" in logs[1]["details"]
