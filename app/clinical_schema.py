from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime
from typing import Optional
import re
from pandera.pandas import Column, Check, DataFrameSchema

# Plausibility bounds to catch data-entry errors, not clinical reference ranges
LAB_TESTS = {"blood_pressure": (40, 300, "mmHg"), "glucose": (20, 1000, "mg/dL"), "cholesterol": (50, 500, "mg/dL")}

class ClinicalRecord(BaseModel):
    """Pydantic model for clinical data validation"""
    patient_id: str = Field(..., min_length=1, description="Patient identifier")
    visit_date: str = Field(..., description="Visit date in ISO format")
    measurement: Optional[float] = Field(None, description="Clinical measurement")
    lab_test: str = Field(..., description="Type of lab test")
    notes: Optional[str] = None

    @field_validator('visit_date')
    @classmethod
    def validate_date(cls, v):
        try:
            datetime.fromisoformat(v)
        except ValueError:
            raise ValueError('Date must be in ISO format (YYYY-MM-DD)')
        return v

    @model_validator(mode='after')
    def validate_range(self):
        if self.measurement is None:
            raise ValueError("measurement is missing")
        if self.lab_test not in LAB_TESTS:
            raise ValueError(f"Unknown lab test: {self.lab_test}")
        low, high, unit = LAB_TESTS[self.lab_test]
        if not low <= self.measurement <= high:
            raise ValueError(f"{self.lab_test} of {self.measurement} {unit} is outside the plausible range ({low}-{high} {unit})")
        return self

    @model_validator(mode='after')
    def validate_clinical_logic(self):
        lab_test = self.lab_test.lower() if self.lab_test else ""
        measurement = self.measurement
        notes = self.notes.lower() if self.notes else ""
        # Whole words only, so "abnormal" doesn't count as "normal"
        says_normal = re.search(r"\bnormal\b", notes) is not None
        says_abnormal = re.search(r"\babnormal\b", notes) is not None

        if lab_test == "blood_pressure" and measurement is not None:
            # Hypotension Rule
            if measurement < 90 and says_normal:
                raise ValueError(f"Clinical Mismatch: BP of {measurement} indicates Hypotension but notes say 'Normal'")
            # Hypertension Rule
            if measurement > 140 and says_normal:
                raise ValueError(f"Clinical Mismatch: BP of {measurement} indicates Hypertension but notes say 'Normal'")
            # Conflict Rule: Normal range but marked Abnormal
            if 90 <= measurement <= 120 and says_abnormal:
                raise ValueError(f"Clinical Mismatch: BP of {measurement} is within normal range (90-120) but notes say 'Abnormal'")
        return self

    model_config = {
        "json_schema_extra": {
            "example": {
                "patient_id": "P001",
                "visit_date": "2024-01-15",
                "measurement": 98.5,
                "lab_test": "blood_pressure",
                "notes": "normal"
            }
        }
    }

# Pandera schema for DataFrame validation
clinical_schema = DataFrameSchema({
    "patient_id": Column(str, checks=Check.str_matches(r'^P\d{3}$')),
    "visit_date": Column(str),
    "measurement": Column(float, nullable=True),
    "lab_test": Column(str, checks=Check.isin(list(LAB_TESTS))),
    "notes": Column(str, nullable=True)
}, coerce=True)
