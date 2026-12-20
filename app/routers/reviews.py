"""API routes for reviewing flagged near-duplicates and possible false positives."""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import PendingReview, VerifiedRecord
from app.schemas import (
    PendingReviewResponse,
    RecordCreate,
    ReviewActionRequest,
    ReviewActionResponse,
    VerifiedRecordResponse,
)
from app.services.audit_service import log_event
from app.services.normalizer import normalize_record

router = APIRouter(prefix="/reviews", tags=["Review Queue"])


def _serialize_review(db: Session, review: PendingReview) -> PendingReviewResponse:
    matched = db.get(VerifiedRecord, review.matched_record_id)
    return PendingReviewResponse(
        id=review.id,
        incoming_payload=review.incoming_payload,
        matched_record_id=review.matched_record_id,
        matched_record=VerifiedRecordResponse.model_validate(matched)
        if matched is not None
        else None,
        similarity_score=review.similarity_score,
        match_reason=review.match_reason,
        status=review.status,
        reviewed_by=review.reviewed_by,
        created_at=review.created_at,
        reviewed_at=review.reviewed_at,
    )


@router.get("", response_model=list[PendingReviewResponse])
def list_reviews(
    status_filter: str = Query(
        default="PENDING",
        alias="status",
        description="Filter by PENDING, APPROVED, REJECTED, or ALL.",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """List flagged records together with the matched existing verified record."""
    stmt = select(PendingReview).order_by(PendingReview.created_at.desc()).limit(limit)
    normalized_status = status_filter.strip().upper()
    if normalized_status != "ALL":
        stmt = stmt.where(PendingReview.status == normalized_status)

    reviews = list(db.scalars(stmt).all())
    return [_serialize_review(db, r) for r in reviews]


@router.get("/{review_id}", response_model=PendingReviewResponse)
def get_review(review_id: uuid.UUID, db: Session = Depends(get_db)):
    """Fetch a single review item with its matched record for side-by-side comparison."""
    review = db.get(PendingReview, review_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review item not found."
        )
    return _serialize_review(db, review)


@router.post("/{review_id}/approve", response_model=ReviewActionResponse)
def approve_review(
    review_id: uuid.UUID,
    action: ReviewActionRequest = Body(default_factory=ReviewActionRequest),
    db: Session = Depends(get_db),
):
    """Approve a flagged record as UNIQUE (false positive) and insert into verified_records."""
    review = db.get(PendingReview, review_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review item not found."
        )
    if review.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Review item has already been resolved with status '{review.status}'.",
        )

    normalized = normalize_record(RecordCreate.model_validate(review.incoming_payload))
    record = VerifiedRecord(
        full_name=normalized.full_name,
        email=normalized.email,
        phone=normalized.phone,
        city=normalized.city,
        organization=normalized.organization,
        normalized_name=normalized.normalized_name,
        normalized_email=normalized.normalized_email,
        normalized_phone=normalized.normalized_phone,
        record_hash=normalized.record_hash,
    )

    try:
        db.add(record)
        db.flush()

        review.status = "APPROVED"
        review.reviewed_by = action.reviewed_by
        review.reviewed_at = datetime.now(timezone.utc)

        details = (
            f"Reviewer '{action.reviewed_by}' marked flagged record as UNIQUE "
            "(false positive) and moved it to verified_records."
        )
        if action.note:
            details = f"{details} Note: {action.note}"

        log_event(
            db,
            event_type="REVIEW_APPROVED",
            reason_code="MANUAL_APPROVAL_FALSE_POSITIVE",
            decision_source="REVIEWER",
            payload_snapshot=normalized.to_payload_dict(),
            matched_record_id=record.id,
            review_id=review.id,
            similarity_score=review.similarity_score,
            details=details,
            commit=False,
        )
        db.commit()
        db.refresh(record)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Cannot approve: email or record fingerprint already exists in verified_records."
            ),
        )

    return ReviewActionResponse(
        review_id=review.id,
        status="APPROVED",
        message="Approved as unique and added to verified_records.",
        record=VerifiedRecordResponse.model_validate(record),
    )


@router.post("/{review_id}/reject", response_model=ReviewActionResponse)
def reject_review(
    review_id: uuid.UUID,
    action: ReviewActionRequest = Body(default_factory=ReviewActionRequest),
    db: Session = Depends(get_db),
):
    """Confirm a flagged record is a DUPLICATE and keep it out of verified_records."""
    review = db.get(PendingReview, review_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review item not found."
        )
    if review.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Review item has already been resolved with status '{review.status}'.",
        )

    review.status = "REJECTED"
    review.reviewed_by = action.reviewed_by
    review.reviewed_at = datetime.now(timezone.utc)

    details = (
        f"Reviewer '{action.reviewed_by}' confirmed flagged record as a DUPLICATE "
        "and blocked insertion into verified_records."
    )
    if action.note:
        details = f"{details} Note: {action.note}"

    log_event(
        db,
        event_type="REVIEW_REJECTED",
        reason_code="MANUAL_REJECTION_DUPLICATE",
        decision_source="REVIEWER",
        payload_snapshot=review.incoming_payload,
        matched_record_id=review.matched_record_id,
        review_id=review.id,
        similarity_score=review.similarity_score,
        details=details,
        commit=True,
    )

    return ReviewActionResponse(
        review_id=review.id,
        status="REJECTED",
        message="Confirmed as duplicate and kept out of verified_records.",
        record=None,
    )
