"""SQLAlchemy ORM models for the Data Redundancy Removal System."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, JSON, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# Use PostgreSQL JSONB when connected to Postgres, plain JSON otherwise (e.g., SQLite tests).
PayloadJSON = JSON().with_variant(JSONB(), "postgresql")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class VerifiedRecord(Base):
    """Stores ONLY unique, validated, and approved records."""

    __tablename__ = "verified_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    # Display fields (cleaned formatting preserved for humans)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    organization: Mapped[str | None] = mapped_column(String(120), nullable=True)

    # Normalized fields used for fast, reliable duplicate detection
    normalized_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    normalized_email: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, index=True
    )
    # Phone is indexed (not strictly UNIQUE) so shared family/office phones can be
    # flagged for manual review instead of blindly rejected as false positives.
    normalized_phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)

    # SHA-256 fingerprint of normalized core fields — database-level safety net
    record_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )


class PendingReview(Base):
    """Quarantine queue for near-duplicates and possible false positives."""

    __tablename__ = "pending_reviews"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    incoming_payload: Mapped[dict] = mapped_column(PayloadJSON, nullable=False)

    # Prevents the exact same suspicious submission from flooding the review queue.
    candidate_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )

    matched_record_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("verified_records.id", ondelete="CASCADE"), nullable=False
    )
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False)
    match_reason: Mapped[str] = mapped_column(String(255), nullable=False)

    # PENDING | APPROVED | REJECTED
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="PENDING", index=True
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(100), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AuditLog(Base):
    """Append-only history of every accepted, rejected, and flagged event."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    # ACCEPTED | REJECTED_INVALID | REJECTED_DUPLICATE | FLAGGED_REVIEW |
    # REVIEW_APPROVED | REVIEW_REJECTED
    event_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    reason_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # SYSTEM | REVIEWER
    decision_source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="SYSTEM"
    )

    payload_snapshot: Mapped[dict] = mapped_column(PayloadJSON, nullable=False)

    matched_record_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("verified_records.id", ondelete="SET NULL"), nullable=True
    )
    review_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("pending_reviews.id", ondelete="SET NULL"), nullable=True
    )

    similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
        index=True,
    )
