import asyncio
import hashlib
from datetime import datetime
from typing import Dict, Optional
from loguru import logger
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog

audit_lock = asyncio.Lock()  # serialises chain appends; assumes a single worker process

def compute_entry_hash(entry: AuditLog) -> str:
    """Calculate the SHA-256 hash that links an audit entry to the chain"""
    data = "|".join([entry.prev_hash, entry.timestamp.isoformat(), entry.action, entry.details, entry.user, entry.record_hash or ""])
    return hashlib.sha256(data.encode()).hexdigest()

async def append_entry(db: AsyncSession, action: str, details: str, record_hash: Optional[str] = None):
    """Append an entry to the hash-chained audit trail"""
    try:
        async with audit_lock:
            last = await db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
            # Timestamp is set here so the stored value is exactly what was hashed
            audit_entry = AuditLog(
                action=action,
                details=details,
                record_hash=record_hash,
                timestamp=datetime.utcnow(),
                user="system",
                prev_hash=last.entry_hash if last else "0" * 64
            )
            audit_entry.entry_hash = compute_entry_hash(audit_entry)
            db.add(audit_entry)
            await db.commit()
    except Exception as e:
        logger.error(f"Failed to write audit log: {e}")
        # If the audit write fails, the request fails
        raise e

async def verify_audit_chain(db: AsyncSession) -> Dict:
    """Recompute every entry hash and check that each entry links to the previous one"""
    entries = await db.scalars(select(AuditLog).order_by(AuditLog.id))
    prev_hash = "0" * 64
    checked = 0
    for entry in entries:
        checked += 1
        if entry.prev_hash != prev_hash or entry.entry_hash != compute_entry_hash(entry):
            return {"valid": False, "entries_checked": checked, "first_invalid_id": entry.id}
        prev_hash = entry.entry_hash
    return {"valid": True, "entries_checked": checked, "first_invalid_id": None}

# Database triggers that reject UPDATE and DELETE (and TRUNCATE on PostgreSQL) on audit_log
POSTGRES_TRIGGERS = [
    """
    CREATE OR REPLACE FUNCTION block_audit_changes()
    RETURNS TRIGGER AS $$
    BEGIN
        RAISE EXCEPTION 'audit_log is append-only';
    END;
    $$ LANGUAGE plpgsql;
    """,
    """
    DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log;
    """,
    """
    CREATE TRIGGER audit_log_append_only
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW
    EXECUTE FUNCTION block_audit_changes();
    """,
    """
    DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log;
    """,
    """
    CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT
    EXECUTE FUNCTION block_audit_changes();
    """,
]

SQLITE_TRIGGERS = [
    """
    CREATE TRIGGER IF NOT EXISTS audit_log_no_update
    BEFORE UPDATE ON audit_log
    BEGIN
        SELECT RAISE(ABORT, 'audit_log is append-only');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
    BEFORE DELETE ON audit_log
    BEGIN
        SELECT RAISE(ABORT, 'audit_log is append-only');
    END;
    """,
]

async def install_append_only_triggers(conn):
    """Install the append-only triggers for the connected database"""
    if conn.dialect.name == "postgresql":
        statements = POSTGRES_TRIGGERS
    else:
        statements = SQLITE_TRIGGERS
    for statement in statements:
        await conn.execute(text(statement))
