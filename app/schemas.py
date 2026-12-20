"""Pydantic schemas for Stage 1 request validation and API responses."""

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# Allow letters (including accented), spaces, dots, apostrophes, and hyphens.
NAME_PATTERN = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ\s.'-]*$")
# Allow digits plus common phone punctuation before extracting digits.
PHONE_CHARS_PATTERN = re.compile(r"^[\d\s()+-]+$")


def _collapse_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


class RecordCreate(BaseModel):
    """Incoming record payload validated BEFORE duplicate detection runs."""

    full_name: str = Field(..., min_length=2, max_length=100, examples=["Rahul Sharma"])
    email: EmailStr = Field(..., max_length=255, examples=["rahul.sharma@gmail.com"])
    phone: str = Field(..., min_length=7, max_length=30, examples=["+91 98765-43210"])
    city: str | None = Field(default=None, max_length=100, examples=["Pune"])
    organization: str | None = Field(default=None, max_length=120, examples=["CodeAlpha"])

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        cleaned = _collapse_spaces(value)
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 characters.")
        if not NAME_PATTERN.match(cleaned):
            raise ValueError(
                "Full name must start with a letter and contain only letters, spaces, dots, apostrophes, or hyphens."
            )
        return cleaned

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        cleaned = _collapse_spaces(value)
        if not PHONE_CHARS_PATTERN.match(cleaned):
            raise ValueError(
                "Phone number may contain only digits, spaces, '+', '-', and parentheses."
            )
        digits = re.sub(r"\D", "", cleaned)
        if not (10 <= len(digits) <= 15):
            raise ValueError("Phone number must contain between 10 and 15 digits.")
        return cleaned

    @field_validator("city", "organization")
    @classmethod
    def validate_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _collapse_spaces(value)
        return cleaned if cleaned else None


class VerifiedRecordResponse(BaseModel):
    """A unique, validated record stored in verified_records."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str
    phone: str
    city: str | None
    organization: str | None
    record_hash: str
    created_at: datetime


class SubmissionResponse(BaseModel):
    """Standard response returned after submitting a new record."""

    status: Literal["ACCEPTED", "REJECTED_DUPLICATE", "FLAGGED_REVIEW"]
    reason_code: str
    message: str
    record: VerifiedRecordResponse | None = None
    matched_record_id: uuid.UUID | None = None
    review_id: uuid.UUID | None = None
    similarity_score: float | None = None


class AuditLogResponse(BaseModel):
    """Immutable audit log entry representing an accepted, rejected, or flagged event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    reason_code: str
    decision_source: str
    payload_snapshot: dict
    matched_record_id: uuid.UUID | None
    review_id: uuid.UUID | None
    similarity_score: float | None
    details: str | None
    created_at: datetime


class StatsResponse(BaseModel):
    """Aggregate counts used by the dashboard KPI cards."""

    total_events: int
    verified_records: int
    accepted_count: int
    rejected_duplicate_count: int
    rejected_invalid_count: int
    flagged_review_count: int
    pending_reviews_count: int


class PendingReviewResponse(BaseModel):
    """A flagged near-duplicate or potential false positive with its matched record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incoming_payload: dict
    matched_record_id: uuid.UUID
    matched_record: VerifiedRecordResponse | None = None
    similarity_score: float
    match_reason: str
    status: str
    reviewed_by: str | None
    created_at: datetime
    reviewed_at: datetime | None


class ReviewActionRequest(BaseModel):
    """Optional reviewer metadata sent when approving or rejecting a flagged record."""

    reviewed_by: str = Field(default="Reviewer", min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=300)


class ReviewActionResponse(BaseModel):
    """Outcome of a reviewer decision on a pending review item."""

    review_id: uuid.UUID
    status: Literal["APPROVED", "REJECTED"]
    message: str
    record: VerifiedRecordResponse | None = None
