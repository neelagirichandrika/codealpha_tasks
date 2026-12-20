"""Centralized helper for writing append-only entries to audit_logs."""

import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog


def log_event(
    db: Session,
    *,
    event_type: str,
    reason_code: str,
    payload_snapshot: dict,
    decision_source: str = "SYSTEM",
    matched_record_id: uuid.UUID | None = None,
    review_id: uuid.UUID | None = None,
    similarity_score: float | None = None,
    details: str | None = None,
    commit: bool = False,
) -> AuditLog:
    """Create and stage (optionally commit) a single immutable audit log entry."""
    entry = AuditLog(
        event_type=event_type,
        reason_code=reason_code,
        decision_source=decision_source,
        payload_snapshot=payload_snapshot,
        matched_record_id=matched_record_id,
        review_id=review_id,
        similarity_score=similarity_score,
        details=details,
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    return entry
