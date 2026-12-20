"""API routes for querying the audit log and dashboard KPI stats."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, PendingReview, VerifiedRecord
from app.schemas import AuditLogResponse, StatsResponse

router = APIRouter(tags=["Audit & Stats"])


@router.get("/audit-logs", response_model=list[AuditLogResponse])
def list_audit_logs(
    event_type: str | None = Query(
        default=None,
        description=(
            "Optional filter: ACCEPTED, REJECTED_DUPLICATE, REJECTED_INVALID, "
            "FLAGGED_REVIEW, REVIEW_APPROVED, or REVIEW_REJECTED."
        ),
    ),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Return immutable audit log entries (newest first)."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if event_type and event_type.strip():
        stmt = stmt.where(AuditLog.event_type == event_type.strip().upper())
    return list(db.scalars(stmt).all())


@router.get("/stats", response_model=StatsResponse)
def get_stats(db: Session = Depends(get_db)):
    """Return live aggregate counts for the dashboard KPI cards."""
    rows = db.execute(
        select(AuditLog.event_type, func.count()).group_by(AuditLog.event_type)
    ).all()
    counts = {event_type: count for event_type, count in rows}

    verified_count = db.scalar(select(func.count()).select_from(VerifiedRecord)) or 0
    pending_count = (
        db.scalar(
            select(func.count())
            .select_from(PendingReview)
            .where(PendingReview.status == "PENDING")
        )
        or 0
    )

    return StatsResponse(
        total_events=sum(counts.values()),
        verified_records=verified_count,
        accepted_count=counts.get("ACCEPTED", 0) + counts.get("REVIEW_APPROVED", 0),
        rejected_duplicate_count=counts.get("REJECTED_DUPLICATE", 0)
        + counts.get("REVIEW_REJECTED", 0),
        rejected_invalid_count=counts.get("REJECTED_INVALID", 0),
        flagged_review_count=counts.get("FLAGGED_REVIEW", 0),
        pending_reviews_count=pending_count,
    )
