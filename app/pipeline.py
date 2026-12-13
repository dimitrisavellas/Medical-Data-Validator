import hashlib
import json
import pandas as pd
import pandera.pandas as pa
from typing import Tuple, Dict, List, Optional
from loguru import logger
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clinical_schema import ClinicalRecord, clinical_schema
from app.audit import append_entry

class ValidationService:
    def __init__(self, db: AsyncSession):
        self.db = db

    def calculate_hash(self, data: bytes) -> str:
        """Calculate SHA-256 hash for data integrity"""
        return hashlib.sha256(data).hexdigest()

    async def log_audit(self, action: str, details: str, record_hash: Optional[str] = None):
        """Append an entry to the hash-chained audit trail"""
        await append_entry(self.db, action, details, record_hash)

    async def process_file(self, content: bytes, filename: str) -> Dict:
        """Process and validate uploaded file"""
        logger.info(f"Processing file: {filename}")
        
        # 1. EXTRACT
        try:
            df = pd.read_csv(pd.io.common.BytesIO(content))
        except Exception as e:
            raise ValueError(f"Failed to parse CSV: {str(e)}")

        # Standardize columns
        df.columns = [str(col).strip().lower().replace(" ", "_") for col in df.columns]

        input_hash = self.calculate_hash(content)
        
        await self.log_audit(
            action="EXTRACT",
            details=f"Received file {filename}. Records: {len(df)}",
            record_hash=input_hash
        )

        # 2. VALIDATE
        try:
            accepted, quarantined = self._validate_dataframe(df)
        except ValueError as e:
            # Record that the file was rejected, then let the endpoint return 400
            await self.log_audit(action="REJECT", details=str(e), record_hash=input_hash)
            raise
        summary = {"total": len(df), "accepted": len(accepted), "quarantined": len(quarantined)}
        
        await self.log_audit(
            action="VALIDATE",
            details=json.dumps({"summary": summary, "quarantined": quarantined}),
            record_hash=input_hash # Link validation to input hash
        )

        # 3. OUTPUT
        output_hash = self.calculate_hash(json.dumps(accepted).encode())

        await self.log_audit(
            action="OUTPUT",
            details=f"Accepted records: {len(accepted)}",
            record_hash=output_hash
        )
        
        return {
            "filename": filename,
            "input_hash": input_hash,
            "output_hash": output_hash,
            "summary": summary,
            "accepted": accepted,
            "quarantined": quarantined
        }

    def _validate_dataframe(self, df: pd.DataFrame) -> Tuple[List[Dict], List[Dict]]:
        """Split rows into accepted records and quarantined rows with reasons"""
        reasons = {idx: [] for idx in df.index}

        # Pandera Schema Validation
        try:
            clinical_schema.validate(df, lazy=True)
        except pa.errors.SchemaErrors as e:
            for _, failure in e.failure_cases.iterrows():
                # Failures without a row index (e.g. a missing column) affect the whole file
                if pd.isna(failure["index"]):
                    raise ValueError(f"Schema check {failure['check']} failed for {failure['failure_case']}")
                reasons[failure["index"]].append(f"{failure['column']}: {failure['check']}")

        # Duplicate Check
        duplicated = df.duplicated(subset=["patient_id", "visit_date", "lab_test"], keep=False)
        for idx in df.index[duplicated]:
            reasons[idx].append("duplicate of another row (patient_id, visit_date, lab_test)")

        # Pydantic Row Validation
        accepted = []
        # Plain dicts, because iterrows() can turn None back into NaN
        rows = df.astype(object).where(df.notna(), None).to_dict(orient="index")
        for idx, row in rows.items():
            if reasons[idx]:
                continue
            try:
                record = ClinicalRecord(**row)
                accepted.append(record.model_dump())
            except ValidationError as e:
                for error in e.errors():
                    reasons[idx].append(error["msg"].removeprefix("Value error, "))

        quarantined = []
        for idx, row in rows.items():
            if reasons[idx]:
                quarantined.append({"row": idx + 2, "patient_id": row["patient_id"], "reasons": reasons[idx]})
        
        return accepted, quarantined
